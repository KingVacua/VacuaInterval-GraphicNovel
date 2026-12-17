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
import re
import sys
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
    args = parser.parse_args()

    if args.sample and args.issue:
        fail("use either --sample or an issue, not both")
    if not args.sample and not args.issue:
        fail("give an issue or --sample")

    if args.sample:
        pages = parse_script_text(SAMPLE_SCRIPT)
        sample = True
        default_output = Path("build") / "layout-sample.html"
    else:
        label, script_path = issue_from_arg(args.issue)
        if not script_path.is_file():
            fail(f"{script_path} is not found")
        try:
            text = script_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            fail(f"cannot read {script_path}: {exc}")
        pages = parse_script_text(text)
        sample = False
        default_output = Path("build") / f"layout-{label}.html"

    output_path = Path(args.output) if args.output else default_output
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(render_sheet(pages, sample), encoding="utf-8")
    except OSError as exc:
        fail(f"cannot write {output_path}: {exc}")
    print(f"Built {output_path}")


if __name__ == "__main__":
    main()
