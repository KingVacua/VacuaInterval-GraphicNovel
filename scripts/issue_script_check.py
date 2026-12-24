#!/usr/bin/env python3
"""Check issue script folders under script/. Exit 1 on failure."""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from panel_spec import (  # noqa: E402
    has_symlink_component,
    is_new_issue_blank,
    is_unreadable_dir,
    is_within,
    safe_read_text,
)

MAX_NUMBER_DIGITS = 6
REQUIRED_SECTIONS = (
    ("# Issue heading", re.compile(r"^#\s+Issue\b", re.M)),
    ("Status:", re.compile(r"^Status:", re.M)),
    ("Page count:", re.compile(r"^Page count:", re.M)),
    ("Canon references", re.compile(r"^Canon references", re.M)),
    ("## Summary", re.compile(r"^##\s+Summary\s*$", re.M)),
    ("## Continuity checks", re.compile(r"^##\s+Continuity checks\s*$", re.M)),
)
PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
HEADING_RE = re.compile(r"^#{1,6}\s")
FIELD_RE = re.compile(r"^-\s*[^:]+:\s*(.*)$")


def read_script(path):
    root = Path.cwd()
    rel = Path(path)
    if rel.is_absolute():
        try:
            rel = rel.relative_to(root)
        except ValueError:
            return None, f"{rel.as_posix()}: path is outside the repository"
    text, error = safe_read_text(root, rel)
    if error:
        return None, error
    return text, None


def check_script(issue, path):
    """Return a list of error lines for one issue script.md."""
    errors = []
    text, error = read_script(path)
    if error:
        return [error]
    if is_new_issue_blank(text):
        return []
    shown = Path(path).as_posix()
    for label, pattern in REQUIRED_SECTIONS:
        if not pattern.search(text):
            errors.append(f"{shown}: missing required section '{label}'")

    lines = text.splitlines()
    page_num = None
    panel_num = None
    panel_filled = False
    seen_pages = set()
    expected_page = 1
    seen_panels = set()
    expected_panel = 1

    def finish_panel():
        nonlocal panel_num, panel_filled
        if panel_num is not None and not panel_filled:
            errors.append(
                f"{shown}: {issue} page {page_num} panel {panel_num}: panel is empty"
            )
        panel_num = None
        panel_filled = False

    for line in lines:
        page_match = PAGE_RE.match(line)
        if page_match:
            finish_panel()
            digits = page_match.group(1)
            if len(digits) > MAX_NUMBER_DIGITS:
                errors.append(
                    f"{shown}: {issue} page number is too long "
                    f"(max {MAX_NUMBER_DIGITS} digits)"
                )
                page_num = None
                seen_panels = set()
                expected_panel = 1
                continue
            number = int(digits)
            if number in seen_pages:
                errors.append(
                    f"{shown}: {issue} page {number}: repeated page number {number}"
                )
            elif number != expected_page:
                kind = "gap" if number > expected_page else "out of order"
                errors.append(
                    f"{shown}: {issue} page {number}: page number {kind}: "
                    f"expected page {expected_page}, found page {number}"
                )
            seen_pages.add(number)
            expected_page = number + 1
            page_num = number
            seen_panels = set()
            expected_panel = 1
            continue

        panel_match = PANEL_RE.match(line)
        if panel_match:
            if page_num is None:
                errors.append(
                    f"{shown}: {issue} panel {panel_match.group(1)}: "
                    "panel appears before any page heading"
                )
                continue
            finish_panel()
            digits = panel_match.group(1)
            if len(digits) > MAX_NUMBER_DIGITS:
                errors.append(
                    f"{shown}: {issue} page {page_num}: panel number is too long "
                    f"(max {MAX_NUMBER_DIGITS} digits)"
                )
                continue
            number = int(digits)
            if number in seen_panels:
                errors.append(
                    f"{shown}: {issue} page {page_num}: "
                    f"repeated panel number {number}"
                )
            elif number != expected_panel:
                kind = "gap" if number > expected_panel else "out of order"
                errors.append(
                    f"{shown}: {issue} page {page_num}: panel number {kind}: "
                    f"expected panel {expected_panel}, found panel {number}"
                )
            seen_panels.add(number)
            expected_panel = number + 1
            panel_num = number
            panel_filled = False
            continue

        if HEADING_RE.match(line):
            finish_panel()
            continue

        if panel_num is not None and line.strip():
            field_match = FIELD_RE.match(line)
            if field_match is None or field_match.group(1).strip():
                panel_filled = True

    finish_panel()
    return errors


