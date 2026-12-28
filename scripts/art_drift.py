#!/usr/bin/env python3
"""Report drawn panels that no longer match their written scene.

Usage:
  python scripts/art_drift.py
  python scripts/art_drift.py --write
  python scripts/art_drift.py --check
  python scripts/art_drift.py --help

For each issue under script/, this reads scenes/issue-NN.json, the pose
records in poses/issue-NN.json and the art review records in
docs/art-review/issue-NN.json. Every panel with a drawn image is checked
against its scene brief:

- the declared shot, angle and lens in the scene brief;
- the scene brief action, feeling and location text;
- the same fields recorded in the pose and review records;
- the review date against the day the panel scene brief last changed.

A panel is drift when a field differs or the review date is older than the
last scene brief change. A panel with no review record is unchecked, not
drift. The default run writes docs/art-review/art-drift.json and
docs/art-review/art-drift.md through scripts/safe_write.py and prints one
plain line per issue. --check exits 1 only when the committed report is
missing, unreadable or out of date with the data, never because drift exists.
A missing or unreadable input file or a repeated panel id refuses plainly and
writes nothing.
"""
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_review  # noqa: E402
import panel_spec  # noqa: E402
import safe_write  # noqa: E402

SCENE_DIR = Path("scenes")
POSE_DIR = Path("poses")
REVIEW_DIR = Path("docs/art-review")
JSON_REL = Path("docs/art-review/art-drift.json")
MD_REL = Path("docs/art-review/art-drift.md")
STATUS_CLEAN = "clean"
STATUS_DRIFT = "drift"
STATUS_UNCHECKED = "unchecked"
PREFIX_HEAD_RE = re.compile(r"^(.+?) at (.+?), ([0-9]+mm) lens$")


class DriftError(Exception):
    """One plain drift refusal line."""


def clean(value):
    return " ".join(str(value if value is not None else "").split()).strip()


def lowered(value):
    return clean(value).lower()


def plain_text(value):
    chars = []
    for char in str(value):
        code = ord(char)
        if code < 32 or code == 127 or 0x80 <= code <= 0x9F:
            chars.append(" ")
        else:
            chars.append(char)
    return " ".join("".join(chars).split())


def short_value(value, limit=120):
    text = clean(value)
    if len(text) > limit:
        text = text[: limit - 3].rstrip() + "..."
    return text


def parse_args(argv):
    if not argv:
        return "run"
    if argv in (["-h"], ["--help"]):
        return "help"
    if argv in (["--write"], ["--update"]):
        return "write"
    if argv in (["--check"], ["--dry-run"]):
        return "check"
    raise DriftError(f"unexpected argument '{panel_spec.short_arg(argv[0])}'")


