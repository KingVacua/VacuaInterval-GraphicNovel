#!/usr/bin/env python3
"""Create the script and lettering files for one new issue."""
import re
import sys
from pathlib import Path

from safe_write import SafeWriteError, reason_of, write_text

ROOT = Path(".")
MAX_FOLDER_BYTES = 255
ISSUE_RE = re.compile(r"^issue-[0-9]+$")
SCRIPT_TEMPLATE = """## Logline

## Pages

## Panel beats

## Lettering notes

## Continuity
"""
LETTERING_TEMPLATE = """# Lettering: {issue}

<!-- Example row commented out until the script has pages and panels:
<!-- ## Page 1 -->
<!-- ### Panel 1 -->
<!-- - Balloons: Placeholder line. -->
<!-- - Captions: Placeholder caption. -->
<!-- - SFX: Placeholder sound. -->
-->
"""


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def usage():
    print("Usage: python scripts/new_issue.py <issue-name>")


def _remove_created(script_rel, lettering_rel, created_dirs):
    for rel in (lettering_rel, script_rel):
        path = ROOT / rel
        try:
            if path.is_symlink() or path.is_file():
                path.unlink()
        except OSError:
            pass
    for folder in created_dirs:
        try:
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass


def main():
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        usage()
        return
    if len(args) != 1:
        fail("issue name must look like issue-01")
    issue = args[0]
    if (
        "\x00" in issue
        or ".." in issue
        or "/" in issue
        or "\\" in issue
        or not ISSUE_RE.fullmatch(issue)
        or len(issue.encode("utf-8")) > MAX_FOLDER_BYTES
    ):
        fail("issue name must look like issue-01")

    script_rel = Path("script") / issue / "script.md"
    lettering_rel = Path("lettering") / f"{issue}.md"
    issue_dir = ROOT / "script" / issue
    lettering_path = ROOT / lettering_rel
    if issue_dir.exists() or issue_dir.is_symlink():
        fail(f"script/{issue} already exists; refusing to overwrite")
    if lettering_path.exists() or lettering_path.is_symlink():
        fail(f"lettering/{issue}.md already exists; refusing to overwrite")

    created_dirs = []
    for rel in (script_rel, lettering_rel):
        current = (ROOT / rel).parent
        while current != ROOT and not current.exists():
            if current not in created_dirs:
                created_dirs.append(current)
            current = current.parent
    created_dirs.sort(key=lambda folder: len(folder.parts), reverse=True)
    current_rel = script_rel
    try:
        write_text(
            ROOT,
            script_rel,
            SCRIPT_TEMPLATE,
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
        current_rel = lettering_rel
        write_text(
            ROOT,
            lettering_rel,
            LETTERING_TEMPLATE.format(issue=issue),
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
    except (SafeWriteError, OSError) as exc:
        _remove_created(script_rel, lettering_rel, created_dirs)
        fail(f"cannot write {current_rel.as_posix()}: {reason_of(exc)}")

    print(f"Created {script_rel.as_posix()}")
    print(f"Created {lettering_rel.as_posix()}")
    print(f"NEW ISSUE: {issue} ready: 2 files written")


if __name__ == "__main__":
    main()
