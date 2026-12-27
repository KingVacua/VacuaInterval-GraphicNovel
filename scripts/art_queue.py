#!/usr/bin/env python3
"""Build the draw-ready art queue for missing panels in issues 02 and 03.

Usage:
  python scripts/art_queue.py
  python scripts/art_queue.py --check
  python scripts/art_queue.py --help

The default run writes docs/art-review/draw-queue.json and
docs/art-review/draw-queue.md through scripts/safe_write.py. Each record has
one panel with its issue, page, panel id, required pixel size, scene brief,
shot, angle, lens and the photo-real look rule from the series bible, plus the
drawn state and actual image width and height when the image exists. Four
decisions still with Jermont are marked waiting and stay out of the ready list.
The report gives missing, ready, drawn and waiting counts per issue from the
files on disk. --check prints one plain line per issue and exits 1 when a rule
is broken or a committed report is missing, stale or has a wrong panel size.
"""
import json
import os
import sys
import textwrap
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_check  # noqa: E402
import art_review  # noqa: E402
import page_proof  # noqa: E402
import panel_spec  # noqa: E402
import safe_write  # noqa: E402

QUEUE_ISSUES = ("issue-02", "issue-03")
SCENE_DIR = Path("scenes")
REVIEW_DIR = Path("docs/art-review")
JSON_REL = Path("docs/art-review/draw-queue.json")
MD_REL = Path("docs/art-review/draw-queue.md")
BIBLE_REL = Path("docs/SERIES-BIBLE.md")
WAITING = {
    ("issue-03", "p06"),
    ("issue-03", "p21"),
    ("issue-03", "p34"),
    ("issue-03", "p36"),
}
WAITING_NOTE = "waiting on Jermont's decision"
LOOK_HEADING_RE = "photo-real"


class QueueError(Exception):
    """One plain queue refusal."""


def plain_text(value):
    chars = []
    for char in str(value):
        code = ord(char)
        if code < 32 or code == 127 or 0x80 <= code <= 0x9F:
            chars.append(" ")
        else:
            chars.append(char)
    return " ".join("".join(chars).split())


def label(issue, page, panel_id):
    return f"{issue} page {page} panel {panel_id}"


def panel_id_for(entry):
    return f"p{entry['index']:02d}"


def read_repo_text(root, rel):
    root = Path(root)
    text, error = panel_spec.safe_read_text(root, root / rel)
    if error and root.is_absolute():
        prefix = str(root.resolve()) + "/"
        error = error.replace(prefix, "")
    return text, error


def load_json(root, rel, first_label):
    text, error = read_repo_text(root, rel)
    if error:
        raise QueueError(f"{first_label}: {error}")
    try:
        data = json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise QueueError(
            f"{first_label}: {rel.as_posix()}: invalid JSON: {exc}"
        ) from None
    return data


def load_look_rule(root):
    rel = BIBLE_REL
    text, error = read_repo_text(root, rel)
    if error:
        raise QueueError(error)
    lines = text.splitlines()
    heading = None
    rules = []
    current = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            if heading is not None:
                break
            title = stripped[3:].strip()
            lowered = title.lower()
            if (
                LOOK_HEADING_RE in lowered
                and "look and light" in lowered
            ):
                heading = title
            continue
        if heading is None:
            continue
        if not stripped:
            current = None
            continue
        if stripped.startswith("- "):
            current = stripped[2:].strip()
            if current:
                rules.append(current)
            continue
        if current is not None:
            rules[-1] = rules[-1] + " " + stripped
    if heading is None or not rules:
        raise QueueError(
            f"{rel.as_posix()}: photo-real look rule is missing"
        )
    return {
        "source": rel.as_posix(),
        "heading": heading,
        "rules": rules,
    }


def issue_brief_index(root, issue, first_label):
    rel = SCENE_DIR / f"{issue}.json"
    data = load_json(root, rel, first_label)
    if not isinstance(data, dict):
        raise QueueError(
            f"{first_label}: {rel.as_posix()}: top level must be an object"
        )
    if "briefs" not in data or not isinstance(data["briefs"], list):
        raise QueueError(
            f"{first_label}: {rel.as_posix()}: briefs list is missing or invalid"
        )
    return rel, data["briefs"]