def parse_argv(argv):
    if not argv:
        return Path("."), True
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/issue_script_check.py [folder]")
        return None, False
    if len(argv) > 1:
        print("Error: expected at most one folder name")
        return None, None
    raw = argv[0]
    if raw.startswith("-") or "/" in raw or "\\" in raw or ".." in raw:
        print(
            f"Error: invalid path '{raw}': must be a single folder name "
            "inside the repository"
        )
        return None, None
    cwd = Path.cwd().resolve()
    candidate = cwd / raw
    if has_symlink_component(cwd, Path(raw)):
        print(
            f"Error: invalid path '{raw}': path is a symlink; "
            "refusing to read outside the repository"
        )
        return None, None
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError):
        print(f"Error: invalid path '{raw}': cannot resolve path")
        return None, None
    if resolved != cwd and cwd not in resolved.parents:
        print(f"Error: invalid path '{raw}': must stay inside the repository")
        return None, None
    if raw != "." and is_unreadable_dir(candidate):
        print(f"Error: {raw}: cannot read folder: permission denied")
        return None, None
    return Path(raw), True


def main():
    root, ok = parse_argv(sys.argv[1:])
    if ok is False:
        return 0
    if ok is None:
        return 1
    cwd = Path.cwd()
    script_dir = root / "script"
    folder = script_dir.as_posix().rstrip("/") + "/"
    input_errors = []
    errors = []
    if has_symlink_component(cwd, script_dir):
        print(
            f"Error: {folder}: path is a symlink; "
            "refusing to read outside the repository"
        )
        return 1
    if not script_dir.exists():
        print(f"Error: {folder}: folder is missing")
        return 1
    if not script_dir.is_dir():
        print(f"Error: {folder}: not a folder")
        return 1
    if is_unreadable_dir(script_dir):
        print(f"Error: {folder}: cannot read folder: permission denied")
        return 1
    try:
        entries = sorted(script_dir.iterdir(), key=lambda p: p.name)
    except OSError as exc:
        print(
            f"Error: {folder}: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        )
        return 1
    for entry in entries:
        if entry.is_symlink():
            input_errors.append(
                f"{entry.as_posix()}: path is a symlink; "
                "refusing to read outside the repository"
            )
            continue
        if not entry.is_dir():
            continue
        if is_unreadable_dir(entry):
            input_errors.append(
                f"{entry.as_posix()}: cannot read folder: permission denied"
            )
            continue
        try:
            issue_entries = [
                p for p in entry.iterdir() if p.name != ".gitkeep"
            ]
        except OSError as exc:
            input_errors.append(
                f"{entry.as_posix()}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            )
            continue
        if not issue_entries:
            continue
        script_file = entry / "script.md"
        if has_symlink_component(cwd, script_file):
            input_errors.append(
                f"{script_file.as_posix()}: path is a symlink; "
                "refusing to read outside the repository"
            )
            continue
        if not script_file.exists():
            input_errors.append(
                f"{entry.as_posix()}: missing required file 'script.md'"
            )
            continue
        if not script_file.is_file():
            input_errors.append(f"{script_file.as_posix()}: not a regular file")
            continue
        text, error = read_script(script_file)
        if error:
            input_errors.append(error)
            continue
        errors.extend(check_script(entry.name, script_file))

    for message in sorted(set(input_errors)):
        print(f"Error: {message}")
    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
    if input_errors or errors:
        return 1
    print("OK: issue scripts passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
