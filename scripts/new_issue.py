#!/usr/bin/env python3
"""Create script/issue-NN/script.md from the issue template."""
import re
import sys
from pathlib import Path

ROOT = Path(".")
MAX_FOLDER_BYTES = 255


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def build_script(template_text, label):
    """Keep the template header and sections, with no pages or panels yet."""
    out = []
    skip_pages = False
    for line in template_text.splitlines():
        if skip_pages:
            if line.strip() == "## Continuity checks":
                skip_pages = False
                out.append(line)
            continue
        if line.startswith("## Page "):
            skip_pages = True
            continue
        if line.startswith("# Issue"):
            out.append(f"# Issue {label}: Title")
            continue
        if re.match(r"^(Status|Page count|Canon references|Game tie-in)\b", line):
            out.append(line.split(":", 1)[0] + ":")
            continue
        if line.strip() == "One paragraph.":
            continue
        out.append(line)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).rstrip() + "\n"
    return text


def main():
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        print("Usage: python scripts/new_issue.py <issue-number>")
        return
    if not args:
        fail("missing issue number")
    if len(args) > 1:
        fail(f"unexpected argument {args[1]!r}")
    raw = args[0]
    if not re.fullmatch(r"\d+", raw):
        fail(f"issue number {raw!r} is not a whole number")
    if len(f"issue-{raw}".encode("utf-8")) > MAX_FOLDER_BYTES:
        fail("issue number is too long for a folder name")
    number = int(raw)
    if number < 1:
        fail(f"issue number {raw!r} must be a whole number of 1 or more")

    label = f"{number:02d}"
    script_dir = ROOT / "script"
    if not script_dir.is_dir():
        fail("script/ folder is missing")
    template = script_dir / "_ISSUE_TEMPLATE.md"
    if not template.is_file():
        fail("script/_ISSUE_TEMPLATE.md is missing")
    target = script_dir / f"issue-{label}"
    if target.exists() or target.is_symlink():
        fail(f"script/issue-{label} already exists; refusing to overwrite")

    try:
        content = build_script(template.read_text(encoding="utf-8"), label)
    except (OSError, UnicodeDecodeError) as exc:
        fail(f"cannot read script/_ISSUE_TEMPLATE.md: {exc}")

    try:
        target.mkdir()
    except FileExistsError:
        fail(f"script/issue-{label} already exists; refusing to overwrite")
    except OSError as exc:
        fail(f"cannot create script/issue-{label}: {exc}")
    script_file = target / "script.md"
    try:
        with script_file.open("x", encoding="utf-8") as handle:
            handle.write(content)
    except FileExistsError:
        fail(f"{script_file} already exists; refusing to overwrite")
    except OSError as exc:
        try:
            if script_file.is_file() or script_file.is_symlink():
                script_file.unlink()
            target.rmdir()
        except OSError:
            pass
        fail(f"cannot write {script_file}: {exc}")

    print(f"Created script/issue-{label}/script.md")


if __name__ == "__main__":
    main()