def review_index(root, issue, first_label):
    rel = REVIEW_DIR / f"{issue}.json"
    data = load_json(root, rel, first_label)
    if not isinstance(data, dict):
        raise QueueError(
            f"{first_label}: {rel.as_posix()}: top level must be an object"
        )
    if "records" not in data or not isinstance(data["records"], list):
        raise QueueError(
            f"{first_label}: {rel.as_posix()}: records list is missing or invalid"
        )
    return rel, data["records"]


def index_briefs(briefs, entries_by_id, issue, scene_rel, first_label):
    by_panel = {}
    for brief in briefs:
        if not isinstance(brief, dict):
            raise QueueError(
                f"{first_label}: {scene_rel.as_posix()}: brief must be an object"
            )
        panel_id = brief.get("panel")
        if not isinstance(panel_id, str) or not panel_id.strip():
            raise QueueError(
                f"{first_label}: {scene_rel.as_posix()}: scene brief has no panel id"
            )
        panel_id = panel_id.strip()
        if panel_id in by_panel:
            entry = entries_by_id.get(panel_id)
            page = entry["page"] if entry else brief.get("page", "unknown")
            raise QueueError(
                f"{label(issue, page, panel_id)}: duplicate panel id in "
                f"{scene_rel.as_posix()}"
            )
        by_panel[panel_id] = brief
    return by_panel


def index_reviews(records, entries_by_id, issue, review_rel, first_label):
    by_panel = {}
    for record in records:
        if not isinstance(record, dict):
            raise QueueError(
                f"{first_label}: {review_rel.as_posix()}: record must be an object"
            )
        panel_id = record.get("panel")
        if not isinstance(panel_id, str) or not panel_id.strip():
            raise QueueError(
                f"{first_label}: {review_rel.as_posix()}: review record has no panel id"
            )
        panel_id = panel_id.strip()
        if panel_id in by_panel:
            entry = entries_by_id.get(panel_id)
            page = (
                record.get("page")
                if record.get("page") is not None
                else (entry["page"] if entry else "unknown")
            )
            raise QueueError(
                f"{label(issue, page, panel_id)}: duplicate panel id in "
                f"{review_rel.as_posix()}"
            )
        by_panel[panel_id] = record
    return by_panel


def required_text(mapping, keys, what, where, record_label):
    if not isinstance(mapping, dict):
        raise QueueError(f"{record_label}: {what} in {where} is missing")
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str):
            if not value.strip():
                raise QueueError(
                    f"{record_label}: {what} in {where} is missing {key}"
                )
        elif isinstance(value, list):
            if not value or not all(
                isinstance(item, str) and item.strip() for item in value
            ):
                raise QueueError(
                    f"{record_label}: {what} in {where} is missing {key}"
                )
        elif isinstance(value, dict):
            if not value:
                raise QueueError(
                    f"{record_label}: {what} in {where} is missing {key}"
                )
        else:
            raise QueueError(
                f"{record_label}: {what} in {where} is missing {key}"
            )


def clean_brief(brief, scene_rel, record_label):
    where = scene_rel.as_posix()
    if not isinstance(brief, dict):
        raise QueueError(f"{record_label}: no scene brief in {where}")
    essentials = brief.get("essentials")
    if not isinstance(essentials, str) or not essentials.strip():
        raise QueueError(
            f"{record_label}: scene brief in {where} is missing essentials"
        )
    essences = brief.get("essences")
    required_text(
        essences,
        ("emotion", "body_signal", "sensory"),
        "scene brief",
        where,
        record_label,
    )
    vibes = brief.get("vibes")
    required_text(
        vibes,
        ("light", "weather", "palette", "texture", "sound"),
        "scene brief",
        where,
        record_label,
    )
    depths = brief.get("depths")
    required_text(
        depths,
        ("foreground", "middle_ground", "background"),
        "scene brief",
        where,
        record_label,
    )
    return {
        "essentials": essentials.strip(),
        "essences": {
            key: str(essences[key]).strip()
            for key in ("emotion", "body_signal", "sensory")
        },
        "vibes": {
            "light": str(vibes["light"]).strip(),
            "weather": str(vibes["weather"]).strip(),
            "palette": [
                str(item).strip() for item in vibes["palette"]
            ],
            "texture": str(vibes["texture"]).strip(),
            "sound": str(vibes["sound"]).strip(),
        },
        "depths": {
            key: str(depths[key]).strip()
            for key in ("foreground", "middle_ground", "background")
        },
        "continuity_carry": str(brief.get("continuity_carry", "")).strip(),
    }


