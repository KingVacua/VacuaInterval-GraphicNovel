#!/usr/bin/env python3
"""Turn the art fault scan into a repair queue grouped by fault.

Usage:
  python scripts/art_repair_queue.py
  python scripts/art_repair_queue.py --write
  python scripts/art_repair_queue.py --check
  python scripts/art_repair_queue.py --help

The queue reads the scan result in docs/art-review/art-fault-scan.json and
the landed records it names. It writes docs/art-review/art-repair-queue.json
and docs/art-review/art-repair-queue.md through scripts/safe_write.py.
Each row has the issue, panel, fault, brief claim, the record field and its
value, and the smallest fix (correct the record or redraw the panel). Rows
are grouped by fault so one pass can take one fault at a time.

The same run reads the character check and writes
docs/art-review/art-character-check.json,
docs/art-review/art-character-check.md and the single decisions page
docs/art-review/art-decisions.md. The page has scene fault rows first and
character fact rows after, each ordered by issue then panel, with the plain
question, the brief or sheet value, the panel value and the cost of each
choice.

--check fails when the queue, the character check or the decisions page is
missing or stale against the records, or when an answer in
art-decisions-answers.json names a row that no longer exists. It never
changes art.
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
import safe_write  # noqa: E402
import art_character_check  # noqa: E402
import art_decisions_report  # noqa: E402

REVIEW_DIR = Path("docs/art-review")
POSE_DIR = Path("poses")
SCAN_JSON_REL = Path("docs/art-review/art-fault-scan.json")
QUEUE_JSON_REL = Path("docs/art-review/art-repair-queue.json")
QUEUE_MD_REL = Path("docs/art-review/art-repair-queue.md")
DECISIONS_MD_REL = Path("docs/art-review/art-decisions.md")
REPO = Path(".")
FAULT_TYPES = (
    "hair",
    "light",
    "blood",
    "lid_pattern",
    "arm_hand_pose",
    "strap",
    "age",
)
FAULT_PLAIN = {
    "hair": "hair colour",
    "light": "light",
    "blood": "blood amount",
    "lid_pattern": "lid pattern",
    "arm_hand_pose": "hand pose",
    "strap": "strap",
    "age": "age",
}
FAULT_WRONG_PLAIN = {
    "hair": "The plan mentions hair. The record does not state the hair colour.",
    "light": "The scene states one light. The record tells of a different light.",
    "blood": "The plan mentions blood. The record does not say how much blood shows.",
    "lid_pattern": (
        "The scene states the pattern on the iron well lid. The record does "
        "not state that pattern."
    ),
    "arm_hand_pose": (
        "The hand pose written for the panel does not match the hand pose "
        "in the plan and notes."
    ),
    "strap": (
        "The plan mentions a padded strap. The record does not say the strap "
        "is padded."
    ),
    "age": (
        "The record states an age. The fields that must state the age do not "
        "state it."
    ),
}
CHARACTER_WRONG_PLAIN = {
    "age": (
        "The character sheet gives this age. The panel record tells of a "
        "different age."
    ),
    "hair": (
        "The character sheet gives this hair. The panel record tells of a "
        "different hair look."
    ),
    "build": (
        "The character sheet gives this build. The panel record tells of a "
        "different build."
    ),
    "marks": (
        "The character sheet gives this fixed mark. The panel record tells "
        "of a different mark."
    ),
}
TARGET_FIELD = {
    "hair": "camera_notes",
    "light": "camera_notes",
    "blood": "anatomy_notes",
    "lid_pattern": "camera_notes",
    "arm_hand_pose": "poses figures[].hands",
    "strap": "proportions_notes",
    "age": "proportions_notes",
}


class QueueError(Exception):
    """One plain refusal line for an unreadable or unwritable input."""


def clean(value):
    return " ".join(str(value if value is not None else "").split()).strip()


def plain_text(value):
    chars = []
    for char in str(value):
        code = ord(char)
        if code < 32 or code == 127 or 0x80 <= code <= 0x9F:
            chars.append(" ")
        else:
            chars.append(char)
    return " ".join("".join(chars).split())


def short(value, limit=180):
    text = clean(value)
    if len(text) > limit:
        return text[: limit - 3].rstrip() + "..."
    return text


def read_json(root, rel):
    if panel_spec.has_symlink_component(root, rel):
        raise QueueError(
            f"cannot read {rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise QueueError(f"cannot read {rel.as_posix()}: file is missing")
    if not path.is_file():
        raise QueueError(f"cannot read {rel.as_posix()}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise QueueError(f"cannot read {rel.as_posix()}: {error}")
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise QueueError(
            f"cannot read {rel.as_posix()}: invalid JSON: {exc}"
        ) from None


def read_records(root, rel):
    """Read a side map, returning {} when it is missing or unreadable."""
    try:
        data = read_json(root, rel)
    except QueueError:
        return {}
    records = data.get("records") if isinstance(data, dict) else None
    if not isinstance(records, list):
        return {}
    found = {}
    for record in records:
        if isinstance(record, dict) and isinstance(record.get("panel"), str):
            found[record["panel"].strip()] = record
    return found


def load_scan(root):
    data = read_json(root, SCAN_JSON_REL)
    if not isinstance(data, dict):
        raise QueueError(
            f"cannot read {SCAN_JSON_REL.as_posix()}: top level must be an object"
        )
    flagged = data.get("flagged")
    if not isinstance(flagged, list):
        raise QueueError(
            f"cannot read {SCAN_JSON_REL.as_posix()}: flagged list is missing"
        )
    return data


def record_field_and_value(record, pose, fault):
    """Return the record field and current value that carry the fault fact."""
    if isinstance(record, dict):
        checks = record.get("fault_checks")
        if isinstance(checks, dict) and fault in checks:
            return f"fault_checks.{fault}", short(checks.get(fault)) or "(empty)"
    if fault == "arm_hand_pose":
        figures = pose.get("figures") if isinstance(pose, dict) else None
        hands = []
        if isinstance(figures, list):
            for figure in figures:
                if not isinstance(figure, dict):
                    continue
                who = clean(figure.get("who")) or "figure"
                values = figure.get("hands")
                if isinstance(values, dict):
                    for side in sorted(values):
                        value = clean(values.get(side))
                        if value:
                            hands.append(f"{who} {side}: {value}")
        if hands:
            return TARGET_FIELD[fault], short("; ".join(hands))
        return TARGET_FIELD[fault], "(absent)"
    if isinstance(record, dict):
        if fault == "hair":
            for key in ("proportions_notes", "anatomy_notes", "camera_notes"):
                if isinstance(record.get(key), str) and re.search(
                    r"\bhair\b", record.get(key), re.I
                ):
                    return key, short(record.get(key))
        if fault == "light":
            value = clean(record.get("camera_notes"))
            return "camera_notes", short(value) or "(absent)"
        if fault == "blood":
            for key in ("anatomy_notes", "camera_notes"):
                if isinstance(record.get(key), str) and re.search(
                    r"\b(blood|pool|puddle|spread)\b", record.get(key), re.I
                ):
                    return key, short(record.get(key))
        if fault == "lid_pattern":
            for key in (
                "proportions_notes",
                "anatomy_notes",
                "camera_notes",
            ):
                if isinstance(record.get(key), str) and re.search(
                    r"\b(lid|horn)\b", record.get(key), re.I
                ):
                    return key, short(record.get(key))
        if fault == "strap":
            for key in (
                "proportions_notes",
                "anatomy_notes",
                "camera_notes",
            ):
                if isinstance(record.get(key), str) and re.search(
                    r"\b(strap|padded|cuff)\b", record.get(key), re.I
                ):
                    return key, short(record.get(key))
        if fault == "age":
            for key in ("camera_notes", "proportions_notes", "anatomy_notes"):
                if isinstance(record.get(key), str) and re.search(
                    r"\b(twenties|thirties|forties|fifties|sixties|"
                    r"seventies|eighties|\d{1,2}[- ]years?[- ]old|\d0s)\b",
                    record.get(key),
                    re.I,
                ):
                    return key, short(record.get(key))
    field = TARGET_FIELD.get(fault, "record")
    if isinstance(record, dict):
        value = clean(record.get(field))
        if value:
            return field, short(value)
    return field, "(absent)"


def smallest_fix(item, field):
    fault = item.get("fault", "")
    claim = clean(item.get("brief_claim")) or fault
    if fault == "arm_hand_pose":
        return (
            "Redraw the panel to the recorded pose, or correct the pose "
            "record if the picture is right."
        )
    if fault == "age":
        return (
            "Redraw the panel to the stated age, or add the age assertion "
            "if the face reads true."
        )
    return f"Correct the record: assert {claim} in {field}."


def build_queue(root):
    scan = load_scan(root)
    reviews = {}
    poses = {}
    groups = {fault: [] for fault in FAULT_TYPES}
    totals = {fault: 0 for fault in FAULT_TYPES}
    for item in scan["flagged"]:
        if not isinstance(item, dict):
            continue
        issue = clean(item.get("issue"))
        panel = clean(item.get("panel"))
        fault = clean(item.get("fault"))
        if fault not in groups:
            groups[fault] = []
            totals[fault] = 0
        if issue not in reviews:
            reviews[issue] = read_records(
                root, REVIEW_DIR / f"{issue}.json"
            )
            poses[issue] = read_records(root, POSE_DIR / f"{issue}.json")
        record = reviews[issue].get(panel)
        pose = poses[issue].get(panel)
        field, value = record_field_and_value(record, pose, fault)
        row = {
            "issue": issue,
            "panel": panel,
            "fault": fault,
            "brief_claim": clean(item.get("brief_claim")),
            "missing": clean(item.get("missing")),
            "record_field": field,
            "record_value": value,
            "smallest_fix": smallest_fix(item, field),
        }
        groups[fault].append(row)
        totals[fault] = totals.get(fault, 0) + 1
    group_rows = [
        {"fault": fault, "count": len(rows), "rows": rows}
        for fault, rows in groups.items()
    ]
    data = {
        "generated_by": "scripts/art_repair_queue.py",
        "source": SCAN_JSON_REL.as_posix(),
        "fault_types": list(groups.keys()),
        "totals": totals,
        "groups": group_rows,
        "unparsed": scan.get("unparsed", []),
    }
    return data, render_json(data), render_markdown(data)


def render_json(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def md_cell(value):
    return clean(value).replace("|", "\\|")


DECISION_COSTS = (
    "Small: change the text record for this panel, then rerun the art "
    "reports.",
    "Large: draw the panel again, check it again, then rerun the art "
    "reports.",
)


def decision_table(rows):
    lines = [
        "| Issue | Panel | Row | What is wrong | Question | Brief or sheet "
        "value | Panel value | Cost if you correct the record | Cost if you "
        "redraw the panel |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    if not rows:
        lines.append("| - | - | - | No rows. | - | - | - | - | - |")
    for row in rows:
        if row["kind"] == art_decisions_report.KIND_SCENE:
            label = f"Scene: {FAULT_PLAIN.get(row['fault'], row['fault'])}"
            wrong = FAULT_WRONG_PLAIN.get(
                row["fault"],
                "The record does not state a fact the plan states.",
            )
            source_value = row["brief_value"]
        else:
            label = f"Character: {row['character']} {row['field']}"
            wrong = CHARACTER_WRONG_PLAIN.get(
                row["field"],
                "The panel record disagrees with the character sheet.",
            )
            source_value = row["sheet_value"]
        lines.append(
            "| {issue} | {panel} | {label} | {wrong} | {question} | "
            "{source} | {panel_value} | {small} | {large} |".format(
                issue=md_cell(row["issue"]),
                panel=md_cell(row["panel"]),
                label=md_cell(label),
                wrong=md_cell(wrong),
                question=md_cell(art_decisions_report.QUESTION),
                source=md_cell(short(source_value)),
                panel_value=md_cell(short(row["panel_value"])),
                small=md_cell(DECISION_COSTS[0]),
                large=md_cell(DECISION_COSTS[1]),
            )
        )
    return lines


def render_decisions(data, character_data):
    scene = art_decisions_report.scene_rows(data)
    character = art_decisions_report.character_rows(character_data)
    lines = [
        "# Art Decisions",
        "",
        "This file is generated by `python scripts/art_repair_queue.py` from",
        "the repair queue in `docs/art-review/art-repair-queue.json` and the",
        "character check in `docs/art-review/art-character-check.json`.",
        "Do not edit it by hand. It has one short row for each art decision.",
        "Scene fault rows come first, then character fact rows. Each group is",
        "ordered by issue and then panel. Each row says what is wrong, the",
        "plain question to answer, the brief or sheet value, the panel value,",
        "and the work each choice costs.",
        "",
        f"Totals: {len(scene)} scene fault rows, {len(character)} character "
        f"fact rows.",
        "",
        f"## Scene fault rows ({len(scene)})",
        "",
    ]
    lines.extend(decision_table(scene))
    lines.extend(["", f"## Character fact rows ({len(character)})", ""])
    lines.extend(decision_table(character))
    if data.get("unparsed"):
        lines.extend(["", "## Records that could not be read", ""])
        for item in data["unparsed"]:
            if isinstance(item, dict):
                lines.append(
                    f"- {item.get('issue')}: {item.get('reason')}"
                )
    return "\n".join(lines).rstrip() + "\n"


def render_markdown(data):
    lines = [
        "# Art Repair Queue",
        "",
        "This file is generated by `python scripts/art_repair_queue.py`.",
        "Do not edit it by hand. It turns the scan result in",
        "`docs/art-review/art-fault-scan.json` into one row per flagged panel.",
        "Rows are grouped by fault so one pass can take one fault at a time.",
        "Each row names the record field and current value and the smallest",
        "fix: correct the record or redraw the panel. It never changes art.",
        "",
        "## Totals",
        "",
    ]
    for fault in data["fault_types"]:
        lines.append(f"- {fault}: {data['totals'].get(fault, 0)}")
    for group in data["groups"]:
        lines.extend(
            [
                "",
                f"## {group['fault']} ({group['count']})",
                "",
            ]
        )
        if not group["rows"]:
            lines.append("No flagged panels.")
            continue
        lines.append(
            "| Issue | Panel | Fault | Brief claim | Record field | "
            "Record value | Smallest fix |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for row in group["rows"]:
            lines.append(
                "| {issue} | {panel} | {fault} | {brief_claim} | "
                "{record_field} | {record_value} | {smallest_fix} |".format(
                    issue=md_cell(row["issue"]),
                    panel=md_cell(row["panel"]),
                    fault=md_cell(row["fault"]),
                    brief_claim=md_cell(row["brief_claim"]),
                    record_field=md_cell(row["record_field"]),
                    record_value=md_cell(row["record_value"]),
                    smallest_fix=md_cell(row["smallest_fix"]),
                )
            )
    lines.extend(["", "## Unparsed records", ""])
    unparsed = data.get("unparsed") or []
    if not unparsed:
        lines.append("No unparsed records.")
    for item in unparsed:
        if isinstance(item, dict):
            panel = f" {item.get('panel')}" if item.get("panel") else ""
            lines.append(
                f"- {item.get('issue')}{panel}: {item.get('reason')}"
            )
    return "\n".join(lines).rstrip() + "\n"


def write_queue(
    root, json_text, md_text, decisions_text, character_json, character_md
):
    outputs = (
        (QUEUE_JSON_REL, json_text),
        (QUEUE_MD_REL, md_text),
        (DECISIONS_MD_REL, decisions_text),
        (art_character_check.JSON_REL, character_json),
        (art_character_check.MD_REL, character_md),
    )
    for rel, _ in outputs:
        if panel_spec.has_symlink_component(root, rel):
            raise QueueError(
                f"cannot write {rel.as_posix()}: path is a symlink; "
                "refusing to write through it"
            )
    try:
        safe_write.write_text_many(
            root,
            list(outputs),
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
    except OSError as exc:
        shown = getattr(exc, "shown", None) or QUEUE_JSON_REL.as_posix()
        raise QueueError(
            f"cannot write {shown}: {safe_write.reason_of(exc)}"
        ) from None


def read_text(root, rel):
    if panel_spec.has_symlink_component(root, rel):
        return None
    path = root / rel
    if not path.is_file():
        return None
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        return None
    return text


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if "--help" in argv or "-h" in argv:
            print("Usage: python scripts/art_repair_queue.py")
            print("       python scripts/art_repair_queue.py --write")
            print("       python scripts/art_repair_queue.py --check")
            return 0
        if any(arg not in ("--write", "--check") for arg in argv):
            bad = next(
                arg for arg in argv if arg not in ("--write", "--check")
            )
            print(f"Error: unknown argument {bad!r}")
            return 1
        if "--write" in argv and "--check" in argv:
            print("Error: choose either --write or --check, not both")
            return 1
        root = Path.cwd()
        data, json_text, md_text = build_queue(root)
        character_data, character_json, character_md = (
            art_character_check.build_report(root)
        )
        decisions_text = render_decisions(data, character_data)
        if "--check" in argv:
            if (
                read_text(root, QUEUE_JSON_REL) != json_text
                or read_text(root, QUEUE_MD_REL) != md_text
            ):
                print(
                    "Error: repair queue is stale against the scan; "
                    "run python scripts/art_repair_queue.py --write"
                )
                return 1
            if (
                read_text(root, art_character_check.JSON_REL)
                != character_json
                or read_text(root, art_character_check.MD_REL)
                != character_md
            ):
                print(
                    "Error: character check report is stale against the "
                    "records; run python scripts/art_character_check.py "
                    "--write"
                )
                return 1
            if read_text(root, DECISIONS_MD_REL) != decisions_text:
                print(
                    "Error: decision page is stale against the queue; "
                    "run python scripts/art_repair_queue.py --write"
                )
                return 1
            answers = art_decisions_report.load_answers(root)
            rows = art_decisions_report.build_rows(data, character_data)
            covered = art_decisions_report.resolve_answers(rows, answers)
            print(
                "OK: art repair queue, character check and decision page are "
                f"current; {len(covered)} answered, {len(rows) - len(covered)} "
                "open"
            )
            return 0
        write_queue(
            root,
            json_text,
            md_text,
            decisions_text,
            character_json,
            character_md,
        )
        counts = " ".join(
            f"{fault} {data['totals'].get(fault, 0)}"
            for fault in data["fault_types"]
        )
        print(
            f"Art repair queue: {counts}; character flagged "
            f"{character_data['totals']['flagged']}"
        )
        return 0
    except (QueueError, art_character_check.CharacterError) as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except art_decisions_report.AnswerError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
