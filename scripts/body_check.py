#!/usr/bin/env python3
"""Body and pose check for the Unacceptable graphic novel.

Reads poses/issue-NN.json, the script and the scenes file. Refuses a record
that breaks a real body limit, a panel with a person and no figure record, an
action against pain or fatigue without a story reason, and any panel not
signed pass with a reviewer and a date.

Usage:
  python scripts/body_check.py [issue]
  python scripts/body_check.py --sheet issue-01
"""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402
import art_check  # noqa: E402

RULES_REL = Path("spec/body_rules.json")
PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")
TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def clean(value):
    return " ".join(str(value or "").split())


def is_unset(value):
    text = clean(value)
    return text.lower().startswith("unset:") and text.endswith("?")


def issue_has_art(root, issue):
    folder = root / "panels" / issue
    if not folder.is_dir():
        return False
    images, _ = art_check.collect_art_files(folder, root)
    return bool(images)


def drawn_panel_ids(root, issue):
    folder = root / "panels" / issue
    if not folder.is_dir() or folder.is_symlink():
        return set()
    images, _ = art_check.collect_art_files(folder, root)
    prefix = f"{issue}_p"
    drawn = set()
    for path in images:
        if path.name.startswith(prefix):
            number = path.name[len(prefix):].split("_", 1)[0]
            if number.isdigit():
                drawn.add(f"p{int(number):02d}")
    return drawn


def load_json(root, rel, errors):
    text, error = panel_spec.safe_read_text(root, Path(rel))
    if error:
        errors.append(error)
        return None
    try:
        return json.loads(text)
    except ValueError as exc:
        errors.append(f"{rel}: invalid JSON: {exc}")
        return None


def issue_folder(raw):
    text = clean(raw)
    if re.fullmatch(r"[0-9]+", text):
        return f"issue-{int(text):02d}"
    if re.fullmatch(r"issue-[0-9]+", text):
        return text
    return None


def issue_list(root, requested):
    script_dir = root / "script"
    if requested is not None:
        folder = issue_folder(requested)
        if folder is None:
            return [], f"issue name must look like issue-01"
        if not (script_dir / folder / "script.md").is_file():
            return [], f"script/{folder}/script.md is not found"
        return [folder], None
    if not script_dir.is_dir():
        return [], None
    folders = []
    for child in sorted(script_dir.iterdir(), key=lambda p: p.name):
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        if (child / "script.md").is_file():
            folders.append(child.name)
    return folders, None


def parse_script_panels(text):
    panels = []
    page = None
    current = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            current = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            number = int(panel_match.group(1))
            current = {
                "id": f"p{len(panels) + 1:02d}",
                "page": page,
                "panel": number,
                "fields": {},
            }
            panels.append(current)
            continue
        if current is not None:
            match = FIELD_RE.match(line)
            if match:
                label = match.group(1).strip().lower()
                value = match.group(2).strip()
                current["fields"].setdefault(label, []).append(value)
    return panels


def script_has_person(panel, rules):
    body_words = {str(item).lower() for item in rules.get("body_words", [])}
    cast_names = {str(item).lower() for item in rules.get("cast_names", [])}
    pronouns = {str(item).lower() for item in rules.get("pronouns", [])}
    for label, values in panel["fields"].items():
        if label not in ("action", "art notes", "shot / framing"):
            continue
        for value in values:
            value = re.sub(
                r"\b(?:face\s+down|(?:turned|turn|turns)\s+back)\b",
                "",
                value,
                flags=re.I,
            )
            value = re.sub(r"\b\w+-back\b", "", value, flags=re.I)
            for raw in TOKEN_RE.findall(value):
                if len(raw) > 1 and raw.isupper():
                    continue
                token = raw.lower()
                if token.endswith("'s"):
                    base = token[:-2]
                    if base in body_words:
                        return True
                    continue
                if token in body_words or token in cast_names:
                    return True
                if label == "action" and token in pronouns:
                    return True
    return False


