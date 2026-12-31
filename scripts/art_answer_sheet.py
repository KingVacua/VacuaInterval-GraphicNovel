#!/usr/bin/env python3
"""Build the numbered art answer sheet and turn short answers into answers JSON.

Usage:
  python scripts/art_answer_sheet.py --write
  python scripts/art_answer_sheet.py --from-answers FILE [--replace]
  python scripts/art_answer_sheet.py --check
  python scripts/art_answer_sheet.py --help

--write builds docs/art-review/art-decisions-numbered.md from the current
decision rows in docs/art-review/art-repair-queue.json and
docs/art-review/art-character-check.json. Each numbered row stays attached to
its number through docs/art-review/art-decision-numbers.json. A row that
disappears retires its number, and that number is never used again.

--from-answers reads a plain text file with one answer per line, for example
"12 redraw", "13 correct_record" or "14 skip", and writes the answers in
docs/art-review/art-decisions-answers.json in the normal answer schema. It
refuses an unknown number, a retired number, a duplicate number and a choice
that is not correct_record, redraw or skip. A line for a row that already has
an answer is refused unless --replace is given. --replace rebuilds the whole
answers file from the text file.

--check fails when the numbered sheet is stale against the rows, when a live
row has no number, or when the answers file holds a number that is not live.
This tool never chooses an answer and never changes art, records or canon.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402
import safe_write  # noqa: E402
import art_decisions_report  # noqa: E402
import art_repair_queue  # noqa: E402

SHEET_REL = Path("docs/art-review/art-decisions-numbered.md")
NUMBERS_REL = Path("docs/art-review/art-decision-numbers.json")
ANSWERS_REL = art_decisions_report.ANSWERS_REL
CHOICES = ("correct_record", "redraw")
SKIP = "skip"
INPUT_CHOICES = CHOICES + (SKIP,)
GENERATED_BY = "scripts/art_answer_sheet.py"


class SheetError(Exception):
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


def md_cell(value):
    return clean(value).replace("|", "\\|")


def row_id(row):
    return "|".join(str(part) for part in art_decisions_report.row_key(row))


def row_label(row):
    if row["kind"] == art_decisions_report.KIND_SCENE:
        plain = art_repair_queue.FAULT_PLAIN.get(row["fault"], row["fault"])
        return f"Scene: {plain}"
    return f"Character: {row['character']} {row['field']}"


def default_numbers():
    return {
        "generated_by": GENERATED_BY,
        "next": 1,
        "rows": {},
        "retired": [],
    }


def read_json(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise SheetError(
            f"cannot read {shown}: path is a symlink; refusing to read "
            "outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise SheetError(f"cannot read {shown}: file is missing")
    if not path.is_file():
        raise SheetError(f"cannot read {shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise SheetError(f"cannot read {shown}: {error}")
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise SheetError(f"cannot read {shown}: invalid JSON: {exc}") from None


def read_repo_text(root, rel):
    if panel_spec.has_symlink_component(root, rel):
        raise SheetError(
            f"cannot read {rel.as_posix()}: path is a symlink; refusing to "
            "read outside the repo"
        )
    path = root / rel
    if not path.is_file():
        return None
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        return None
    return text


def load_numbers(root, required):
    path = root / NUMBERS_REL
    if panel_spec.has_symlink_component(root, NUMBERS_REL):
        raise SheetError(
            f"cannot read {NUMBERS_REL.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not path.exists():
        if required:
            raise SheetError(
                f"cannot read {NUMBERS_REL.as_posix()}: file is missing; "
                "run python scripts/art_answer_sheet.py --write"
            )
        return default_numbers()
    data = read_json(root, NUMBERS_REL)
    shown = NUMBERS_REL.as_posix()
    if not isinstance(data, dict):
        raise SheetError(f"cannot read {shown}: top level must be an object")
    rows = data.get("rows")
    if not isinstance(rows, dict):
        raise SheetError(f"cannot read {shown}: rows object is missing")
    retired = data.get("retired", [])
    if not isinstance(retired, list):
        raise SheetError(f"cannot read {shown}: retired must be a list")
    next_number = data.get("next")
    if (
        isinstance(next_number, bool)
        or not isinstance(next_number, int)
        or next_number < 1
    ):
        raise SheetError(
            f"cannot read {shown}: next must be a positive whole number"
        )
    seen_numbers = set()
    for key, value in rows.items():
        if not isinstance(key, str) or not key:
            raise SheetError(f"cannot read {shown}: row key must be text")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise SheetError(
                f"cannot read {shown}: row number for '{short(key, 80)}' "
                "must be a positive whole number"
            )
        if value in seen_numbers:
            raise SheetError(
                f"cannot read {shown}: number {value} is used more than once"
            )
        seen_numbers.add(value)
    retired_numbers = set()
    for value in retired:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise SheetError(
                f"cannot read {shown}: retired numbers must be positive whole "
                "numbers"
            )
        if value in retired_numbers:
            raise SheetError(
                f"cannot read {shown}: retired number {value} is listed more "
                "than once"
            )
        if value in seen_numbers:
            raise SheetError(
                f"cannot read {shown}: number {value} is both live and retired"
            )
        retired_numbers.add(value)
    highest = max(seen_numbers | retired_numbers, default=0)
    if next_number <= highest:
        raise SheetError(
            f"cannot read {shown}: next must be greater than every used "
            "number"
        )
    return {
        "generated_by": GENERATED_BY,
        "next": next_number,
        "rows": dict(rows),
        "retired": sorted(retired_numbers),
    }


def plan_numbers(rows, data, update):
    """Return numbers data for the rows; retire dead rows and assign new ones."""
    live_ids = [row_id(row) for row in rows]
    live_set = set(live_ids)
    existing_rows = dict(data["rows"])
    retired = set(data["retired"])
    next_number = data["next"]
    if update:
        for key in sorted(list(existing_rows)):
            if key not in live_set:
                retired.add(existing_rows.pop(key))
        for row in rows:
            key = row_id(row)
            if key not in existing_rows:
                existing_rows[key] = next_number
                next_number += 1
    else:
        missing = [row for row in rows if row_id(row) not in existing_rows]
        if missing:
            row = missing[0]
            raise SheetError(
                f"live row {art_decisions_report.row_label(row)} has no "
                "number; run python scripts/art_answer_sheet.py --write"
            )
        dead = sorted(
            key for key in existing_rows if key not in live_set
        )
        if dead:
            raise SheetError(
                f"numbers file holds a row that is not live: "
                f"'{plain_text(short(dead[0], 100))}'; run python "
                "scripts/art_answer_sheet.py --write"
            )
    ordered_rows = {
        key: existing_rows[key]
        for key in sorted(
            existing_rows, key=lambda key: (existing_rows[key], key)
        )
    }
    return {
        "generated_by": GENERATED_BY,
        "next": next_number,
        "rows": ordered_rows,
        "retired": sorted(retired),
    }


def render_numbers(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def render_sheet(rows, data):
    numbered = []
    for row in rows:
        number = data["rows"].get(row_id(row))
        if number is None:
            raise SheetError(
                f"live row {art_decisions_report.row_label(row)} has no number"
            )
        numbered.append((number, row))
    numbered.sort(key=lambda item: (item[0], row_id(item[1])))
    lines = [
        "# Numbered Art Decisions",
        "",
        "This file is generated by `python scripts/art_answer_sheet.py --write`",
        "from the decision rows in `docs/art-review/art-repair-queue.json` and",
        "`docs/art-review/art-character-check.json`. Do not edit it by hand.",
        "Each row keeps its number through",
        "`docs/art-review/art-decision-numbers.json`. A row that disappears",
        "retires its number, and a retired number is never used again.",
        "",
        "To answer, write one line per row in a plain text file, for example",
        "`12 redraw`, `13 correct_record` or `14 skip`, then run",
        "`python scripts/art_answer_sheet.py --from-answers FILE`. The choices",
        "are `correct_record` and `redraw`. `skip` leaves a row open. This tool",
        "never chooses an answer.",
        "",
        f"Totals: {len(rows)} numbered rows.",
        "",
        "| No | Issue | Panel | Row | Question | Brief or sheet value | "
        "Panel value | Choices |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    if not numbered:
        lines.append("| - | - | - | No rows. | - | - | - | - |")
    for number, row in numbered:
        if row["kind"] == art_decisions_report.KIND_SCENE:
            source = row["brief_value"]
        else:
            source = row["sheet_value"]
        cells = [
            str(number),
            row["issue"],
            row["panel"],
            row_label(row),
            art_decisions_report.QUESTION,
            short(source, 180),
            short(row["panel_value"], 180),
            "correct_record or redraw",
        ]
        lines.append("| " + " | ".join(md_cell(cell) for cell in cells) + " |")
    return "\n".join(lines).rstrip() + "\n"


def answer_entry(number, row, choice):
    if row["kind"] == art_decisions_report.KIND_SCENE:
        return {
            "number": number,
            "kind": art_decisions_report.KIND_SCENE,
            "issue": row["issue"],
            "fault": row["fault"],
            "panels": [row["panel"]],
            "choice": choice,
        }
    return {
        "number": number,
        "kind": art_decisions_report.KIND_CHARACTER,
        "character": row["character"],
        "field": row["field"],
        "panels": [row["panel"]],
        "choice": choice,
    }


def read_answers_text(root, raw):
    rel = Path(raw)
    if rel.is_absolute() or ".." in rel.parts:
        raise SheetError(
            "answer file must be a relative path inside the repo"
        )
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise SheetError(
            f"cannot read {shown}: path is a symlink; refusing to read "
            "outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise SheetError(f"cannot read {shown}: file is missing")
    if not path.is_file():
        raise SheetError(f"cannot read {shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise SheetError(f"cannot read {shown}: {error}")
    return text


def parse_answer_lines(text, rows, data):
    """Return [(number, choice, line_no)] after checking every line."""
    live_by_number = {}
    for row in rows:
        number = data["rows"].get(row_id(row))
        if number is None:
            raise SheetError(
                f"live row {art_decisions_report.row_label(row)} has no number"
            )
        live_by_number[number] = row
    retired = set(data["retired"])
    parsed = []
    seen = {}
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2:
            raise SheetError(
                f"line {line_no}: expected '<number> <choice>', got "
                f"'{plain_text(short(raw, 80))}'"
            )
        number_text, choice_text = parts
        if not number_text.isdigit() or int(number_text) < 1:
            raise SheetError(
                f"line {line_no}: '{plain_text(short(number_text, 40))}' is "
                "not a row number"
            )
        number = int(number_text)
        if number in retired:
            raise SheetError(
                f"line {line_no}: number {number} is retired and no longer "
                "exists"
            )
        if number not in live_by_number:
            raise SheetError(
                f"line {line_no}: number {number} is not on the numbered sheet"
            )
        if number in seen:
            raise SheetError(
                f"line {line_no}: number {number} is answered more than once "
                f"(first on line {seen[number]})"
            )
        seen[number] = line_no
        choice = choice_text.lower()
        if choice not in INPUT_CHOICES:
            raise SheetError(
                f"line {line_no}: choice must be correct_record, redraw or "
                f"skip, got '{plain_text(short(choice_text, 40))}'"
            )
        parsed.append((number, choice, line_no))
    return parsed


def write_files(root, outputs):
    for rel, _ in outputs:
        if panel_spec.has_symlink_component(root, rel):
            raise SheetError(
                f"cannot write {rel.as_posix()}: path is a symlink; refusing "
                "to write through it"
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
        shown = getattr(exc, "shown", None) or outputs[0][0].as_posix()
        raise SheetError(
            f"cannot write {shown}: {safe_write.reason_of(exc)}"
        ) from None


def run_write(root):
    rows = art_decisions_report.load_rows(root)
    data = load_numbers(root, required=False)
    data = plan_numbers(rows, data, update=True)
    sheet_text = render_sheet(rows, data)
    write_files(
        root,
        [
            (NUMBERS_REL, render_numbers(data)),
            (SHEET_REL, sheet_text),
        ],
    )
    retired_count = len(data["retired"])
    print(
        f"Wrote {SHEET_REL.as_posix()}: {len(rows)} numbered rows, "
        f"{retired_count} retired numbers"
    )
    return 0


def run_from_answers(root, answer_file, replace):
    rows = art_decisions_report.load_rows(root)
    data = load_numbers(root, required=True)
    data = plan_numbers(rows, data, update=False)
    text = read_answers_text(root, answer_file)
    parsed = parse_answer_lines(text, rows, data)
    existing = art_decisions_report.load_answers(root)
    covered = art_decisions_report.resolve_answers(rows, existing)
    entries = [] if replace else list(existing)
    seen_covered = set() if replace else set(covered)
    live_by_number = {
        data["rows"][row_id(row)]: row for row in rows
    }
    for number, choice, line_no in parsed:
        if choice == SKIP:
            continue
        row = live_by_number[number]
        key = art_decisions_report.row_key(row)
        if key in seen_covered:
            raise SheetError(
                f"line {line_no}: {art_decisions_report.row_label(row)} "
                "already has an answer; use --replace to change it"
            )
        entries.append(answer_entry(number, row, choice))
        seen_covered.add(key)
    final_covered = art_decisions_report.resolve_answers(rows, entries)
    text_out = json.dumps(
        {"answers": entries}, indent=2, ensure_ascii=False
    ) + "\n"
    write_files(root, [(ANSWERS_REL, text_out)])
    print(
        f"Wrote {ANSWERS_REL.as_posix()}: {len(final_covered)} answered, "
        f"{len(rows) - len(final_covered)} open"
    )
    return 0


def run_check(root):
    rows = art_decisions_report.load_rows(root)
    data = load_numbers(root, required=True)
    data = plan_numbers(rows, data, update=False)
    expected = render_sheet(rows, data)
    if read_repo_text(root, SHEET_REL) != expected:
        raise SheetError(
            "numbered answer sheet is stale against the rows; run python "
            "scripts/art_answer_sheet.py --write"
        )
    answers = art_decisions_report.load_answers(root)
    live_numbers = set(data["rows"].values())
    retired = set(data["retired"])
    for index, entry in enumerate(answers):
        if not isinstance(entry, dict):
            continue
        if "number" not in entry:
            continue
        value = entry.get("number")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise SheetError(
                f"answers[{index}] number must be a positive whole number, "
                f"got '{plain_text(short(value, 40))}'"
            )
        if value in live_numbers:
            continue
        if value in retired:
            raise SheetError(
                f"answers[{index}] number {value} is retired and not live"
            )
        raise SheetError(
            f"answers[{index}] number {value} is not a live row number"
        )
    covered = art_decisions_report.resolve_answers(rows, answers)
    print(
        "OK: numbered answer sheet is current: "
        f"{len(rows)} rows numbered, {len(covered)} answered, "
        f"{len(rows) - len(covered)} open"
    )
    return 0


def usage():
    print("Usage: python scripts/art_answer_sheet.py --write")
    print(
        "       python scripts/art_answer_sheet.py --from-answers FILE "
        "[--replace]"
    )
    print("       python scripts/art_answer_sheet.py --check")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if "-h" in argv or "--help" in argv:
            usage()
            return 0
        write = False
        check = False
        replace = False
        answer_file = None
        index = 0
        while index < len(argv):
            arg = argv[index]
            if arg == "--write":
                write = True
                index += 1
            elif arg == "--check":
                check = True
                index += 1
            elif arg == "--replace":
                replace = True
                index += 1
            elif arg == "--from-answers":
                if answer_file is not None:
                    print("Error: --from-answers given more than once")
                    return 1
                if index + 1 >= len(argv):
                    print("Error: --from-answers needs a file path")
                    return 1
                answer_file = argv[index + 1]
                index += 2
            elif arg.startswith("--from-answers="):
                if answer_file is not None:
                    print("Error: --from-answers given more than once")
                    return 1
                answer_file = arg.split("=", 1)[1]
                if not answer_file:
                    print("Error: --from-answers needs a file path")
                    return 1
                index += 1
            else:
                print(f"Error: unknown argument {arg!r}")
                return 1
        modes = sum(bool(item) for item in (write, check, answer_file))
        if modes == 0:
            print(
                "Error: choose --write, --from-answers FILE or --check"
            )
            return 1
        if modes > 1:
            print(
                "Error: choose one of --write, --from-answers FILE or --check"
            )
            return 1
        if replace and answer_file is None:
            print("Error: --replace needs --from-answers")
            return 1
        root = Path.cwd()
        if write:
            return run_write(root)
        if check:
            return run_check(root)
        return run_from_answers(root, answer_file, replace)
    except SheetError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except art_decisions_report.AnswerError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