def read_json(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise DriftError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise DriftError(f"{shown}: is missing")
    if not path.is_file():
        raise DriftError(f"{shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise DriftError(error)
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise DriftError(f"{shown}: invalid JSON: {exc}") from None


def indexed_records(root, rel, key, label):
    data = read_json(root, rel)
    shown = rel.as_posix()
    if not isinstance(data, dict):
        raise DriftError(f"{shown}: top level must be an object")
    records = data.get(key)
    if not isinstance(records, list):
        raise DriftError(f"{shown}: {key} list is missing or invalid")
    by_panel = {}
    for record in records:
        if not isinstance(record, dict):
            raise DriftError(f"{shown}: {label} must be an object")
        panel_id = record.get("panel")
        if not isinstance(panel_id, str) or not panel_id.strip():
            raise DriftError(f"{shown}: {label} has no panel id")
        panel_id = panel_id.strip()
        if panel_id in by_panel:
            page = record.get("page", "unknown")
            raise DriftError(
                f"{label} {panel_id} (page {page}) repeats in {shown}"
            )
        by_panel[panel_id] = record
    return by_panel


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def mtime_date(path):
    stamp = datetime.datetime.fromtimestamp(
        path.stat().st_mtime, datetime.timezone.utc
    )
    return stamp.date().isoformat()


def git_output(root, args):
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def brief_history_maps(root, rel):
    """Return [(date, {panel: brief})] newest first, or None without git."""

    log = git_output(root, ["log", "--format=%H%x09%cs", "--", rel.as_posix()])
    if log is None:
        return None
    commits = []
    for line in log.splitlines():
        parts = line.split("\t")
        if len(parts) != 2:
            continue
        sha, date = parts[0].strip(), parts[1].strip()
        if not sha or not date:
            continue
        text = git_output(root, ["show", f"{sha}:{rel.as_posix()}"])
        if text is None:
            continue
        try:
            data = json.loads(text)
        except ValueError:
            continue
        records = data.get("briefs") if isinstance(data, dict) else None
        if not isinstance(records, list):
            continue
        by_panel = {}
        for brief in records:
            if isinstance(brief, dict) and isinstance(brief.get("panel"), str):
                by_panel[brief["panel"]] = brief
        commits.append((date, by_panel))
    if not commits:
        return None
    return commits


def brief_change_dates(root, rel, briefs_by_panel):
    """Map each panel id to the day its scene brief last changed."""

    fallback = {panel_id: mtime_date(root / rel) for panel_id in briefs_by_panel}
    history = brief_history_maps(root, rel)
    if not history:
        return fallback
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    dates = {}
    newest_date, newest_map = history[0]
    for panel_id, current in briefs_by_panel.items():
        if canonical(newest_map.get(panel_id)) != canonical(current):
            dates[panel_id] = today
            continue
        changed = None
        for index in range(len(history) - 1):
            later_date, _later = history[index]
            _old_date, older = history[index + 1]
            if canonical(older.get(panel_id)) != canonical(current):
                changed = later_date
                break
        dates[panel_id] = changed or history[-1][0] or newest_date
    return dates


def parse_scene_declaration(essentials):
    """Parse the declared shot, angle, lens and text from a new brief."""

    text = clean(essentials)
    if ". Location: " not in text or ". Action: " not in text:
        return None
    head, rest = text.split(". Location: ", 1)
    match = PREFIX_HEAD_RE.match(head)
    if not match:
        return None
    if " Action: " not in rest and ". Action: " not in rest:
        return None
    if ". Action: " in rest:
        location, rest = rest.split(". Action: ", 1)
    else:
        location, rest = rest.split(" Action: ", 1)
    if " Feeling: " not in rest:
        return None
    action, feeling = rest.split(" Feeling: ", 1)
    return {
        "shot": clean(match.group(1)),
        "angle": clean(match.group(2)),
        "lens": clean(match.group(3)),
        "location": clean(location),
        "action": clean(action),
        "feeling": clean(feeling),
    }


def text_equal(left, right):
    return lowered(left) == lowered(right)


def add_difference(differences, field, scene_value, recorded_value, source):
    if text_equal(scene_value, recorded_value):
        return
    differences.append(
        {
            "field": field,
            "scene": short_value(scene_value, 200),
            "recorded": short_value(recorded_value, 200),
            "source": source,
        }
    )


def compare_scene_text(differences, brief, declaration, review, pose):
    essentials = clean(brief.get("essentials"))
    if declaration is None:
        staging = clean(review.get("staging"))
        if staging and not essentials.lower().startswith(staging.lower()):
            add_difference(
                differences,
                "scene brief text",
                essentials,
                staging,
                "review.staging",
            )
    else:
        for review_key, scene_key in (
            ("action", "action"),
            ("location", "location"),
            ("feeling", "feeling"),
        ):
            recorded = review.get(review_key)
            if recorded is None:
                continue
            scene_value = declaration[scene_key]
            if review_key == "feeling":
                scene_value = scene_value.split(",", 1)[0]
            add_difference(
                differences,
                f"scene brief {review_key}",
                scene_value,
                recorded,
                f"review.{review_key}",
            )
        essences = brief.get("essences")
        if isinstance(essences, dict):
            emotion = essences.get("emotion")
            if emotion is not None and review.get("feeling") is not None:
                add_difference(
                    differences,
                    "scene brief feeling",
                    emotion,
                    review.get("feeling"),
                    "review.feeling",
                )
    if pose is None:
        differences.append(
            {
                "field": "pose record",
                "scene": "pose record for this panel",
                "recorded": "missing",
                "source": "pose",
            }
        )
        return
    for field in ("shot", "angle", "lens"):
        if field not in pose:
            continue
        scene_value = None
        if declaration is not None:
            scene_value = declaration[field]
        if scene_value is None:
            continue
        add_difference(
            differences,
            field,
            scene_value,
            pose.get(field),
            f"pose.{field}",
        )
    note = clean(pose.get("note"))
    if declaration is not None:
        pose_action = clean(pose.get("action"))
        if pose_action and not lowered(declaration["action"]).startswith(
            lowered(pose_action)
        ):
            add_difference(
                differences,
                "scene brief action",
                declaration["action"],
                pose_action,
                "pose.action",
            )
        essences = brief.get("essences")
        if isinstance(essences, dict) and note.startswith("Action:"):
            emotion = clean(essences.get("emotion"))
            body_signal = clean(essences.get("body_signal"))
            if emotion and lowered(emotion) not in lowered(note):
                add_difference(
                    differences,
                    "scene brief feeling",
                    emotion,
                    note,
                    "pose.note",
                )
            if body_signal and lowered(body_signal) not in lowered(note):
                add_difference(
                    differences,
                    "scene brief body signal",
                    body_signal,
                    note,
                    "pose.note",
                )


def compare_declaration(differences, declaration, review):
    if declaration is None:
        return
    for field in ("shot", "angle", "lens"):
        add_difference(
            differences,
            field,
            declaration[field],
            review.get(field),
            f"review.{field}",
        )


def valid_date(value):
    text = clean(value)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return None
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return None
    return text


def evaluate_panel(panel_id, brief, pose, review, brief_date):
    if review is None:
        return {
            "panel": panel_id,
            "status": STATUS_UNCHECKED,
            "reason": "unchecked: no review record",
            "review_date": None,
            "scene_brief_changed": brief_date,
            "differences": [],
        }, STATUS_UNCHECKED
    differences = []
    declaration = parse_scene_declaration(brief.get("essentials", ""))
    compare_declaration(differences, declaration, review)
    compare_scene_text(differences, brief, declaration, review, pose)
    review_date = valid_date(review.get("date"))
    if review_date is None:
        return {
            "panel": panel_id,
            "status": STATUS_UNCHECKED,
            "reason": "unchecked: review record has no date",
            "review_date": clean(review.get("date")) or None,
            "scene_brief_changed": brief_date,
            "differences": differences,
        }, STATUS_UNCHECKED
    if brief_date and review_date < brief_date:
        differences.append(
            {
                "field": "review date",
                "scene": f"scene brief changed {brief_date}",
                "recorded": f"review dated {review_date}",
                "source": "review.date",
            }
        )
    status = STATUS_DRIFT if differences else STATUS_CLEAN
    return {
        "panel": panel_id,
        "status": status,
        "reason": "drift" if differences else "clean",
        "review_date": review_date,
        "scene_brief_changed": brief_date,
        "differences": differences,
    }, status


def panel_ids_for_issue(root, issue):
    present = art_review.present_panels(root, issue)
    return {f"p{index:02d}": index for index in sorted(present)}


def image_file_for(root, issue, panel_id):
    index = int(panel_id[1:])
    panel_dir = root / "panels" / issue
    for path in sorted(panel_dir.rglob(f"{issue}_{panel_id}_*")):
        if path.is_file():
            return path.relative_to(root).as_posix()
    return f"panels/{issue}/{issue}_p{index:02d}_inks.png"


def build_report(root):
    try:
        issues = [name for name, _script in art_review.discover_issues(root)]
    except art_review.ReviewError as exc:
        raise DriftError(str(exc)) from None
    issue_rows = []
    for issue in issues:
        drawn = panel_ids_for_issue(root, issue)
        scene_rel = SCENE_DIR / f"{issue}.json"
        pose_rel = POSE_DIR / f"{issue}.json"
        review_rel = REVIEW_DIR / f"{issue}.json"
        briefs = indexed_records(root, scene_rel, "briefs", f"{issue} scene brief")
        poses = indexed_records(root, pose_rel, "records", f"{issue} pose record")
        reviews = indexed_records(
            root, review_rel, "records", f"{issue} review record"
        )
        if drawn:
            dates = brief_change_dates(root, scene_rel, briefs)
        else:
            dates = {}
        panels = []
        counts = {STATUS_CLEAN: 0, STATUS_DRIFT: 0, STATUS_UNCHECKED: 0}
        for panel_id in sorted(drawn):
            brief = briefs.get(panel_id)
            if brief is None:
                raise DriftError(
                    f"{issue} panel {panel_id}: no scene brief in "
                    f"{scene_rel.as_posix()}"
                )
            review = reviews.get(panel_id)
            if review is None:
                record, status = evaluate_panel(
                    panel_id, brief, poses.get(panel_id), None, dates.get(panel_id)
                )
            else:
                record, status = evaluate_panel(
                    panel_id,
                    brief,
                    poses.get(panel_id),
                    review,
                    dates.get(panel_id),
                )
            record["issue"] = issue
            record["image_file"] = image_file_for(root, issue, panel_id)
            panels.append(record)
            counts[status] += 1
        issue_rows.append(
            {
                "issue": issue,
                "drawn": len(drawn),
                "drift": counts[STATUS_DRIFT],
                "unchecked": counts[STATUS_UNCHECKED],
                "clean": counts[STATUS_CLEAN],
                "panels": panels,
            }
        )
    summary = render_summary(issue_rows)
    data = {
        "generated_by": "scripts/art_drift.py",
        "sources": {
            "scenes": "scenes/issue-NN.json",
            "poses": "poses/issue-NN.json",
            "reviews": "docs/art-review/issue-NN.json",
            "panels": "panels/issue-NN/",
        },
        "issues": issue_rows,
        "summary": summary,
    }
    return data, render_json(data), render_markdown(data), summary


def render_summary(issue_rows):
    if not issue_rows:
        return "OK: no issues"
    parts = [
        f"{row['issue']} drawn {row['drawn']} drift {row['drift']} "
        f"unchecked {row['unchecked']}"
        for row in issue_rows
    ]
    return "OK: " + "; ".join(parts)


def render_json(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def render_markdown(data):
    lines = [
        "# Art Drift Report",
        "",
        "This file is generated by `python scripts/art_drift.py --write`.",
        "Do not edit it by hand. It compares every drawn panel with its",
        "written scene brief, pose record and review record. `drift` means a",
        "field differs or the review date is older than the last scene brief",
        "change. `unchecked` means the panel has no dated review record; it is",
        "not drift. `clean` means the panel matches. Run",
        "`python scripts/art_drift.py --check` to fail when this report is out",
        "of date with the data. Drift alone never fails the check.",
        "",
        "## Summary",
        "",
        "| Issue | Drawn | Clean | Drift | Unchecked |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in data["issues"]:
        lines.append(
            f"| {row['issue']} | {row['drawn']} | {row['clean']} | "
            f"{row['drift']} | {row['unchecked']} |"
        )
    lines.extend(["", "```", data["summary"], "```", ""])
    for row in data["issues"]:
        lines.extend(
            [
                f"## {row['issue']}",
                "",
                f"- Drawn: {row['drawn']}",
                f"- Clean: {row['clean']}",
                f"- Drift: {row['drift']}",
                f"- Unchecked: {row['unchecked']}",
                "",
            ]
        )
        if not row["panels"]:
            lines.extend(["No drawn panels.", ""])
            continue
        lines.extend(
            [
                "| Panel | Status | Review date | Brief changed | Differences |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for panel in row["panels"]:
            if panel["status"] == STATUS_UNCHECKED:
                detail = panel["reason"]
            elif panel["differences"]:
                detail = "; ".join(
                    f"{item['field']} ({item['source']}): "
                    f"scene '{item['scene']}' vs recorded '{item['recorded']}'"
                    for item in panel["differences"]
                )
            else:
                detail = "none"
            detail = detail.replace("|", "\\|")
            lines.append(
                f"| {panel['panel']} | {panel['status']} | "
                f"{panel['review_date'] or 'none'} | "
                f"{panel['scene_brief_changed'] or 'none'} | {detail} |"
            )
        lines.extend(["", "### Panel details", ""])
        for panel in row["panels"]:
            lines.append(
                f"- **{panel['panel']}**: {panel['status']}"
            )
            if panel["image_file"]:
                lines.append(f"  - Image: `{panel['image_file']}`")
            lines.append(
                f"  - Review date: {panel['review_date'] or 'none'}"
            )
            lines.append(
                "  - Scene brief changed: "
                f"{panel['scene_brief_changed'] or 'none'}"
            )
            if panel["status"] == STATUS_UNCHECKED:
                lines.append(f"  - Reason: {panel['reason']}")
            for item in panel["differences"]:
                lines.append(
                    f"  - {item['field']} ({item['source']}): "
                    f"scene '{item['scene']}' vs recorded '{item['recorded']}'"
                )
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_reports(root, json_text, md_text):
    for rel in (JSON_REL, MD_REL):
        if panel_spec.has_symlink_component(root, rel):
            raise DriftError(
                f"cannot write {rel.as_posix()}: path is a symlink; "
                "refusing to write through it"
            )
    try:
        safe_write.write_text_many(
            root,
            [(JSON_REL, json_text), (MD_REL, md_text)],
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
    except OSError as exc:
        shown = getattr(exc, "shown", None) or JSON_REL.as_posix()
        raise DriftError(
            f"cannot write {shown}: {safe_write.reason_of(exc)}"
        ) from None


def check_reports(root, json_text, md_text):
    texts = {}
    for rel, expected in ((JSON_REL, json_text), (MD_REL, md_text)):
        shown = rel.as_posix()
        if panel_spec.has_symlink_component(root, rel):
            raise DriftError(
                f"{shown}: path is a symlink; refusing to read outside the repo"
            )
        path = root / rel
        if not path.exists():
            raise DriftError(
                f"{shown} is missing; run python scripts/art_drift.py --write"
            )
        if not path.is_file():
            raise DriftError(f"{shown}: not a regular file")
        text, error = panel_spec.safe_read_text(root, rel)
        if error:
            raise DriftError(error)
        if text != expected:
            raise DriftError(
                f"{shown} is out of date; run python scripts/art_drift.py --write"
            )
        texts[rel] = text
    return texts


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        action = parse_args(argv)
        if action == "help":
            print("Usage: python scripts/art_drift.py")
            print("       python scripts/art_drift.py --write")
            print("       python scripts/art_drift.py --check")
            return 0
        root = Path.cwd()
        data, json_text, md_text, summary = build_report(root)
        if action == "check":
            check_reports(root, json_text, md_text)
            print(summary)
            return 0
        write_reports(root, json_text, md_text)
        print(summary)
        return 0
    except DriftError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except Exception as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