def scene_state(brief):
    state = brief.get("world_state", {})
    if isinstance(state, dict):
        pain = state.get("pain", 0)
        fatigue = state.get("fatigue", 0)
        return int(pain) if isinstance(pain, int) else 0, (
            int(fatigue) if isinstance(fatigue, int) else 0
        )
    text = str(state)
    match = re.search(r"pain\s+(\d+).*?fatigue\s+(\d+)", text, re.I | re.S)
    if not match:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def check_issue(root, issue, rules, errors):
    script_rel = Path("script") / issue / "script.md"
    text, error = panel_spec.safe_read_text(root, script_rel)
    if error:
        errors.append(error)
        return 0, 0
    panels = parse_script_panels(text)
    script_ids = [panel["id"] for panel in panels]
    poses_rel = Path("poses") / f"{issue}.json"
    scenes_rel = Path("scenes") / f"{issue}.json"
    poses = load_json(root, poses_rel, errors)
    draft_no_art = not issue_has_art(root, issue)
    drawn_panels = drawn_panel_ids(root, issue)
    if not (root / scenes_rel).exists() and draft_no_art:
        scenes = {"briefs": []}
    else:
        scenes = load_json(root, scenes_rel, errors)
    if not isinstance(poses, dict) or not isinstance(scenes, dict):
        return 0, 0
    records = poses.get("records")
    brief_list = scenes.get("briefs")
    if not isinstance(records, list):
        errors.append(f"{poses_rel.as_posix()}: records must be a list")
        return 0, 0
    if not isinstance(brief_list, list):
        errors.append(f"{scenes_rel.as_posix()}: briefs must be a list")
        return 0, 0
    briefs = {
        brief.get("panel"): brief
        for brief in brief_list
        if isinstance(brief, dict)
    }
    record_by_panel = {}
    for record in records:
        if not isinstance(record, dict):
            errors.append(f"{poses_rel.as_posix()}: record must be an object")
            continue
        panel_id = record.get("panel")
        if panel_id in record_by_panel:
            errors.append(f"Error: {panel_id}: duplicate pose record")
            continue
        record_by_panel[panel_id] = record
    for panel_id in script_ids:
        if panel_id not in record_by_panel:
            errors.append(f"Error: {panel_id}: missing pose record")
    for panel_id in record_by_panel:
        if panel_id not in script_ids:
            errors.append(
                f"Error: {panel_id}: pose record has no script panel"
            )

    postures = set(rules.get("postures", []))
    limits = rules.get("limits", {})
    heavy_postures = set(rules.get("heavy_postures", []))
    heavy_words = {str(item).lower() for item in rules.get("heavy_action_words", [])}
    pain_limit = int(rules.get("pain_limit", 7))
    fatigue_limit = int(rules.get("fatigue_limit", 8))
    body_words = {str(item).lower() for item in rules.get("body_words", [])}
    ignore_words = {str(item).lower() for item in rules.get("ignore_words", [])}
    figures_total = 0
    for panel in panels:
        panel_id = panel["id"]
        panel_draft = panel_id not in drawn_panels
        record = record_by_panel.get(panel_id)
        if record is None:
            continue
        figures = record.get("figures")
        if not isinstance(figures, list):
            errors.append(f"Error: {panel_id}: figures must be a list")
            continue
        has_person = script_has_person(panel, rules)
        if has_person and not figures:
            errors.append(
                f"Error: {panel_id}: shows a person but has no figure record"
            )
        if not has_person and figures:
            errors.append(
                f"Error: {panel_id}: has no body in frame but names a figure"
            )
        brief = briefs.get(panel_id)
        missing_state = brief is None
        if missing_state:
            pain = fatigue = None
        else:
            pain, fatigue = scene_state(brief)
        action = clean(record.get("action", "")).lower()
        action_words = set(TOKEN_RE.findall(action))
        heavy_action = bool(action_words & heavy_words)
        for figure in figures:
            if not isinstance(figure, dict):
                errors.append(f"Error: {panel_id}: figure must be an object")
                continue
            figures_total += 1
            who = clean(figure.get("who", "?"))
            posture = figure.get("posture")
            if posture not in postures:
                if not (panel_draft and is_unset(posture)):
                    errors.append(
                        f"Error: {panel_id} {who}: posture {posture!r} not in the list"
                    )
            if not clean(figure.get("support")):
                errors.append(f"Error: {panel_id} {who}: no support named")
            hands = figure.get("hands")
            if not isinstance(hands, dict) or not any(
                clean(value) for value in hands.values()
            ):
                errors.append(f"Error: {panel_id} {who}: no hand record")
                hands = {}
            joints = figure.get("joints") or {}
            if not isinstance(joints, dict):
                errors.append(f"Error: {panel_id} {who}: joints must be an object")
                joints = {}
            for key, value in joints.items():
                base = re.sub(r"_(l|r)$", "", str(key))
                limit = limits.get(base)
                if limit is None:
                    errors.append(
                        f"Error: {panel_id} {who}: unknown joint {key}"
                    )
                    continue
                low, high = limit
                if panel_draft and is_unset(value):
                    continue
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not (low <= value <= high)
                ):
                    errors.append(
                        f"Error: {panel_id} {who}: {key} at {value} outside "
                        f"{low} to {high} degrees"
                    )
            if (
                (posture in heavy_postures or heavy_action)
                and (
                    missing_state
                    or pain >= pain_limit
                    or fatigue >= fatigue_limit
                )
                and not (
                    clean(record.get("story_reason"))
                    or (
                        isinstance(brief, dict)
                        and clean(brief.get("story_reason"))
                    )
                )
            ):
                label = posture if posture in heavy_postures else action
                if missing_state:
                    state_text = "unknown scene state"
                else:
                    state_text = f"pain {pain} fatigue {fatigue}"
                errors.append(
                    f"Error: {panel_id} {who}: {label} with {state_text} "
                    "and no story reason"
                )
            held_text = " ".join(
                clean(value) for value in hands.values()
            ).lower()
            held_text += " " + clean(figure.get("support", "")).lower()
            held_words = set(TOKEN_RE.findall(held_text))
            contacts = figure.get("contact") or []
            if not isinstance(contacts, list):
                contacts = []
            for contact in contacts:
                if panel_draft and is_unset(contact):
                    continue
                words = {
                    word.lower()
                    for word in TOKEN_RE.findall(str(contact))
                } - ignore_words
                if not words & (held_words | body_words):
                    errors.append(
                        f"Error: {panel_id} {who}: contact {contact!r} "
                        "names nothing a hand or body part holds"
                    )
        if record.get("result") != "pass" and not (
            panel_draft and record.get("result") == "unset"
        ):
            errors.append(
                f"Error: {panel_id}: result is {record.get('result')!r}, not pass"
            )
        reviewer = clean(record.get("reviewer"))
        if not reviewer or reviewer.lower() == "unreviewed":
            errors.append(f"Error: {panel_id}: no reviewer")
        if not clean(record.get("date")):
            errors.append(f"Error: {panel_id}: no review date")
        if not clean(record.get("note")):
            errors.append(f"Error: {panel_id}: no review note")
    return len(records), figures_total


