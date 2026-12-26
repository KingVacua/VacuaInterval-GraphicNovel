#!/usr/bin/env python3
"""Print the scripted panels that still have no art, and the size each needs.

Usage:
  python scripts/art_review.py
  python scripts/art_review.py --help

For each issue under script/, this reads the script for the panel order, page
and panel id, and the panel file names under panels/<issue>/. A panel counts as
having art when a matching stage file exists. The report does not read image
content. It never writes a file and never prints story text.
"""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_check  # noqa: E402
import panel_spec  # noqa: E402

ISSUE_DIR_RE = re.compile(r"^issue-([0-9]+)$")


class ReviewError(Exception):
    """One plain report refusal."""


def issue_sort_key(name):
    match = ISSUE_DIR_RE.fullmatch(name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/art_review.py")
        return "help"
    if argv:
        raise ReviewError(
            f"unexpected argument '{panel_spec.short_arg(argv[0])}'"
        )
    return "run"


def discover_issues(root):
    script_dir = root / "script"
    if panel_spec.has_symlink_component(root, script_dir):
        raise ReviewError(
            "script: path is a symlink; refusing to read outside the repo"
        )
    if not script_dir.exists():
        raise ReviewError("script/: folder is missing")
    if not script_dir.is_dir():
        raise ReviewError("script/: not a folder")
    if panel_spec.is_unreadable_dir(script_dir):
        raise ReviewError("script/: cannot read folder: permission denied")
    try:
        children = sorted(
            script_dir.iterdir(), key=lambda path: issue_sort_key(path.name)
        )
    except OSError as exc:
        raise ReviewError(
            f"script/: cannot read folder: {exc.strerror or exc}"
        ) from None
    issues = []
    for entry in children:
        if not entry.name.startswith("issue-") or entry.name.startswith("."):
            continue
        if entry.is_symlink():
            raise ReviewError(
                f"{entry.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not entry.is_dir():
            continue
        if panel_spec.is_unreadable_dir(entry):
            raise ReviewError(
                f"{entry.as_posix()}: cannot read folder: permission denied"
            )
        try:
            contents = [
                path for path in entry.iterdir() if path.name != ".gitkeep"
            ]
        except OSError as exc:
            raise ReviewError(
                f"{entry.as_posix()}: cannot read folder: "
                f"{exc.strerror or exc}"
            ) from None
        if not contents:
            continue
        script_file = entry / "script.md"
        if panel_spec.has_symlink_component(root, script_file):
            raise ReviewError(
                f"{script_file.as_posix()}: path is a symlink; refusing to "
                "read outside the repo"
            )
        if not script_file.exists():
            raise ReviewError(f"{script_file.as_posix()}: is not found")
        if not script_file.is_file():
            raise ReviewError(
                f"{script_file.as_posix()}: not a regular file"
            )
        issues.append((entry.name, script_file))
    return issues


def script_panels(root, script_file):
    text, error = panel_spec.safe_read_text(root, script_file)
    if error:
        raise ReviewError(error)
    problems = panel_spec.validate_script_text(
        script_file, text, check_page_count=True
    )
    if problems:
        raise ReviewError(problems[0])
    try:
        entries = panel_spec.issue_panels_text(text)
    except ValueError as exc:
        raise ReviewError(f"{script_file.as_posix()}: {exc}") from None
    for entry in entries:
        for problem in panel_spec.validate_spec_entry(entry):
            raise ReviewError(f"{script_file.as_posix()}: {problem}")
    return entries


def present_panels(root, issue):
    panel_dir = root / "panels" / issue
    present = set()
    if panel_spec.has_symlink_component(root, panel_dir):
        raise ReviewError(
            f"panels/{issue}: path is a symlink; refusing to read outside "
            "the repo"
        )
    if not panel_dir.exists():
        return present
    if not panel_dir.is_dir():
        raise ReviewError(f"panels/{issue}: not a folder")
    if panel_spec.is_unreadable_dir(panel_dir):
        raise ReviewError(
            f"panels/{issue}: cannot read folder: permission denied"
        )
    images, errors = art_check.collect_art_files(panel_dir, root)
    if errors:
        raise ReviewError(errors[0])
    for path in images:
        match = art_check.PANEL_FILE_RE.match(path.name)
        if not match or f"issue-{match.group(1)}" != issue:
            continue
        present.add(int(match.group(2)))
    return present


def plain_issue_number(issue):
    match = ISSUE_DIR_RE.fullmatch(issue)
    if match:
        return f"{int(match.group(1)):02d}"
    return issue


def render_issue(issue, entries, present):
    lines = [f"Issue {plain_issue_number(issue)} ({issue})"]
    missing = 0
    for entry in entries:
        if entry["index"] in present:
            continue
        missing += 1
        lines.append(
            f"  Page {entry['page']} Panel {entry['panel']} "
            f"(panel p{entry['index']:02d}): needs {entry['width']} x "
            f"{entry['height']} pixels"
        )
    lines.append(f"  Missing panels: {missing}")
    return lines, missing


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        action = parse_args(args)
        if action == "help":
            return 0
        root = Path.cwd()
        issues = discover_issues(root)
        if not issues:
            print("OK: no issues to review")
            return 0
        output = ["Art review: missing panels"]
        total = 0
        for issue, script_file in issues:
            entries = script_panels(root, script_file)
            present = present_panels(root, issue)
            lines, missing = render_issue(issue, entries, present)
            output.extend(lines)
            output.append("")
            total += missing
        output.append(f"Total missing panels: {total}")
        print("\n".join(output))
        return 0
    except ReviewError as exc:
        print(f"Error: {exc}")
        return 1
    except Exception as exc:
        print(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
