#!/usr/bin/env python3
"""Read handoff folders back and prove every note line, file and size.

Usage:
  python scripts/handoff_check.py
  python scripts/handoff_check.py --issue issue-01
  python scripts/handoff_check.py --help

With no arguments the check reads every folder under build/handoff/. A clean
run prints `ok (N files, N note lines, 0 problems)`. With no folders it prints
`ok (0 files, 0 note lines, 0 problems)`. A missing or wrong note line, a named
file that is absent, an unnamed file in the folder, a symlink or an oversized
folder prints one plain Error line naming the file or value.
"""
import datetime
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_pdf  # noqa: E402
import panel_spec  # noqa: E402
import pdf_check  # noqa: E402
import print_check  # noqa: E402
import print_handoff  # noqa: E402

HANDOFF_DIR = print_handoff.HANDOFF_DIR
NOTE_NAME = print_handoff.NOTE_NAME
CHECKLIST_NAME = print_handoff.CHECKLIST_NAME
MAX_HANDOFF_BYTES = print_handoff.MAX_HANDOFF_BYTES
MAX_ARG_CHARS = 4096
HEADER_KEYS = (
    "Issue",
    "Page count",
    "Trim size",
    "Bleed",
    "Pixels per inch",
    "Paper side",
    "Spread rule",
    "Date",
)
FILE_LINE_RE = re.compile(r"^File: (.+) size: ([0-9]+) bytes$")


class HandoffCheckError(Exception):
    """One plain refusal line that names the problem."""


def clean_text(value):
    return print_check.clean_text(value)


def short_arg(raw, limit=80):
    return print_check.short_arg(raw, limit)


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True, "issue": None}
    issue = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise HandoffCheckError("--issue needs an issue name")
            index += 1
            value = argv[index]
        elif arg.startswith("--issue="):
            value = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            raise HandoffCheckError(
                f"unknown option '{short_arg(arg)}'"
            )
        else:
            raise HandoffCheckError(
                f"unexpected argument '{short_arg(arg)}'"
            )
        if issue is not None:
            raise HandoffCheckError("give --issue only once")
        try:
            issue = build_pdf.normalize_issue(value)
        except build_pdf.PdfBuildError as exc:
            raise HandoffCheckError(str(exc)) from None
        index += 1
    return {"help": False, "issue": issue}


def print_usage():
    print(
        "Usage: python scripts/handoff_check.py [--issue <name>]\n"
        "\n"
        "Read build/handoff/<issue>/ back and prove the delivery note,\n"
        "checklist, PDF, file names and file sizes against the PDF and\n"
        "spec/print_rules.json. Prints one line:\n"
        "ok (N files, N note lines, 0 problems).\n"
        "  --issue <name>  check only build/handoff/<name>/\n"
    )


def check_handoff_paths(root):
    if panel_spec.has_symlink_component(root, HANDOFF_DIR):
        raise HandoffCheckError(
            f"{HANDOFF_DIR.as_posix()}: path is a symlink; refusing to read "
            "outside the repo"
        )
    path = root / HANDOFF_DIR
    if path.exists() and not path.is_dir():
        raise HandoffCheckError(f"{HANDOFF_DIR.as_posix()}: not a folder")
    if path.exists() and panel_spec.is_unreadable_dir(path):
        raise HandoffCheckError(
            f"{HANDOFF_DIR.as_posix()}/: cannot read folder: permission denied"
        )
    return path


