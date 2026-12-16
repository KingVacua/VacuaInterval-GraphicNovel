#!/usr/bin/env python3
"""Check issue script folders under script/. Exit 1 on failure."""
import re
import sys
from pathlib import Path

REQUIRED_SECTIONS = (
    ("# Issue heading", re.compile(r"^#\s+Issue\b", re.M)),
    ("Status:", re.compile(r"^Status:", re.M)),
    ("Page count:", re.compile(r"^Page count:", re.M)),
    ("Canon references", re.compile(r"^Canon references", re.M)),
    ("## Summary", re.compile(r"^##\s+Summary\s*$", re.M)),
    ("## Continuity checks", re.compile(r"^##\s+Continuity checks\s*$", re.M)),
)
PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
HEADING_RE = re.compile(r"^#{1,6}\s")
FIELD_RE = re.compile(r"^-\s*[^:]+:\s*(.*)$")


def check_script(issue, path):
    """Return a list of error lines for one issue script.md."""
    errors = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for label, pattern in REQUIRED_SECTIONS:
        if not pattern.search(text):
            errors.append(f"{path}: missing required section '{label}'")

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
                f"{path}: {issue} page {page_num} panel {panel_num}: panel is empty"
            )
        panel_num = None
        panel_filled = False

    for line in lines:
        page_match = PAGE_RE.match(line)
        if page_match:
            finish_panel()
            number = int(page_match.group(1))
            if number in seen_pages:
                errors.append(
                    f"{path}: {issue} page {number}: repeated page number {number}"
                )
            elif number != expected_page:
                kind = "gap" if number > expected_page else "out of order"
                errors.append(
                    f"{path}: {issue} page {number}: page number {kind}: "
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
                    f"{path}: {issue} panel {panel_match.group(1)}: "
                    "panel appears before any page heading"
                )
                continue
            finish_panel()
            number = int(panel_match.group(1))
            if number in seen_panels:
                errors.append(
                    f"{path}: {issue} page {page_num}: "
                    f"repeated panel number {number}"
                )
            elif number != expected_panel:
                kind = "gap" if number > expected_panel else "out of order"
                errors.append(
                    f"{path}: {issue} page {page_num}: panel number {kind}: "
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


def parse_root(argv):
    if len(argv) <= 1:
        return Path(".")
    if len(argv) > 2:
        print("Error: expected at most one folder name")
        sys.exit(1)
    raw = argv[1]
    if raw.startswith("-") or "/" in raw or "\\" in raw or ".." in raw:
        print(
            f"Error: invalid path '{raw}': must be a single folder name "
            "inside the repository"
        )
        sys.exit(1)
    cwd = Path.cwd().resolve()
    root = (cwd / raw).resolve()
    if root != cwd and cwd not in root.parents:
        print(f"Error: invalid path '{raw}': must stay inside the repository")
        sys.exit(1)
    return Path(raw)


def main():
    root = parse_root(sys.argv)
    script_dir = root / "script"
    errors = []
    if not script_dir.is_dir():
        errors.append("script/: folder is missing")
    else:
        for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
            entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
            if not entries:
                continue
            script_file = issue_dir / "script.md"
            if not script_file.is_file():
                errors.append(
                    f"script/{issue_dir.name}: missing required file 'script.md'"
                )
                continue
            errors.extend(check_script(issue_dir.name, script_file))

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        sys.exit(1)
    print("OK: issue scripts passed all checks")


if __name__ == "__main__":
    main()
