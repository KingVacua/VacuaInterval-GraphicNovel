#!/usr/bin/env python3
"""Print a plain summary of how much of the book exists.

This reports and never fails on an empty repo. A green result does not mean
the book is done. It exits 1 with a plain error when the script/ folder is
missing, when an issue folder has files but no script.md, or when a Page count
line disagrees with the scripted pages. A script that is a symlink, is not
valid UTF-8, cannot be read, or has a malformed Canon references line gets one
plain line naming its folder; the rest of the summary still prints.
"""
import re
import sys
from pathlib import Path

PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
PAGE_COUNT_RE = re.compile(r"^Page\s+count:\s*(.*?)\s*$")
REF_LINE_RE = re.compile(r"^Canon references[^:]*:\s*(.*)$")
IMAGE_RE = re.compile(
    r"^issue-\d{2}_p(\d{2,3})_(pencils|inks|colors|flats)\.[a-z]+$"
)


class ScriptProblem(Exception):
    """A script file that cannot be read safely."""


def folder_sort_key(name):
    match = re.fullmatch(r"(?:issue-)?(\d+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def issue_dirs(root):
    script_dir = root / "script"
    if not script_dir.is_dir():
        raise OSError("script/: folder is missing")
    return sorted(
        (path for path in script_dir.iterdir() if path.is_dir()),
        key=lambda path: folder_sort_key(path.name),
    )


def one_line(message):
    return str(message).replace("\n", " ").replace("\r", " ").strip()


def read_script(script_file):
    folder = script_file.parent.name
    rel = f"script/{folder}/script.md"
    if script_file.is_symlink():
        raise ScriptProblem(
            f"{rel} is a symlink; replace it with a regular file."
        )
    try:
        data = script_file.read_bytes()
    except OSError as exc:
        raise ScriptProblem(f"cannot read {rel}: {one_line(exc)}")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ScriptProblem(f"{rel} is not valid UTF-8; save it as UTF-8.")


def count_issue(script_file, panels_dir, lettering_file, problems=None):
    pages = 0
    panels = []
    page = None
    page_count_line = None
    text = read_script(script_file)
    folder = script_file.parent.name
    malformed_ref_line = False
    for line in text.splitlines():
        if (
            line.startswith("Canon references")
            and not malformed_ref_line
            and problems is not None
            and not REF_LINE_RE.match(line)
        ):
            problems.append(
                f"script/{folder}/script.md has a malformed Canon references "
                "line; add a colon after the heading."
            )
            malformed_ref_line = True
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


def collect_totals(root, problems=None, skip=()):
    totals = {
        "issues": 0,
        "pages": 0,
        "panels": 0,
        "with_art": 0,
        "with_lettering": 0,
    }
    for issue_dir in issue_dirs(root):
        folder = issue_dir.name
        if folder in skip:
            continue
        if issue_dir.is_symlink():
            message = (
                f"script/{folder} is a symlink; replace it with a regular "
                "folder."
            )
            if problems is None:
                raise OSError(message)
            problems.append(message)
            continue
        entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
        if not entries:
            continue
        script_file = issue_dir / "script.md"
        if not script_file.is_file() and not script_file.is_symlink():
            raise OSError(
                f"script/{folder}: missing required file 'script.md'"
            )
        try:
            p, pa, a, l = count_issue(
                script_file,
                root / "panels" / folder,
                root / "lettering" / f"{folder}.md",
                problems=problems,
            )
        except ScriptProblem as exc:
            if problems is None:
                raise OSError(str(exc))
            problems.append(str(exc))
            continue
        totals["issues"] += 1
        totals["pages"] += p
        totals["panels"] += pa
        totals["with_art"] += a
        totals["with_lettering"] += l
    return totals


def main():
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        print("Usage: python scripts/book_summary.py")
        return 0
    if args:
        print(f"Error: unexpected argument {args[0]!r}")
        return 1
    root = Path(".")
    problems = []
    try:
        totals = collect_totals(root, problems=problems)
    except OSError as exc:
        print(f"Error: {one_line(exc)}")
        return 1
    for problem in problems:
        print(f"Error: {one_line(problem)}")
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
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
