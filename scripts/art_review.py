#!/usr/bin/env python3
"""Print the scripted panels that still have no art, and the size each needs.

Usage:
  python scripts/art_review.py
  python scripts/art_review.py --write
  python scripts/art_review.py --check
  python scripts/art_review.py --help

For each issue under script/, this reads the script for the panel order, page
and panel id, and the files under panels/<issue>/. With no arguments it prints
the missing panels and never writes a file. --write regenerates the panel art
list at docs/art-review/missing-panels.md from the scripts and the art folder,
with one Status per panel: present, bad size, bad format or missing. --check
builds the same list in memory and exits 1 when the committed list is out of
date. The report never prints story text.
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
import safe_write  # noqa: E402

ISSUE_DIR_RE = re.compile(r"^issue-([0-9]+)$")
REPORT_REL = Path("docs/art-review/missing-panels.md")
STATUS_PRESENT = "present"
STATUS_BAD_SIZE = "bad size"
STATUS_BAD_FORMAT = "bad format"
STATUS_MISSING = "missing"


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
        print("       python scripts/art_review.py --write")
        print("       python scripts/art_review.py --check")
        return "help"
    if not argv:
        return "run"
    if argv in (["--write"], ["--update"]):
        return "write"
    if argv in (["--check"], ["--dry-run"]):
        return "check"
    raise ReviewError(
        f"unexpected argument '{panel_spec.short_arg(argv[0])}'"
    )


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


def panel_statuses(root, issue, entries):
    """Return each panel index mapped to present, bad size, bad format or missing."""
    statuses = {entry["index"]: STATUS_MISSING for entry in entries}
    panel_dir = root / "panels" / issue
    if panel_spec.has_symlink_component(root, panel_dir):
        raise ReviewError(
            f"panels/{issue}: path is a symlink; refusing to read outside "
            "the repo"
        )
    if not panel_dir.exists():
        return statuses
    if not panel_dir.is_dir():
        raise ReviewError(f"panels/{issue}: not a folder")
    if panel_spec.is_unreadable_dir(panel_dir):
        raise ReviewError(
            f"panels/{issue}: cannot read folder: permission denied"
        )
    images, errors = art_check.collect_art_files(panel_dir, root)
    if errors:
        raise ReviewError(errors[0])
    files_by_panel = {}
    for path in images:
        match = art_check.PANEL_FILE_RE.match(path.name)
        if not match or f"issue-{match.group(1)}" != issue:
            continue
        index = int(match.group(2))
        if index in statuses:
            files_by_panel.setdefault(index, []).append(path)
    sizes = {
        entry["index"]: (entry["width"], entry["height"]) for entry in entries
    }
    for index, paths in files_by_panel.items():
        status = STATUS_PRESENT
        for path in paths:
            if path.suffix.lower() not in art_check.IMAGE_EXT:
                status = STATUS_BAD_FORMAT
                break
            size, _reason = art_check.inspect_image(root, path)
            if size is None:
                status = STATUS_BAD_FORMAT
                break
            width, height = size
            need_width, need_height = sizes[index]
            if (
                width != need_width
                or height != need_height
                or width < panel_spec.MIN_WIDTH_PX
                or height < panel_spec.MIN_HEIGHT_PX
            ):
                status = STATUS_BAD_SIZE
        statuses[index] = status
    return statuses


def render_report(records):
    lines = [
        "# Missing Panel Art",
        "",
        "This file is generated by `python scripts/art_review.py --write`.",
        "Do not edit it by hand. Required size is in pixels. Status is",
        "`present` when a panel image passes the size and format gate,",
        "`bad size` or `bad format` when an image exists but fails the gate,",
        "and `missing` when there is no image file.",
        "Run `python scripts/art_review.py --check` to fail when this file is",
        "out of date.",
        "",
        "| Issue | Page | Panel id | Required size | Status |",
        "| --- | --- | --- | --- | --- |",
    ]
    counts = []
    for issue, entries, statuses in records:
        missing = 0
        for entry in entries:
            index = entry["index"]
            status = statuses[index]
            if status == STATUS_MISSING:
                missing += 1
            lines.append(
                f"| {issue} | {entry['page']} | p{index:02d} | "
                f"{entry['width']} x {entry['height']} | {status} |"
            )
        counts.append((issue, missing))
    lines.extend(
        [
            "",
            "## Missing panel counts",
            "",
            "| Issue | Missing panels |",
            "| --- | --- |",
        ]
    )
    total = 0
    for issue, missing in counts:
        lines.append(f"| {issue} | {missing} |")
        total += missing
    lines.append(f"| Total | {total} |")
    return "\n".join(lines) + "\n"


def build_report(root):
    records = []
    for issue, script_file in discover_issues(root):
        entries = script_panels(root, script_file)
        statuses = panel_statuses(root, issue, entries)
        records.append((issue, entries, statuses))
    return render_report(records)


def write_report(root, text):
    shown = REPORT_REL.as_posix()
    if panel_spec.has_symlink_component(root, REPORT_REL):
        raise ReviewError(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    try:
        safe_write.write_text(
            root,
            REPORT_REL,
            text,
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
    except OSError as exc:
        raise ReviewError(
            f"cannot write {shown}: {safe_write.reason_of(exc)}"
        ) from None
    print(f"Wrote {shown}")


def check_report(root):
    shown = REPORT_REL.as_posix()
    if panel_spec.has_symlink_component(root, REPORT_REL):
        raise ReviewError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    path = root / REPORT_REL
    if not path.exists():
        raise ReviewError(
            f"{shown}: is missing; run python scripts/art_review.py --write"
        )
    if not path.is_file():
        raise ReviewError(f"{shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, REPORT_REL)
    if error:
        raise ReviewError(error)
    if text != build_report(root):
        raise ReviewError(
            f"{shown} is out of date; run python scripts/art_review.py --write"
        )
    print(f"OK: {shown} is up to date")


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
        if action == "write":
            write_report(root, build_report(root))
            return 0
        if action == "check":
            check_report(root)
            return 0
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
