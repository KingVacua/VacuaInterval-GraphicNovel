#!/usr/bin/env python3
"""Build a self-contained HTML layout sheet from an issue script.

Usage:
  python scripts/layout_sheet.py 1
  python scripts/layout_sheet.py script/issue-01/script.md
  python scripts/layout_sheet.py --sample --output docs/layout-sample.html

The sheet uses only mechanical labels: Page, Panel, Caption and Line. It never
prints the script's title or text, and it uses no outside files or scripts.
"""
import argparse
import html
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")

# Page layout rules. panel_spec.py and art_check.py read these same values.
ROOT_FONT_PX = 16
PAGE_MAX_REM = 56
PAGE_PADDING_REM = 1
PANEL_GAP_REM = 0.75
PANEL_MIN_REM = 16
PANEL_BORDER_PX = 1
PANEL_PADDING_REM = 0.5
ART_RATIO = (4, 3)

PROTECTED_DIRS = {
    ".git",
    "script",
    "story-bible",
    "lettering",
    "panels",
    "canon",
}
PROTECTED_FILES = {"roles.json"}

SAMPLE_SCRIPT = """# Sample layout, no story

## Page 1
### Panel 1
- Caption:
- Dialogue:

### Panel 2
- Caption:
- Dialogue:

### Panel 3
- Caption:
- Dialogue:

## Page 2
### Panel 1
- Caption:
- Dialogue:

### Panel 2
- Caption:
- Dialogue:

### Panel 3
- Caption:
- Dialogue:

### Panel 4
- Caption:
- Dialogue:
"""


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain error line for bad arguments."""

    def error(self, message):
        fail(message)


def parse_script_text(text):
    """Return pages and panels in reading order from script Markdown."""
    pages = []
    page = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = {"number": int(page_match.group(1)), "panels": []}
            pages.append(page)
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            if page is None:
                page = {"number": 1, "panels": []}
                pages.append(page)
            page["panels"].append({"number": int(panel_match.group(1))})
    return pages


def page_warnings(page):
    warnings = []
    expected = 1
    for panel in page["panels"]:
        actual = panel["number"]
        if actual > expected:
            warnings.append(
                f"Panel number gap: expected Panel {expected}, "
                f"found Panel {actual}."
            )
        elif actual < expected:
            warnings.append(
                f"Panel number order: expected Panel {expected}, "
                f"found Panel {actual}."
            )
        expected = actual + 1
    return warnings


def render_sheet(pages, sample=False):
    total = len(pages)
    esc = lambda value: html.escape(str(value), quote=True)
    out = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Layout sheet</title>",
        "<style>",
        "body{font-family:system-ui,sans-serif;margin:0;padding:1rem;background:#eee;color:#111;line-height:1.4}",
        f"main{{max-width:{PAGE_MAX_REM}rem;margin:0 auto}}",
        ".banner{background:#fff3cd;border:2px solid #b8860b;padding:0.75rem 1rem;font-weight:700;font-size:1.15rem;margin:0 0 1rem}",
        "h1{font-size:1.4rem;margin:0 0 0.25rem}",
        ".count{font-size:1rem;margin:0 0 1rem}",
        f".page{{background:#fff;border:2px solid #333;padding:{PAGE_PADDING_REM}rem;margin:0 0 1.5rem}}",
        "h2{font-size:1.2rem;margin:0 0 0.75rem}",
        f".panels{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,{PANEL_MIN_REM}rem),1fr));gap:{PANEL_GAP_REM}rem}}",
        f".panel{{border:{PANEL_BORDER_PX}px solid #444;background:#fafafa;padding:{PANEL_PADDING_REM}rem}}",
        f".art{{background:#c8c8c8;border:1px solid #666;aspect-ratio:{ART_RATIO[0]}/{ART_RATIO[1]};display:flex;align-items:center;justify-content:center;font-weight:700;font-size:1.1rem;margin:0 0 0.5rem}}",
        ".caption{background:#fff;border:1px solid #555;padding:0.5rem;font-size:1rem;min-height:2.5rem;margin:0 0 0.5rem}",
        ".line{background:#fff;border:1px solid #555;border-radius:1rem;padding:0.5rem 0.75rem;font-size:1rem;min-height:2.5rem}",
        ".warning{background:#f8d7da;border:1px solid #a00;color:#700;padding:0.5rem;margin:0 0 0.75rem;font-weight:700}",
        "</style>",
        "</head>",
        "<body>",
        "<main>",
    ]
    if sample:
        out.append('<p class="banner">Sample layout, no story</p>')
    out.append("<h1>Layout sheet</h1>")
    out.append(f'<p class="count">Pages: {total}</p>')

    if not pages:
        out.append('<p class="warning">No pages.</p>')

    for page_index, page in enumerate(pages, start=1):
        out.append('<section class="page">')
        out.append(f"<h2>Page {page_index} of {total}</h2>")
        for warning in page_warnings(page):
            out.append(f'<p class="warning">{esc(warning)}</p>')
        out.append('<div class="panels">')
        for panel in page["panels"]:
            number = panel["number"]
            out.append('<article class="panel">')
            out.append(f'<div class="art">Panel {number}</div>')
            out.append('<div class="caption">Caption</div>')
            out.append('<div class="line">Line</div>')
            out.append("</article>")
        out.append("</div>")
        out.append("</section>")

    out.extend(["</main>", "</body>", "</html>"])
    return "\n".join(out) + "\n"


def issue_from_arg(raw):
    raw = raw.strip()
    candidate = Path(raw)
    if candidate.suffix == ".md" or "/" in raw or "\\" in raw:
        label = (
            candidate.parent.name
            if candidate.name == "script.md"
            else candidate.stem
        )
        return label, candidate
    match = re.fullmatch(r"(?:issue-)?(\d+)", raw)
    if not match:
        fail(f"issue number '{raw}' is not a whole number")
    number = int(match.group(1))
    if number < 1:
        fail(f"issue number '{raw}' must be a whole number of 1 or more")
    label = f"issue-{number:02d}"
    return label, Path("script") / label / "script.md"


def is_within(root, path):
    try:
        root_resolved = root.resolve()
        path_resolved = path.resolve(strict=False)
        path_resolved.relative_to(root_resolved)
        return True
    except (OSError, ValueError):
        return False


def has_symlink_component(root, path):
    root_resolved = root.resolve()
    candidate = path if path.is_absolute() else root_resolved / path
    current = candidate
    while True:
        if current.is_symlink():
            return True
        if current == root_resolved or current == current.parent:
            break
        current = current.parent
    return False


def is_empty_issue_dir(issue_dir):
    try:
        entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
    except OSError:
        return False
    return not entries


def check_output_path(root, output_path):
    root_resolved = root.resolve()
    candidate = (
        output_path
        if output_path.is_absolute()
        else root_resolved / output_path
    )
    normalized = Path(os.path.normpath(str(candidate)))
    for path in (normalized, candidate.resolve(strict=False)):
        try:
            rel = path.relative_to(root_resolved)
        except ValueError:
            continue
        if rel.parts and (
            rel.parts[0] in PROTECTED_DIRS
            or str(rel) in PROTECTED_FILES
        ):
            fail(f"refusing to write inside protected path: {output_path}")
    if has_symlink_component(root, output_path):
        fail(f"refusing to write through a symlink: {output_path}")


def write_output(output_path, text):
    if output_path.is_symlink():
        raise OSError("path is a symlink; refusing to write through it")
    if output_path.exists():
        if not output_path.is_file():
            raise OSError("path is not a regular file")
        info = output_path.stat()
        if (info.st_mode & 0o222) == 0:
            raise PermissionError("file is read-only")
        mode = stat.S_IMODE(info.st_mode)
    else:
        mode = 0o644
    parent = output_path.parent
    if parent.exists():
        if parent.is_symlink():
            raise OSError("parent folder is a symlink")
        if not parent.is_dir():
            raise OSError("parent path is not a folder")
        if (parent.stat().st_mode & 0o222) == 0:
            raise PermissionError("folder is read-only")
    else:
        parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.", suffix=".tmp", dir=str(parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, output_path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def main():
    argv = sys.argv[1:]
    parser = PlainArgumentParser(description=__doc__, add_help=False)
    parser.add_argument(
        "issue",
        nargs="?",
        help="issue number (for example 1) or path to script.md",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="build the built-in two-page sample sheet",
    )
    parser.add_argument("--output", help="output HTML file path")
    if argv in (["-h"], ["--help"]):
        parser.print_help()
        return
    args = parser.parse_args(argv)

    if args.sample and args.issue:
        fail("use either --sample or an issue, not both")
    if not args.sample and not args.issue:
        fail("give an issue or --sample")

    root = Path(".")
    script_dir = root / "script"
    if args.sample:
        pages = parse_script_text(SAMPLE_SCRIPT)
        sample = True
        default_output = Path("build") / "layout-sample.html"
    else:
        label, script_path = issue_from_arg(args.issue)
        if has_symlink_component(root, script_path):
            fail(f"{script_path} is a symlink")
        if not is_within(root, script_path):
            fail(f"{script_path} is outside the repo")
        issue_dir = script_dir / label
        if not script_path.is_file():
            if (
                not script_path.is_absolute()
                and issue_dir.is_dir()
                and not issue_dir.is_symlink()
                and is_empty_issue_dir(issue_dir)
            ):
                pages = []
                sample = False
                default_output = Path("build") / f"layout-{label}.html"
            else:
                fail(f"{script_path} is not found")
        else:
            try:
                info = script_path.stat()
                if (info.st_mode & 0o444) == 0:
                    raise PermissionError("permission denied")
                text = script_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                fail(f"cannot read {script_path}: {exc}")
            pages = parse_script_text(text)
            sample = False
            default_output = Path("build") / f"layout-{label}.html"

    output_path = Path(args.output) if args.output else default_output
    check_output_path(root, output_path)
    try:
        write_output(output_path, render_sheet(pages, sample))
    except OSError as exc:
        fail(f"cannot write {output_path}: {exc}")
    print(f"Built {output_path}")


if __name__ == "__main__":
    main()
