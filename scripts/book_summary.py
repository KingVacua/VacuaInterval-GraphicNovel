#!/usr/bin/env python3
"""Print a plain summary of how much of the book exists.

This reports and never fails on an empty repo. A green result does not mean
the book is done.
"""
import re
from pathlib import Path

PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
IMAGE_RE = re.compile(
    r"^issue-\d{2}_p(\d{2,3})_(pencils|inks|colors|flats)\.[a-z]+$"
)


def count_issue(script_file, panels_dir, lettering_file):
    pages = 0
    panels = []
    page = None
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
    totals = {
        "issues": 0,
        "pages": 0,
        "panels": 0,
        "with_art": 0,
        "with_lettering": 0,
    }
    if script_dir.is_dir():
        for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
            script_file = issue_dir / "script.md"
            if not script_file.is_file():
                continue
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
    root = Path(".")
    totals = collect_totals(root)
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


if __name__ == "__main__":
    main()