def handoff_folders(root):
    path = check_handoff_paths(root)
    if not path.exists():
        return []
    try:
        entries = sorted(path.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise HandoffCheckError(
            f"{HANDOFF_DIR.as_posix()}/: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    issues = []
    for entry in entries:
        rel = HANDOFF_DIR / entry.name
        if entry.is_symlink() or panel_spec.has_symlink_component(root, rel):
            raise HandoffCheckError(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if entry.name.startswith(".") and (
            entry.name.endswith(".tmp")
            or entry.name.endswith(".tmp.old")
            or entry.name.endswith(".tmp.discard")
        ):
            raise HandoffCheckError(
                f"{rel.as_posix()}: stale temporary entry is present"
            )
        if not entry.is_dir():
            raise HandoffCheckError(
                f"{rel.as_posix()}: not an issue folder"
            )
        if panel_spec.is_unreadable_dir(entry):
            raise HandoffCheckError(
                f"{rel.as_posix()}/: cannot read folder: permission denied"
            )
        issues.append(entry.name)
    return issues


def expected_header_values(issue, print_rules):
    trim = print_rules["trim"]
    bleed = print_rules["bleed"]
    ppi = print_rules["required_ppi"]
    trim_in = (
        f"{print_handoff.number_text(trim['width']['in'])} x "
        f"{print_handoff.number_text(trim['height']['in'])} in"
    )
    trim_mm = (
        f"{print_handoff.number_text(trim['width']['mm'])} x "
        f"{print_handoff.number_text(trim['height']['mm'])} mm"
    )
    return {
        "Issue": issue,
        "Trim size": f"{trim_in} ({trim_mm})",
        "Bleed": (
            f"{print_handoff.number_text(bleed['in'])} in "
            f"({print_handoff.number_text(bleed['mm'])} mm)"
        ),
        "Pixels per inch": print_handoff.number_text(ppi),
        "Paper side": print_handoff.PAPER_SIDE,
        "Spread rule": print_handoff.SPREAD_RULE,
    }


def plain_file_name(name):
    if not name or name in (".", ".."):
        return False
    if "/" in name or "\\" in name or Path(name).is_absolute():
        return False
    return not any(ord(char) < 32 or ord(char) == 127 for char in name)


def read_note(note_rel, note_bytes):
    try:
        note_text = note_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise HandoffCheckError(
            f"{note_rel.as_posix()}: not valid UTF-8"
        ) from None
    if not note_text.strip():
        raise HandoffCheckError(f"{note_rel.as_posix()}: file is empty")
    lines = note_text.splitlines()
    values = {}
    file_entries = {}
    for index, line in enumerate(lines, start=1):
        if not line.strip():
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: line {index} is empty"
            )
        if line.startswith("File:"):
            match = FILE_LINE_RE.fullmatch(line)
            if not match:
                raise HandoffCheckError(
                    f"{note_rel.as_posix()}: line {index} is not a valid "
                    "file line"
                )
            name, size_text = match.groups()
            if not plain_file_name(name):
                raise HandoffCheckError(
                    f"{note_rel.as_posix()}: file name "
                    f"'{short_arg(name)}' is outside the folder"
                )
            if name in file_entries:
                raise HandoffCheckError(
                    f"{note_rel.as_posix()}: file line is repeated: {name}"
                )
            if len(size_text) > 20:
                raise HandoffCheckError(
                    f"{note_rel.as_posix()}: line {index} has a file size "
                    "that is too long"
                )
            file_entries[name] = int(size_text)
            continue
        if ":" not in line:
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: line {index} is not a plain "
                "'name: value' line"
            )
        key, value = line.split(":", 1)
        value = value.strip()
        if key not in HEADER_KEYS:
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: line {index} has unknown note "
                f"line: {short_arg(key)}"
            )
        if key in values:
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: note line is repeated: {key}"
            )
        if not value:
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: note line is empty: {key}"
            )
        values[key] = value
    for key in HEADER_KEYS:
        if key not in values:
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: note line is missing: {key}"
            )
    return lines, values, file_entries


def read_checklist(check_rel, checklist_bytes, issue):
    try:
        checklist_text = checklist_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise HandoffCheckError(
            f"{check_rel.as_posix()}: not valid UTF-8"
        ) from None
    if not checklist_text.strip():
        raise HandoffCheckError(f"{check_rel.as_posix()}: file is empty")
    lines = checklist_text.splitlines()
    expected = print_handoff.build_checklist(issue).decode("utf-8").splitlines()
    for index, wanted in enumerate(expected, start=1):
        if index > len(lines):
            raise HandoffCheckError(
                f"{check_rel.as_posix()}: checklist line is missing: "
                f"{short_arg(wanted)}"
            )
        if lines[index - 1] != wanted:
            raise HandoffCheckError(
                f"{check_rel.as_posix()}: line {index} is "
                f"'{short_arg(lines[index - 1])}'; expected "
                f"'{short_arg(wanted)}'"
            )
    if len(lines) > len(expected):
        extra = len(expected) + 1
        raise HandoffCheckError(
            f"{check_rel.as_posix()}: line {extra} is unexpected: "
            f"'{short_arg(lines[len(expected)])}'"
        )


