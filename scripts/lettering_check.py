#!/usr/bin/env python3
"""Check that lettering matches the panels the issue script asks to letter.

File shape: one file per issue, lettering/issue-NN.md, with one entry per panel:

# Lettering: issue-01

## Page 1
### Panel 2
- Balloons:
- Captions:
- SFX:

An entry is a "### Panel N" heading under a "## Page N" heading. The checker
checks presence only; it does not read or judge lettering text.
"""
import re
import sys
from pathlib import Path

PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
HEADING_RE = re.compile(r"^#{1,6}\s")
FIELD_RE = re.compile(r"^-\s*([^:]+):\s*(.*)$")


def script_requirements(path):
    """Return (panels, needs): panels by page, and lettering fields per panel."""
    panels = {}
    needs = {}
    page = None
    panel = None
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            panel = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            panel = int(panel_match.group(1))
            panels.setdefault(page, set()).add(panel)
            needs[(page, panel)] = set()
            continue
        if HEADING_RE.match(line):
            panel = None
            continue
        if panel is not None:
            field_match = FIELD_RE.match(line)
            if not field_match:
                continue
            label = field_match.group(1).strip().lower()
            value = field_match.group(2).strip()
            if not value:
                continue
            if label.startswith("dialogue"):
                needs[(page, panel)].add("dialogue")
            elif label == "caption":
                needs[(page, panel)].add("caption")
            elif label == "sfx":
                needs[(page, panel)].add("sfx")
    return panels, needs


def lettering_entries(path):
    """Return the (page, panel) entries in one lettering file."""
    entries = []
    page = None
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            entries.append((page, int(panel_match.group(1))))
    return entries


def page_text(page):
    return "unknown" if page is None else str(page)


def main():
    root = Path(".")
    script_dir = root / "script"
    lettering_dir = root / "lettering"
    errors = []

    issues = {}
    if script_dir.is_dir():
        for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
            entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
            if not entries:
                continue
            script_file = issue_dir / "script.md"
            if not script_file.is_file():
                continue
            issues[issue_dir.name] = script_file

    lettering_files = {}
    if lettering_dir.is_dir():
        for path in sorted(lettering_dir.iterdir()):
            if (
                path.is_file()
                and path.suffix.lower() == ".md"
                and path.name.lower() != "readme.md"
            ):
                lettering_files[path.stem] = path

    for issue in sorted(set(issues) | set(lettering_files)):
        lettering_file = lettering_files.get(issue, lettering_dir / f"{issue}.md")
        script_file = issues.get(issue)
        if script_file is None:
            for page, panel in lettering_entries(lettering_file):
                errors.append(
                    f"{lettering_file}: {issue} page {page_text(page)} panel {panel}: "
                    "extra lettering entry; panel does not exist in script"
                )
            continue

        panels, needs = script_requirements(script_file)
        entries = lettering_entries(lettering_file) if lettering_file.is_file() else []
        entry_keys = set(entries)
        required = {key for key, labels in needs.items() if labels}

        for page, panel in sorted(required):
            if (page, panel) not in entry_keys:
                labels = ", ".join(sorted(needs[(page, panel)]))
                errors.append(
                    f"{lettering_file}: {issue} page {page} panel {panel}: "
                    f"missing lettering entry (script has {labels})"
                )

        ordered = sorted(
            entry_keys,
            key=lambda key: (-1 if key[0] is None else key[0], key[1]),
        )
        for page, panel in ordered:
            if page is None or panel not in panels.get(page, set()):
                errors.append(
                    f"{lettering_file}: {issue} page {page_text(page)} panel {panel}: "
                    "extra lettering entry; panel does not exist in script"
                )
            elif (page, panel) not in required:
                errors.append(
                    f"{lettering_file}: {issue} page {page} panel {panel}: "
                    "extra lettering entry; script has no speech, caption or SFX "
                    "for this panel"
                )

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        sys.exit(1)
    print("OK: lettering passed all checks")


if __name__ == "__main__":
    main()
