#!/usr/bin/env python3
"""Print a plain summary of how much of the book exists.

This reports and never fails on an empty repo. A green result does not mean
the book is done. It exits 1 with a plain error when the script/ folder is
missing, when an issue folder has files but no script.md, or when a Page count
line disagrees with the scripted pages.
"""
import re
import sys
from pathlib import Path

PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
PAGE_COUNT_RE = re.compile(r"^Page\s+count:\s*(.*?)\s*$")
IMAGE_RE = re.compile(
    r"^issue-\d{2}_p(\d{2,3})_(pencils|inks|colors|flats)\.[a-z]+$"
)


def count_issue(script_file, panels_dir, lettering_file):
    pages = 0
    panels = []
    page = None
    page_count_line = None
    text = script_file.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            pages += 1
            page = int(page_match.group(1))
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            panels.append((page, int(panel_match.group(1))))
            continue
        page_count_match = PAGE_COUNT_RE.match(line)
        if page_count_match and page_count_line is None:
            page_count_line = page_count_match.group(1).strip()

    if page_count_line:
        try:
            stated_pages = int(page_count_line)
        except ValueError:
            raise OSError(
                f"{script_file}: Page count line '{page_count_line}' "
                "is not a whole number"
            )
        if stated_pages != pages:
            raise OSError(
                f"{script_file}: Page count line says {stated_pages} "
                f"page(s), but the script has {pages} page(s)"
            )

    art_indices = set()
    if panels_dir.is_dir():
        for path in panels_dir.rglob("*"):
            if not path.is_file():
                continue
            match = IMAGE_RE.match(path.name)
            if match:
                art_indices.add(int(match.group(1)))
    with_art = sum(
        1 for index in range(1, len(panels) + 1) if index in art_indices
    )

    lettering_keys = set()
    if lettering_file.is_file():
        letter_text = lettering_file.read_text(encoding="utf-8", errors="replace")
        page = None
        for line in letter_text.splitlines():
            page_match = PAGE_RE.match(line)
            if page_match:
                page = int(page_match.group(1))
                continue
            panel_match = PANEL_RE.match(line)
            if panel_match:
                lettering_keys.add((page, int(panel_match.group(1))))
    with_lettering = sum(1 for key in panels if key in lettering_keys)
    return pages, len(panels), with_art, with_lettering


def part(count, singular):
    word = singular if count == 1 else singular + "s"
    return f"{count} {word}"


def collect_totals(root):
    script_dir = root / "script"
    if not script_dir.is_dir():
        raise OSError("script/: folder is missing")
    totals = {
        "issues": 0,
        "pages": 0,
        "panels": 0,
        "with_art": 0,
        "with_lettering": 0,
    }
    for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
        entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
        if not entries:
            continue
        script_file = issue_dir / "script.md"
        if not script_file.is_file():
            raise OSError(
                f"script/{issue_dir.name}: missing required file 'script.md'"
            )
        totals["issues"] += 1
        p, pa, a, l = count_issue(
            script_file,
            root / "panels" / issue_dir.name,
            root / "lettering" / f"{issue_dir.name}.md",
        )
        totals["pages"] += p
        totals["panels"] += pa
        totals["with_art"] += a
        totals["with_lettering"] += l
    return totals


def main():
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print("Usage: python scripts/book_summary.py")
        return 0
    root = Path(".")
    try:
        totals = collect_totals(root)
    except OSError as exc:
        print(f"Error: {exc}")
        return 1
    line = ", ".join(
        [
            part(totals["issues"], "issue"),
            part(totals["pages"], "page"),
            part(totals["panels"], "panel") + " scripted",
            part(totals["with_art"], "panel") + " with art",
            part(totals["with_lettering"], "panel") + " with lettering",
        ]
    )
    print(f"Summary: {line}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