def check_handoff_folder(root, issue, print_rules):
    rel = HANDOFF_DIR / issue
    if panel_spec.has_symlink_component(root, rel):
        raise HandoffCheckError(
            f"{rel.as_posix()}: path is a symlink; refusing to read outside "
            "the repo"
        )
    folder = root / rel
    if not folder.exists():
        raise HandoffCheckError(f"{rel.as_posix()} is not found")
    if not folder.is_dir():
        raise HandoffCheckError(f"{rel.as_posix()}: not a folder")
    if panel_spec.is_unreadable_dir(folder):
        raise HandoffCheckError(
            f"{rel.as_posix()}/: cannot read folder: permission denied"
        )
    try:
        entries = sorted(folder.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise HandoffCheckError(
            f"{rel.as_posix()}/: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    files = {}
    total = 0
    for entry in entries:
        child = rel / entry.name
        if entry.is_symlink() or panel_spec.has_symlink_component(root, child):
            raise HandoffCheckError(
                f"{child.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not entry.is_file():
            raise HandoffCheckError(
                f"{child.as_posix()}: not a regular file"
            )
        try:
            info = entry.stat()
        except OSError as exc:
            raise HandoffCheckError(
                f"{child.as_posix()}: cannot read: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        if (info.st_mode & 0o444) == 0:
            raise HandoffCheckError(
                f"{child.as_posix()}: cannot read: permission denied"
            )
        files[entry.name] = info.st_size
        total += info.st_size
    if total > MAX_HANDOFF_BYTES:
        raise HandoffCheckError(
            f"{rel.as_posix()}: folder is too large: {total} bytes; cap is "
            f"{print_handoff.format_byte_cap(MAX_HANDOFF_BYTES)}"
        )

    if NOTE_NAME not in files:
        raise HandoffCheckError(
            f"{rel.as_posix()}: required file is missing: {NOTE_NAME}"
        )
    note_rel = rel / NOTE_NAME
    try:
        note_bytes = (root / note_rel).read_bytes()
    except OSError as exc:
        raise HandoffCheckError(
            f"{note_rel.as_posix()}: cannot read: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    lines, values, file_entries = read_note(note_rel, note_bytes)

    expected = expected_header_values(issue, print_rules)
    for key in HEADER_KEYS:
        if key in ("Page count", "Date"):
            continue
        wanted = expected[key]
        if values[key] != wanted:
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: '{key}' is "
                f"'{short_arg(values[key])}'; expected '{short_arg(wanted)}'"
            )

    date_text = values["Date"]
    try:
        parsed_date = datetime.date.fromisoformat(date_text)
    except ValueError:
        parsed_date = None
    if (
        parsed_date is None
        or parsed_date.isoformat() != date_text
    ):
        raise HandoffCheckError(
            f"{note_rel.as_posix()}: 'Date' is "
            f"'{short_arg(date_text)}'; expected YYYY-MM-DD"
        )

    for name in file_entries:
        if name not in files:
            raise HandoffCheckError(
                f"{rel.as_posix()}: note names missing file: {name}"
            )
    for required in (
        print_handoff.pdf_name(issue),
        NOTE_NAME,
        CHECKLIST_NAME,
    ):
        if required not in files:
            raise HandoffCheckError(
                f"{rel.as_posix()}: required file is missing: {required}"
            )
    for name in sorted(files):
        if name not in file_entries:
            raise HandoffCheckError(
                f"{rel.as_posix()}: file is not named in "
                f"{NOTE_NAME}: {name}"
            )
    for name, claimed in file_entries.items():
        actual = files[name]
        if claimed != actual:
            raise HandoffCheckError(
                f"{note_rel.as_posix()}: file '{name}' size is {claimed} "
                f"bytes; actual size is {actual} bytes"
            )

    checklist_rel = rel / CHECKLIST_NAME
    try:
        checklist_bytes = (root / checklist_rel).read_bytes()
    except OSError as exc:
        raise HandoffCheckError(
            f"{checklist_rel.as_posix()}: cannot read: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    read_checklist(checklist_rel, checklist_bytes, issue)

    pdf_rel = rel / print_handoff.pdf_name(issue)
    try:
        pdf_bytes = (root / pdf_rel).read_bytes()
    except OSError as exc:
        raise HandoffCheckError(
            f"{pdf_rel.as_posix()}: cannot read: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    try:
        objects = pdf_check.parse_pdf(pdf_bytes)
        page_ids = pdf_check.page_ids_from_objects(objects)
    except pdf_check.PdfCheckError as exc:
        raise HandoffCheckError(f"{pdf_rel.as_posix()}: {exc}") from None
    except (ValueError, IndexError, re.error):
        raise HandoffCheckError(
            f"{pdf_rel.as_posix()}: not a valid PDF: cannot read structure"
        ) from None
    page_count = len(page_ids)
    if values["Page count"] != str(page_count):
        raise HandoffCheckError(
            f"{note_rel.as_posix()}: 'Page count' is "
            f"'{short_arg(values['Page count'])}'; expected '{page_count}'"
        )
    return len(files), len(lines)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args["help"]:
            print_usage()
            return 0
        root = Path(".")
        try:
            print_rules = print_check.load_print_rules(root)
        except print_check.PrintError as exc:
            raise HandoffCheckError(str(exc)) from None
        check_handoff_paths(root)
        if args["issue"] is not None:
            targets = [args["issue"]]
        else:
            targets = handoff_folders(root)
        if not targets:
            print("ok (0 files, 0 note lines, 0 problems)")
            return 0
        total_files = 0
        total_lines = 0
        for issue in targets:
            file_count, line_count = check_handoff_folder(
                root, issue, print_rules
            )
            total_files += file_count
            total_lines += line_count
        print(
            f"ok ({total_files} files, {total_lines} note lines, "
            "0 problems)"
        )
        return 0
    except HandoffCheckError as exc:
        text = str(exc)
        for line in text.splitlines() or [""]:
            print(f"Error: {clean_text(line)}")
        return 1
    except (OSError, ValueError) as exc:
        print(
            "Error: "
            + clean_text(
                getattr(exc, "strerror", None)
                or str(exc)
                or "handoff check failed"
            )
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
