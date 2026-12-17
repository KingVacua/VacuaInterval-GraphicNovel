#!/usr/bin/env python3
"""Print the pixel size each panel image needs for the page layout.

Usage:
  python scripts/panel_spec.py
  python scripts/panel_spec.py 1
  python scripts/panel_spec.py script/issue-01/script.md

The sizes come from the page layout rules in scripts/layout_sheet.py. Each
panel image is a PNG or JPEG at the exact size printed for its panel, and at
least 1000 x 750 pixels. The output has panel locations and sizes only; it
never prints story text.
"""
import argparse
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import layout_sheet  # noqa: E402

PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")

ART_SCALE = 4
MIN_WIDTH_PX = 1000
MIN_HEIGHT_PX = 750


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def parse_script_text(text):
    """Return pages with panel numbers in reading order."""
    pages = []
    page = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = {"number": int(page_match.group(1)), "panels": []}
            pages.append(page)
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            page["panels"].append(int(panel_match.group(1)))
    return pages


def panel_pixel_size(panel_count):
    """Return (width, height) in image pixels for one panel on a page."""
    rem = layout_sheet.ROOT_FONT_PX
    page_width = layout_sheet.PAGE_MAX_REM * rem
    page_padding = layout_sheet.PAGE_PADDING_REM * rem
    gap = layout_sheet.PANEL_GAP_REM * rem
    min_column = layout_sheet.PANEL_MIN_REM * rem
    border = layout_sheet.PANEL_BORDER_PX
    padding = layout_sheet.PANEL_PADDING_REM * rem

    content_width = page_width - 2 * page_padding
    max_columns = max(1, int((content_width + gap) // (min_column + gap)))
    columns = max(1, min(panel_count, max_columns))
    column_width = (content_width - gap * (columns - 1)) / columns
    art_width = column_width - 2 * (border + padding)

    width = int(round(art_width * ART_SCALE))
    height = int(
        round(width * layout_sheet.ART_RATIO[1] / layout_sheet.ART_RATIO[0])
    )
    return width, height


def issue_panels(path):
    """Return one spec entry for each scripted panel in reading order."""
    pages = parse_script_text(path.read_text(encoding="utf-8", errors="replace"))
    entries = []
    index = 0
    for page in pages:
        width, height = panel_pixel_size(len(page["panels"]))
        for panel in page["panels"]:
            index += 1
            entries.append(
                {
                    "index": index,
                    "page": page["number"],
                    "panel": panel,
                    "width": width,
                    "height": height,
                }
            )
    return entries


def issue_from_arg(raw):
    raw = raw.strip()
    candidate = Path(raw)
    if candidate.suffix == ".md" or "/" in raw or "\\" in raw:
        if candidate.name == "script.md":
            label = candidate.parent.name
        else:
            label = candidate.stem
        return label, candidate
    match = re.fullmatch(r"(?:issue-)?(\d+)", raw)
    if not match:
        fail(f"issue number '{raw}' is not a whole number")
    number = int(match.group(1))
    if number < 1:
        fail(f"issue number '{raw}' must be a whole number of 1 or more")
    label = f"issue-{number:02d}"
    return label, Path("script") / label / "script.md"


def print_spec(label, entries):
    print(f"Panel art spec for {label}")
    print(
        f"Every image must be a valid PNG or JPEG, at least "
        f"{MIN_WIDTH_PX} x {MIN_HEIGHT_PX} pixels, and the size shown."
    )
    for entry in entries:
        print(
            f"Page {entry['page']} Panel {entry['panel']} "
            f"(panel p{entry['index']:02d}): "
            f"{entry['width']} x {entry['height']} pixels"
        )


def spec_for(root, label, script_path):
    if not script_path.is_file():
        fail(f"{script_path.as_posix().replace(str(root) + '/', '')} is not found")
    entries = issue_panels(script_path)
    if not entries:
        fail(f"{script_path.as_posix()} has no scripted panels")
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "issue",
        nargs="?",
        help="issue number (for example 1) or path to script.md",
    )
    args = parser.parse_args()

    root = Path(".")
    script_dir = root / "script"
    if not script_dir.is_dir():
        fail("script/: folder is missing")

    if args.issue:
        label, script_path = issue_from_arg(args.issue)
        entries = spec_for(root, label, script_path)
        print_spec(label, entries)
        return

    targets = []
    for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
        if not issue_dir.name.startswith("issue-"):
            continue
        entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
        if not entries:
            continue
        script_path = issue_dir / "script.md"
        if not script_path.is_file():
            fail(f"script/{issue_dir.name}/script.md is not found")
        targets.append((issue_dir.name, script_path))

    if not targets:
        print("OK: no issues to spec")
        return
    for label, script_path in targets:
        entries = spec_for(root, label, script_path)
        print_spec(label, entries)


if __name__ == "__main__":
    main()