def sheet(root, issue):
    folder = issue_folder(issue) or issue
    poses_rel = Path("poses") / f"{folder}.json"
    errors = []
    poses = load_json(root, poses_rel, errors)
    if errors or not isinstance(poses, dict) or not isinstance(
        poses.get("records"), list
    ):
        for error in errors or [f"{poses_rel.as_posix()}: records must be a list"]:
            print(f"Error: {error}")
        return 1
    for record in poses["records"]:
        panel = record.get("panel", "?")
        print(
            f"== {panel} -> panels/{folder}/{folder}_{panel}_inks.png"
        )
        for figure in record.get("figures", []):
            print(
                f"  {figure.get('who')}: {figure.get('posture')}, "
                f"support {figure.get('support')}"
            )
            print(f"    joints {figure.get('joints')}")
            print(f"    hands {figure.get('hands')}")
            print(f"    contact {figure.get('contact')}")
        print(f"  result {record.get('result')}: {record.get('note')}")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(".")
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/body_check.py [issue]")
        print("       python scripts/body_check.py --sheet issue-01")
        return 0
    if "--sheet" in argv:
        index = argv.index("--sheet")
        issue = argv[index + 1] if index + 1 < len(argv) else "01"
        return sheet(root, issue)
    if len(argv) > 1 or any(arg.startswith("-") for arg in argv):
        print(f"Error: unexpected argument '{argv[0] if argv else ''}'")
        return 1
    requested = argv[0] if argv else None
    issues, error = issue_list(root, requested)
    if error:
        print(f"Error: {error}")
        return 1
    if not issues:
        print("ok (0 panels, 0 figures)")
        return 0
    errors = []
    rules = load_json(root, RULES_REL, errors)
    if not isinstance(rules, dict):
        for line in errors:
            print(f"Error: {line}")
        return 1
    panels_total = 0
    figures_total = 0
    for issue in issues:
        panels, figures = check_issue(root, issue, rules, errors)
        panels_total += panels
        figures_total += figures
    if errors:
        for line in errors:
            print(line if line.startswith("Error:") else f"Error: {line}")
        return 1
    print(f"ok ({panels_total} panels, {figures_total} figures)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