def proof_sizes(root, issue, first_label):
    try:
        _shown, _plan, pages, _print, _panel = page_proof.build_model(root, issue)
    except page_proof.ProofError as exc:
        raise QueueError(f"{first_label}: {exc}") from None
    sizes = {}
    for page in pages:
        for panel in page["panels"]:
            sizes[(page["number"], panel.get("panel"))] = (
                panel.get("width_px"),
                panel.get("height_px"),
            )
    return sizes


def build_queue(root):
    root = Path(root)
    old_cwd = os.getcwd()
    try:
        os.chdir(str(root))
        return _build_queue(root)
    finally:
        os.chdir(old_cwd)


def display_path(root, path):
    try:
        return Path(os.path.relpath(str(path), str(root))).as_posix()
    except ValueError:
        return Path(path).as_posix()


def estimate_page(index, entries):
    counts = {}
    for entry in entries:
        counts[entry["page"]] = counts.get(entry["page"], 0) + 1
    per_page = max(counts.values()) if counts else 1
    return max(1, (index - 1) // per_page + 1)


def scan_issue_images(root, issue, entries, first_label):
    """Return panel index -> image paths, refusing bad names and symlinks."""
    entries_by_index = {entry["index"]: entry for entry in entries}
    panel_rel = Path("panels") / issue
    panel_dir = root / panel_rel
    if panel_spec.has_symlink_component(root, panel_rel):
        raise QueueError(
            f"{first_label}: {panel_rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not panel_dir.exists():
        return {}
    if not panel_dir.is_dir():
        raise QueueError(f"{first_label}: {panel_rel.as_posix()}: not a folder")
    if panel_spec.is_unreadable_dir(panel_dir):
        raise QueueError(
            f"{first_label}: {panel_rel.as_posix()}: cannot read folder: "
            "permission denied"
        )
    files = {}

    def page_for(index):
        entry = entries_by_index.get(index)
        if entry is not None:
            return entry["page"]
        return estimate_page(index, entries)

    def scan(folder):
        if panel_spec.is_unreadable_dir(folder):
            shown = display_path(root, folder)
            raise QueueError(
                f"{first_label}: {shown}: cannot read folder: permission denied"
            )
        try:
            children = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            shown = display_path(root, folder)
            raise QueueError(
                f"{first_label}: {shown}: cannot read folder: "
                f"{exc.strerror or exc}"
            ) from None
        for path in children:
            if path.name.startswith(".") or path.name.lower() == "readme.md":
                continue
            shown = display_path(root, path)
            if path.is_symlink():
                match = art_check.PANEL_FILE_RE.match(path.name)
                if match and f"issue-{match.group(1)}" == issue:
                    index = int(match.group(2))
                    panel_id = f"p{index:02d}"
                    raise QueueError(
                        f"{label(issue, page_for(index), panel_id)}: image "
                        f"file {shown} is a symlink; refusing to read outside "
                        "the repo"
                    )
                raise QueueError(
                    f"{first_label}: {shown}: path is a symlink; refusing to "
                    "read outside the repo"
                )
            if path.is_dir():
                scan(path)
                continue
            if not path.is_file():
                continue
            if path.suffix.lower() not in art_check.ART_EXT:
                continue
            match = art_check.PANEL_FILE_RE.match(path.name)
            if not match or f"issue-{match.group(1)}" != issue:
                raise QueueError(
                    f"{issue} page unknown panel {path.name}: drawn image "
                    f"{shown} has no queue record"
                )
            index = int(match.group(2))
            if index not in entries_by_index:
                panel_id = f"p{index:02d}"
                raise QueueError(
                    f"{label(issue, page_for(index), panel_id)}: drawn "
                    f"image {shown} has no queue record"
                )
            files.setdefault(index, []).append(path)

    scan(panel_dir)
    return files


def draw_files(root, issue, page, panel_id, paths, width, height):
    record_label = label(issue, page, panel_id)
    checked = []
    for path in sorted(paths, key=lambda item: item.name):
        shown = display_path(root, path)
        size, reason = art_check.inspect_image(root, path)
        if size is None:
            raise QueueError(f"{record_label}: image file {shown}: {reason}")
        actual_w, actual_h = size
        if actual_w != width or actual_h != height:
            raise QueueError(
                f"{record_label}: drawn image {shown} is {actual_w} x "
                f"{actual_h} pixels, does not match the declared box size "
                f"{width} x {height}"
            )
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise QueueError(
                f"{record_label}: image file {shown}: cannot read: "
                f"{exc.strerror or exc}"
            ) from None
        checked.append((shown, actual_w, actual_h, data))
    if len(checked) > 1:
        first_data = checked[0][3]
        if any(item[3] != first_data for item in checked[1:]):
            names = ", ".join(item[0] for item in checked)
            raise QueueError(
                f"{record_label}: same panel has two image files that "
                f"differ: {names}"
            )
    chosen = checked[0]
    return {
        "drawn": True,
        "drawn_width": chosen[1],
        "drawn_height": chosen[2],
        "actual_width": chosen[1],
        "actual_height": chosen[2],
        "drawn_file": chosen[0],
    }


def progress_line(row):
    return (
        f"{row['issue']} missing {row['missing']} ready {row['ready']} "
        f"drawn {row['drawn']} waiting {row['waiting']}"
    )


def missing_fields(review):
    missing = []
    for key in ("shot", "angle", "lens"):
        value = review.get(key)
        if (
            not isinstance(value, str)
            or not value.strip()
            or value.strip().lower() == "unset"
        ):
            missing.append(key)
    return missing


def _build_queue(root):
    look = load_look_rule(root)
    try:
        issues = dict(art_review.discover_issues(root))
    except art_review.ReviewError as exc:
        raise QueueError(str(exc)) from None
    issue_rows = []
    ready = []
    drawn = []
    waiting = []
    for issue in QUEUE_ISSUES:
        script_file = issues.get(issue)
        if script_file is None:
            continue
        try:
            entries = art_review.script_panels(root, script_file)
        except art_review.ReviewError as exc:
            raise QueueError(str(exc)) from None
        if not entries:
            continue
        entries_by_id = {panel_id_for(entry): entry for entry in entries}
        first_entry = entries[0]
        first_entry_label = label(
            issue, first_entry["page"], panel_id_for(first_entry)
        )
        images_by_index = scan_issue_images(
            root, issue, entries, first_entry_label
        )
        missing_entries = [
            entry for entry in entries if entry["index"] not in images_by_index
        ]
        first_missing = missing_entries[0] if missing_entries else first_entry
        first_label = label(
            issue, first_missing["page"], panel_id_for(first_missing)
        )
        scene_rel, briefs = issue_brief_index(root, issue, first_label)
        review_rel, records = review_index(root, issue, first_label)
        briefs_by_id = index_briefs(
            briefs, entries_by_id, issue, scene_rel, first_label
        )
        reviews_by_id = index_reviews(
            records, entries_by_id, issue, review_rel, first_label
        )
        sizes = proof_sizes(root, issue, first_label)
        ready_count = 0
        drawn_count = 0
        waiting_count = 0
        for entry in entries:
            panel_id = panel_id_for(entry)
            page = entry["page"]
            record_label = label(issue, page, panel_id)
            paths = images_by_index.get(entry["index"], [])
            is_drawn = bool(paths)
            brief = briefs_by_id.get(panel_id)
            if brief is None:
                raise QueueError(
                    f"{record_label}: no scene brief in {scene_rel.as_posix()}"
                )
            scene = clean_brief(brief, scene_rel, record_label)
            review = reviews_by_id.get(panel_id)
            if review is None:
                if is_drawn:
                    raise QueueError(
                        f"{record_label}: drawn panel review record is "
                        "missing its shot, angle or lens in "
                        f"{review_rel.as_posix()}"
                    )
                raise QueueError(
                    f"{record_label}: no shot or lens in {review_rel.as_posix()}"
                )
            missing_review = missing_fields(review)
            if missing_review:
                if is_drawn:
                    raise QueueError(
                        f"{record_label}: drawn panel review record is "
                        "missing its shot, angle or lens "
                        f"({', '.join(missing_review)}) in "
                        f"{review_rel.as_posix()}"
                    )
                if "shot" in missing_review or "lens" in missing_review:
                    raise QueueError(
                        f"{record_label}: no shot or lens in "
                        f"{review_rel.as_posix()}"
                    )
                raise QueueError(
                    f"{record_label}: no angle in {review_rel.as_posix()}"
                )
            shot = review.get("shot")
            lens = review.get("lens")
            angle = review.get("angle")
            proof = sizes.get((page, entry["panel"]))
            width = entry["width"]
            height = entry["height"]
            if proof is None or proof[0] is None or proof[1] is None:
                raise QueueError(
                    f"{record_label}: panel size {width} x {height} does not "
                    "match the panel box (no panel box size)"
                )
            box_w, box_h = int(proof[0]), int(proof[1])
            if width != box_w or height != box_h:
                raise QueueError(
                    f"{record_label}: panel size {width} x {height} does not "
                    f"match the panel box {box_w} x {box_h}"
                )
            state = {
                "drawn": False,
                "drawn_width": None,
                "drawn_height": None,
                "actual_width": None,
                "actual_height": None,
                "drawn_file": None,
            }
            if is_drawn:
                state = draw_files(
                    root, issue, page, panel_id, paths, width, height
                )
            is_waiting = (issue, panel_id) in WAITING
            if is_waiting:
                status = "waiting"
                waiting_on = "Jermont decision"
            elif is_drawn:
                status = "drawn"
                waiting_on = None
            else:
                status = "ready"
                waiting_on = None
            record = {
                "issue": issue,
                "page": page,
                "panel": panel_id,
                "panel_number": entry["panel"],
                "image_file": f"{issue}_p{entry['index']:02d}_inks.png",
                "width": width,
                "height": height,
                "status": status,
                "waiting_on": waiting_on,
                "drawn": state["drawn"],
                "drawn_width": state["drawn_width"],
                "drawn_height": state["drawn_height"],
                "actual_width": state["actual_width"],
                "actual_height": state["actual_height"],
                "drawn_file": state["drawn_file"],
                "shot": shot.strip(),
                "angle": angle.strip(),
                "lens": lens.strip(),
                "scene": scene,
                "photo_real_look": look,
            }
            if is_waiting:
                waiting.append(record)
                waiting_count += 1
            elif is_drawn:
                drawn.append(record)
                drawn_count += 1
            else:
                ready.append(record)
                ready_count += 1
        issue_rows.append(
            {
                "issue": issue,
                "missing": len(entries) - drawn_count,
                "ready": ready_count,
                "drawn": drawn_count,
                "waiting": waiting_count,
            }
        )
    data = {
        "generated_by": "scripts/art_queue.py",
        "issues": issue_rows,
        "ready": ready,
        "drawn": drawn,
        "waiting": waiting,
    }
    summary_parts = [progress_line(row) for row in issue_rows]
    summary = "OK: " + "; ".join(summary_parts) if summary_parts else "OK: no issues"
    first_label = None
    all_records = ready + drawn + waiting
    if all_records:
        first_record = all_records[0]
        first_label = label(
            first_record["issue"], first_record["page"], first_record["panel"]
        )
    return data, render_json(data), render_markdown(data), summary, first_label


def render_json(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def wrap(text, indent=""):
    raw = str(text)
    lines = textwrap.wrap(
        " ".join(raw.split()),
        width=88,
        break_long_words=False,
        break_on_hyphens=False,
    ) or [""]
    return [indent + line for line in lines]


def md_field(lines, name, value, indent=""):
    wrapped = wrap(value)
    if len(wrapped) == 1:
        lines.append(f"{indent}- {name}: {wrapped[0]}")
    else:
        lines.append(f"{indent}- {name}:")
        for line in wrapped:
            lines.append(f"{indent}  {line}")


def md_record(lines, record):
    lines.append(
        f"### {record['issue']} page {record['page']} panel {record['panel']}"
    )
    lines.append("")
    status = record["status"]
    if status == "waiting":
        lines.append(f"- Status: {WAITING_NOTE}")
        lines.append("- Readiness: not in the ready list")
    else:
        lines.append("- Status: ready")
    md_field(lines, "Issue", record["issue"])
    md_field(lines, "Page", str(record["page"]))
    md_field(lines, "Panel id", record["panel"])
    md_field(lines, "Panel number", str(record["panel_number"]))
    md_field(lines, "Image file", record["image_file"])
    md_field(
        lines,
        "Panel box",
        f"{record['width']} x {record['height']} pixels",
    )
    if record["drawn"]:
        md_field(lines, "Drawn", "yes")
        md_field(
            lines,
            "Drawn size",
            f"{record['drawn_width']} x {record['drawn_height']} pixels",
        )
        md_field(lines, "Drawn file", record["drawn_file"])
    else:
        md_field(lines, "Drawn", "no")
    md_field(lines, "Shot", record["shot"])
    md_field(lines, "Angle", record["angle"])
    md_field(lines, "Lens", record["lens"])
    scene = record["scene"]
    md_field(lines, "Essentials", scene["essentials"])
    lines.append("- Essences:")
    for key in ("emotion", "body_signal", "sensory"):
        md_field(lines, key, scene["essences"][key], "  ")
    lines.append("- Vibes:")
    for key in ("light", "weather", "texture", "sound"):
        md_field(lines, key, scene["vibes"][key], "  ")
    md_field(
        lines, "palette", ", ".join(scene["vibes"]["palette"]), "  "
    )
    lines.append("- Depths:")
    for key, shown in (
        ("foreground", "foreground"),
        ("middle_ground", "middle ground"),
        ("background", "background"),
    ):
        md_field(lines, shown, scene["depths"][key], "  ")
    md_field(lines, "Continuity carry", scene["continuity_carry"] or "none")
    look = record["photo_real_look"]
    lines.append(
        f"- Photo-real look rule ({look['source']}): {look['heading']}"
    )
    for rule in look["rules"]:
        wrapped = wrap(rule)
        lines.append(f"  - {wrapped[0]}")
        for extra in wrapped[1:]:
            lines.append(f"    {extra}")
    lines.append("")


def render_markdown(data):
    lines = [
        "# Draw Queue",
        "",
        "This file is generated by `python scripts/art_queue.py`.",
        "Do not edit it by hand. Each record is one missing panel image in",
        "issues 02 and 03 and holds every fact needed to draw it: panel box",
        "size, scene brief, declared shot, angle and lens, and the photo-real",
        "look rule from `docs/SERIES-BIBLE.md`.",
        "Records marked waiting on Jermont's decision stay out of the ready list.",
        "Run `python scripts/art_queue.py --check` to fail when this file is",
        "out of date.",
        "",
        "## Summary",
        "",
        "| Issue | Missing panels | Ready panels | Drawn panels | "
        "Waiting on Jermont |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in data["issues"]:
        lines.append(
            f"| {row['issue']} | {row['missing']} | {row['ready']} | "
            f"{row['drawn']} | {row['waiting']} |"
        )
    lines.extend(["", "## Progress", ""])
    if not data["issues"]:
        lines.extend(["No issues in the queue.", ""])
    for row in data["issues"]:
        lines.append(f"- {progress_line(row)}")
    lines.extend(["", "## Ready panels", ""])
    if not data["ready"]:
        lines.extend(["No ready panels.", ""])
    for record in data["ready"]:
        md_record(lines, record)
    lines.extend(["", "## Drawn panels", ""])
    if not data["drawn"]:
        lines.extend(["No drawn panels.", ""])
    for record in data["drawn"]:
        md_record(lines, record)
    lines.extend(["", "## Waiting on Jermont decision", ""])
    if not data["waiting"]:
        lines.extend(["No waiting panels.", ""])
    for record in data["waiting"]:
        md_record(lines, record)
    return "\n".join(lines).rstrip() + "\n"


def write_reports(root, json_text, md_text, first_label):
    items = [(JSON_REL, json_text), (MD_REL, md_text)]
    try:
        safe_write.write_text_many(
            root,
            items,
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
    except OSError as exc:
        shown = getattr(exc, "shown", None) or JSON_REL.as_posix()
        prefix = f"{first_label}: " if first_label else ""
        raise QueueError(
            f"{prefix}cannot write {shown}: {safe_write.reason_of(exc)}"
        ) from None


def check_size_mismatch(root, expected, json_text, first_label):
    try:
        actual = json.loads(json_text)
    except ValueError as exc:
        raise QueueError(
            f"{JSON_REL.as_posix()}: invalid JSON: {exc}"
        ) from None
    if not isinstance(actual, dict):
        return
    expected_by_key = {}
    for record in expected["ready"] + expected["drawn"] + expected["waiting"]:
        expected_by_key[
            (record["issue"], record["page"], record["panel"])
        ] = record
    for group in ("ready", "drawn", "waiting"):
        records = actual.get(group)
        if not isinstance(records, list):
            continue
        for record in records:
            if not isinstance(record, dict):
                continue
            key = (
                record.get("issue"),
                record.get("page"),
                record.get("panel"),
            )
            want = expected_by_key.get(key)
            if want is None:
                continue
            width = record.get("width")
            height = record.get("height")
            if width != want["width"] or height != want["height"]:
                record_label = label(want["issue"], want["page"], want["panel"])
                raise QueueError(
                    f"{record_label}: panel size {width} x {height} does not "
                    f"match the panel box {want['width']} x {want['height']} "
                    f"in {JSON_REL.as_posix()}"
                )


def check_reports(root, expected, first_label):
    texts = {}
    for rel in (JSON_REL, MD_REL):
        path = root / rel
        if panel_spec.has_symlink_component(root, rel):
            prefix = f"{first_label}: " if first_label else ""
            raise QueueError(
                f"{prefix}{rel.as_posix()}: path is a symlink; refusing to "
                "read outside the repo"
            )
        if not path.exists():
            prefix = f"{first_label}: " if first_label else ""
            raise QueueError(
                f"{prefix}{rel.as_posix()} is missing; run "
                "python scripts/art_queue.py"
            )
        text, error = read_repo_text(root, rel)
        if error:
            prefix = f"{first_label}: " if first_label else ""
            raise QueueError(f"{prefix}{error}")
        texts[rel] = text
    check_size_mismatch(root, expected, texts[JSON_REL], first_label)
    if texts[JSON_REL] != render_json(expected):
        prefix = f"{first_label}: " if first_label else ""
        raise QueueError(
            f"{prefix}{JSON_REL.as_posix()} is out of date; run "
            "python scripts/art_queue.py"
        )
    if texts[MD_REL] != render_markdown(expected):
        prefix = f"{first_label}: " if first_label else ""
        raise QueueError(
            f"{prefix}{MD_REL.as_posix()} is out of date; run "
            "python scripts/art_queue.py"
        )
    if not expected["issues"]:
        print("OK: no issues")
    for row in expected["issues"]:
        print(progress_line(row))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/art_queue.py")
        print("       python scripts/art_queue.py --check")
        return 0
    if argv and argv not in (["--check"], ["--write"]):
        print(f"Error: unexpected argument '{panel_spec.short_arg(argv[0])}'")
        return 1
    root = Path.cwd()
    try:
        data, json_text, md_text, summary, first_label = build_queue(root)
        if argv == ["--check"]:
            check_reports(root, data, first_label)
            return 0
        write_reports(root, json_text, md_text, first_label)
        print(summary)
        return 0
    except QueueError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except Exception as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
