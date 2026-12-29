#!/usr/bin/env python3
"""Report which art decision rows are answered and the work left per issue.

Usage:
  python scripts/art_decisions_report.py
  python scripts/art_decisions_report.py --check
  python scripts/art_decisions_report.py --help

This reads docs/art-review/art-repair-queue.json,
docs/art-review/art-character-check.json and the answers file
docs/art-review/art-decisions-answers.json. One row is either a scene fault
or a character fact. Each answer names either an issue and fault, or a
character and field, with a choice ("correct_record" or "redraw") and an
optional panels list. With no panels list, one answer covers every row for
that issue and fault, or for that character and field. The character name
may be the full name or the short name. A row with no matching answer stays
open.

The default run prints the answered rows, all open rows grouped by issue
(scene and character rows together), and the count of each choice per issue.
--check fails when the answers file names an issue, panel, fault, character
or field that is not in the queue, uses another choice, or answers the same
row more than once. This script only reads; it never applies an answer to
art or records.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

QUEUE_REL = Path("docs/art-review/art-repair-queue.json")
CHARACTER_REL = Path("docs/art-review/art-character-check.json")
ANSWERS_REL = Path("docs/art-review/art-decisions-answers.json")
CHOICES = ("correct_record", "redraw")
KIND_SCENE = "scene_fault"
KIND_CHARACTER = "character_fact"
KIND_ALIASES = {
    "scene": KIND_SCENE,
    "scene_fault": KIND_SCENE,
    "character": KIND_CHARACTER,
    "character_fact": KIND_CHARACTER,
}
QUESTION = "Correct the record, or redraw the panel?"
SCENE_KIND_ORDER = 0
CHARACTER_KIND_ORDER = 1


class AnswerError(Exception):
    """One plain refusal line for an unreadable or invalid input."""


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
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise AnswerError(
            f"cannot read {shown}: path is a symlink; refusing to read "
            "outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise AnswerError(f"cannot read {shown}: file is missing")
    if not path.is_file():
        raise AnswerError(f"cannot read {shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise AnswerError(f"cannot read {shown}: {error}")
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise AnswerError(f"cannot read {shown}: invalid JSON: {exc}") from None


def load_queue_data(root):
    data = read_json(root, QUEUE_REL)
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        raise AnswerError(
            f"cannot read {QUEUE_REL.as_posix()}: groups list is missing"
        )
    return data


def load_character_data(root):
    data = read_json(root, CHARACTER_REL)
    if not isinstance(data, dict) or not isinstance(data.get("characters"), list):
        raise AnswerError(
            f"cannot read {CHARACTER_REL.as_posix()}: characters list is missing"
        )
    return data


def scene_rows(queue_data):
    rows = []
    for group in queue_data.get("groups", []):
        if not isinstance(group, dict):
            continue
        for row in group.get("rows", []):
            if not isinstance(row, dict):
                continue
            issue = clean(row.get("issue"))
            panel = clean(row.get("panel"))
            fault = clean(row.get("fault"))
            if not (issue and panel and fault):
                continue
            rows.append(
                {
                    "kind": KIND_SCENE,
                    "issue": issue,
                    "panel": panel,
                    "fault": fault,
                    "group": fault,
                    "brief_value": clean(row.get("brief_claim")),
                    "panel_value": clean(row.get("record_value")),
                }
            )
    rows.sort(key=lambda row: (row["issue"], row["panel"], row["fault"]))
    return rows


def character_rows(character_data):
    rows = []
    for entry in character_data.get("characters", []):
        if not isinstance(entry, dict):
            continue
        character = clean(entry.get("character")) or clean(entry.get("name"))
        name = clean(entry.get("name")) or character
        if not character:
            continue
        for row in entry.get("rows", []):
            if not isinstance(row, dict):
                continue
            if clean(row.get("status")) != "mismatch":
                continue
            issue = clean(row.get("issue"))
            panel = clean(row.get("panel"))
            field = clean(row.get("field"))
            if not (issue and panel and field):
                continue
            rows.append(
                {
                    "kind": KIND_CHARACTER,
                    "issue": issue,
                    "panel": panel,
                    "character": character,
                    "name": name,
                    "field": field,
                    "group": f"{name} {field}",
                    "sheet_value": clean(row.get("sheet_value")),
                    "panel_value": clean(row.get("panel_value")),
                }
            )
    rows.sort(
        key=lambda row: (
            row["issue"],
            row["panel"],
            row["character"],
            row["field"],
        )
    )
    return rows


def build_rows(queue_data, character_data):
    """Return scene and character decision rows together, ordered by issue."""
    rows = scene_rows(queue_data) + character_rows(character_data)
    rows.sort(
        key=lambda row: (
            row["issue"],
            row["panel"],
            SCENE_KIND_ORDER
            if row["kind"] == KIND_SCENE
            else CHARACTER_KIND_ORDER,
            row.get("fault", ""),
            row.get("character", ""),
            row.get("field", ""),
        )
    )
    return rows


def load_rows(root):
    return build_rows(load_queue_data(root), load_character_data(root))


def load_answers(root):
    data = read_json(root, ANSWERS_REL)
    if not isinstance(data, dict):
        raise AnswerError(
            f"cannot read {ANSWERS_REL.as_posix()}: top level must be an object"
        )
    answers = data.get("answers")
    if not isinstance(answers, list):
        raise AnswerError(
            f"cannot read {ANSWERS_REL.as_posix()}: answers list is missing"
        )
    return answers


def row_key(row):
    if row["kind"] == KIND_SCENE:
        return (KIND_SCENE, row["issue"], row["panel"], row["fault"])
    return (
        KIND_CHARACTER,
        row["character"],
        row["panel"],
        row["field"],
    )


def row_label(row):
    if row["kind"] == KIND_SCENE:
        return f"{row['issue']} {row['panel']} {row['fault']}"
    return (
        f"{row['issue']} {row['panel']} "
        f"{row['character']} {row['field']}"
    )


def validate_choice(label, entry):
    choice = clean(entry.get("choice"))
    if choice not in CHOICES:
        raise AnswerError(
            f"{label} choice must be correct_record or redraw, "
            f"got '{choice}'"
        )
    return choice


def wanted_panels(label, entry, allowed_panels, group_text, check_missing=True):
    panels = entry.get("panels")
    if panels is None:
        return sorted(allowed_panels)
    if not isinstance(panels, list) or not panels:
        raise AnswerError(
            f"{label} panels must be a non-empty list when present"
        )
    wanted = []
    for raw_panel in panels:
        panel = clean(raw_panel)
        if not isinstance(raw_panel, str) or not panel:
            raise AnswerError(f"{label} has an empty panel id")
        if check_missing and panel not in allowed_panels:
            raise AnswerError(
                f"{label} panel '{panel}' is not in the queue for "
                f"{group_text}"
            )
        if panel not in wanted:
            wanted.append(panel)
    return wanted


def resolve_answers(rows, answers):
    """Return {row_key: choice} after checking every answer against the rows."""
    queued = set()
    queues_by_issue = {}
    panels_by_scene = {}
    names_by_key = {}
    fields_by_character = {}
    panels_by_character = {}
    for row in rows:
        queued.add(row_key(row))
        if row["kind"] == KIND_SCENE:
            group = (row["issue"], row["fault"])
            panels_by_scene.setdefault(group, set()).add(row["panel"])
            queues_by_issue.setdefault(row["issue"], set()).add(row["fault"])
        else:
            canonical = row["character"]
            names_by_key[canonical.lower()] = canonical
            names_by_key[row["name"].lower()] = canonical
            fields_by_character.setdefault(canonical, set()).add(row["field"])
            panels_by_character.setdefault(
                (canonical, row["field"]), set()
            ).add(row["panel"])
    covered = {}
    for index, entry in enumerate(answers):
        label = f"answers[{index}]"
        if not isinstance(entry, dict):
            raise AnswerError(f"{label} must be an object")
        has_scene_keys = "issue" in entry or "fault" in entry
        has_character_keys = "character" in entry or "field" in entry
        if has_scene_keys and has_character_keys:
            raise AnswerError(
                f"{label} cannot mix issue or fault with character or field"
            )
        raw_kind = clean(entry.get("kind")).lower().replace("-", "_")
        if raw_kind and raw_kind not in KIND_ALIASES:
            raise AnswerError(
                f"{label} kind must be scene_fault or character_fact, "
                f"got '{clean(entry.get('kind'))}'"
            )
        if has_character_keys:
            if raw_kind and KIND_ALIASES[raw_kind] != KIND_CHARACTER:
                raise AnswerError(
                    f"{label} kind says scene_fault but the answer names a "
                    "character and field"
                )
            character_input = clean(entry.get("character"))
            if not character_input:
                raise AnswerError(f"{label} needs a character")
            canonical = names_by_key.get(character_input.lower())
            if not canonical:
                raise AnswerError(
                    f"{label} character '{character_input}' is not in the queue"
                )
            field = clean(entry.get("field"))
            if not field:
                raise AnswerError(f"{label} needs a field")
            if field not in fields_by_character.get(canonical, set()):
                raise AnswerError(
                    f"{label} field '{field}' is not in the queue for "
                    f"{canonical}"
                )
            choice = validate_choice(label, entry)
            group = (canonical, field)
            allowed_panels = panels_by_character[group]
            wanted = wanted_panels(
                label, entry, allowed_panels, f"{canonical} {field}"
            )
            for panel in wanted:
                key = (KIND_CHARACTER, canonical, panel, field)
                if key not in queued:
                    raise AnswerError(
                        f"{label} panel '{panel}' is not in the queue for "
                        f"{canonical} {field}"
                    )
                if key in covered:
                    row = next(
                        item for item in rows if row_key(item) == key
                    )
                    raise AnswerError(
                        f"{label} answers {row_label(row)} more than once"
                    )
                covered[key] = choice
            continue
        if raw_kind and KIND_ALIASES[raw_kind] != KIND_SCENE:
            raise AnswerError(
                f"{label} kind says character_fact but the answer names an "
                "issue and fault"
            )
        issue = clean(entry.get("issue"))
        if not issue:
            raise AnswerError(f"{label} needs an issue")
        if issue not in queues_by_issue:
            raise AnswerError(f"{label} issue '{issue}' is not in the queue")
        fault = clean(entry.get("fault"))
        if not fault:
            raise AnswerError(f"{label} needs a fault")
        if fault not in queues_by_issue[issue]:
            raise AnswerError(
                f"{label} fault '{fault}' is not in the queue for {issue}"
            )
        choice = validate_choice(label, entry)
        key_group = (issue, fault)
        allowed_panels = panels_by_scene[key_group]
        wanted = wanted_panels(
            label, entry, allowed_panels, f"{issue} {fault}"
        )
        for panel in wanted:
            key = (KIND_SCENE, issue, panel, fault)
            if key not in queued:
                raise AnswerError(
                    f"{label} panel '{panel}' is not in the queue for "
                    f"{issue} {fault}"
                )
            if key in covered:
                raise AnswerError(
                    f"{label} answers {issue} {panel} {fault} more than once"
                )
            covered[key] = choice
    return covered


def build_summary(rows, covered):
    answered = []
    open_rows = []
    for row in rows:
        key = row_key(row)
        if key in covered:
            answered.append({**row, "choice": covered[key]})
        else:
            open_rows.append(row)
    issues = sorted({row["issue"] for row in rows})
    work = {}
    for issue in issues:
        issue_rows = [row for row in rows if row["issue"] == issue]
        counts = {choice: 0 for choice in CHOICES}
        open_count = 0
        for row in issue_rows:
            choice = covered.get(row_key(row))
            if choice is None:
                open_count += 1
            else:
                counts[choice] += 1
        work[issue] = {
            "total": len(issue_rows),
            "correct_record": counts["correct_record"],
            "redraw": counts["redraw"],
            "open": open_count,
        }
    return answered, open_rows, work


def quote_value(value):
    return f'"{short(value, 120).replace(chr(34), chr(39))}"'


def open_row_line(row):
    if row["kind"] == KIND_SCENE:
        return (
            f"    {row['issue']} {row['panel']} {row['fault']} [scene]: "
            f"brief {quote_value(row['brief_value'])} | "
            f"panel {quote_value(row['panel_value'])} | {QUESTION}"
        )
    return (
        f"    {row['issue']} {row['panel']} {row['character']} "
        f"{row['field']} [character]: "
        f"sheet {quote_value(row['sheet_value'])} | "
        f"panel {quote_value(row['panel_value'])} | {QUESTION}"
    )


def render_report(rows, covered):
    answered, open_rows, work = build_summary(rows, covered)
    lines = [
        f"Art decisions: {len(rows)} rows, {len(answered)} answered, "
        f"{len(open_rows)} open",
        "",
        "Answered rows:",
    ]
    if answered:
        for row in answered:
            if row["kind"] == KIND_SCENE:
                lines.append(
                    f"  {row['issue']} {row['panel']} {row['fault']}: "
                    f"{row['choice']}"
                )
            else:
                lines.append(
                    f"  {row['issue']} {row['panel']} {row['character']} "
                    f"{row['field']}: {row['choice']}"
                )
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("Open rows:")
    if open_rows:
        current_issue = None
        for row in open_rows:
            if row["issue"] != current_issue:
                current_issue = row["issue"]
                lines.append(f"  {current_issue}:")
            lines.append(open_row_line(row))
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("Work per issue:")
    if work:
        for issue in sorted(work):
            counts = work[issue]
            lines.append(
                f"  {issue}: {counts['total']} rows, "
                f"{counts['correct_record']} correct_record, "
                f"{counts['redraw']} redraw, {counts['open']} open"
            )
    else:
        lines.append("  (none)")
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv in (["-h"], ["--help"]):
            print("Usage: python scripts/art_decisions_report.py")
            print("       python scripts/art_decisions_report.py --check")
            return 0
        if any(arg not in ("--check",) for arg in argv):
            bad = next(arg for arg in argv if arg != "--check")
            print(f"Error: unknown argument {bad!r}")
            return 1
        root = Path.cwd()
        rows = load_rows(root)
        answers = load_answers(root)
        covered = resolve_answers(rows, answers)
        if "--check" in argv:
            open_count = len(rows) - len(covered)
            print(
                "OK: art decisions answers are valid: "
                f"{len(covered)} answered, {open_count} open"
            )
            return 0
        print(render_report(rows, covered))
        return 0
    except AnswerError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
