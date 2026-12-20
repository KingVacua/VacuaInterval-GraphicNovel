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
import math
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
PAGE_LIKE_RE = re.compile(r"^##\s+Page(?![A-Za-z])")
PANEL_LIKE_RE = re.compile(r"^###\s+Panel(?![A-Za-z])")
TOP_FIELD_RE = re.compile(r"^([A-Za-z][^:]*):(.*)$")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")
PANEL_FIELD_LABELS = {
    "shot / framing",
    "shape",
    "action",
    "caption",
    "sfx",
    "art notes",
}

# Page layout rules. panel_spec.py and art_check.py read these same values.
ROOT_FONT_PX = 16
PAGE_MAX_REM = 56
PAGE_PADDING_REM = 1
PANEL_GAP_REM = 0.75
PANEL_MIN_REM = 16
PANEL_BORDER_PX = 1
PANEL_PADDING_REM = 0.5
ART_RATIO = (4, 3)

MAX_TEXT_BYTES = 8 * 1024 * 1024
MAX_NUMBER_DIGITS = 6
MAX_PAGE_NUMBER = 999
MAX_PANEL_NUMBER = 999
MAX_PAGES = 100
MAX_PANELS_PER_PAGE = 20
MAX_PANELS_TOTAL = 500
MAX_LINE_CHARS = 100_000
MAX_SCRIPT_LINES = 20_000
MAX_TITLE_CHARS = 200
MAX_ARG_CHARS = 4096
MAX_PAGE_MAX_REM = 100
MAX_PAGE_WIDTH_PX = 3200
ART_SCALE = 4
MIN_IMAGE_WIDTH_PX = 1000
MIN_IMAGE_HEIGHT_PX = 750
MAX_IMAGE_SIDE_PX = 10_000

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


def _has_control(value):
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def _has_non_ascii(value):
    return any(ord(char) > 126 for char in value)


def _parse_id(digits, maximum):
    if len(digits) > MAX_NUMBER_DIGITS:
        return None, "value is too long"
    try:
        value = int(digits)
    except ValueError:
        return None, "must be a whole number of 1 or more"
    if value < 1:
        return None, "must be 1 or more"
    if value > maximum:
        return None, f"value is too large (max {maximum})"
    return value, None


def short_arg(raw):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > 80:
        text = text[:80] + "..."
    return text


def argument_problem(raw):
    if len(raw) > MAX_ARG_CHARS:
        return "argument is too long"
    if _has_control(raw):
        return "argument contains control characters"
    return None


def layout_rule_problems():
    problems = []

    def number(name, low, high):
        value = globals().get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            problems.append(f"{name} must be a number")
        elif not math.isfinite(value):
            problems.append(f"{name} must be a finite number")
        elif not (low <= value <= high):
            problems.append(
                f"{name} is out of range (min {low}, max {high})"
            )

    number("ROOT_FONT_PX", 1, 64)
    number("PAGE_MAX_REM", 1, MAX_PAGE_MAX_REM)
    number("PAGE_PADDING_REM", 0, 100)
    number("PANEL_GAP_REM", 0, 100)
    number("PANEL_MIN_REM", 1, 200)
    number("PANEL_BORDER_PX", 0, 100)
    number("PANEL_PADDING_REM", 0, 100)
    ratio = ART_RATIO
    if not isinstance(ratio, (tuple, list)) or len(ratio) != 2:
        problems.append("ART_RATIO must be two whole numbers")
    else:
        for part in ratio:
            if isinstance(part, bool) or not isinstance(part, int):
                problems.append("ART_RATIO must be two whole numbers")
                break
            if not (1 <= part <= 100):
                problems.append(
                    "ART_RATIO values are out of range (min 1, max 100)"
                )
                break
    if not problems:
        rem = ROOT_FONT_PX
        if 2 * PAGE_PADDING_REM >= PAGE_MAX_REM:
            problems.append("page margins leave no content width")
        if PAGE_MAX_REM * rem > MAX_PAGE_WIDTH_PX:
            problems.append(
                f"page width is too large (max {MAX_PAGE_WIDTH_PX} pixels)"
            )
        content = PAGE_MAX_REM * rem - 2 * PAGE_PADDING_REM * rem
        gap = PANEL_GAP_REM * rem
        min_col = PANEL_MIN_REM * rem
        if content <= 0 or gap < 0 or min_col <= 0:
            problems.append("page layout rules give invalid column widths")
        else:
            for count in range(1, MAX_PANELS_PER_PAGE + 1):
                max_columns = max(
                    1, int((content + gap) // (min_col + gap))
                )
                columns = max(1, min(count, max_columns))
                column_width = (content - gap * (columns - 1)) / columns
                art_width = column_width - 2 * (
                    PANEL_BORDER_PX + PANEL_PADDING_REM * rem
                )
                if not math.isfinite(art_width) or art_width <= 0:
                    problems.append(
                        "page layout rules give a non-positive panel width"
                    )
                    break
                width_px = int(round(art_width * ART_SCALE))
                height_px = int(
                    round(width_px * ratio[1] / ratio[0])
                )
                if (
                    width_px < MIN_IMAGE_WIDTH_PX
                    or height_px < MIN_IMAGE_HEIGHT_PX
                    or width_px > MAX_IMAGE_SIDE_PX
                    or height_px > MAX_IMAGE_SIDE_PX
                ):
                    problems.append(
                        "page layout rules produce an invalid panel image "
                        "size"
                    )
                    break
    return problems


def validate_layout_rules():
    problems = layout_rule_problems()
    if problems:
        raise ValueError(
            "layout rules are invalid: " + "; ".join(problems)
        )


def validate_layout_text(path, text):
    """Return plain errors for bad layout headings, counts and text."""
    shown = path.as_posix()
    errors = []
    if not text.strip():
        return [f"{shown}: file is empty"]
    lines = text.splitlines()
    if len(lines) > MAX_SCRIPT_LINES:
        return [
            f"{shown}: script has too many lines ({len(lines)}; "
            f"max {MAX_SCRIPT_LINES})"
        ]
    first_line = next(
        (index for index, line in enumerate(lines) if line.strip()),
        None,
    )
    if (
        first_line is None
        or not lines[first_line].startswith("# ")
        or lines[first_line].startswith("##")
    ):
        errors.append(
            f"{shown}: line 1: Title field is missing: expected '# Title'"
        )
    else:
        title = lines[first_line][2:].strip()
        if len(title) > MAX_TITLE_CHARS:
            errors.append(
                f"{shown}: line {first_line + 1}: Title field is too long "
                f"({len(title)} characters; max {MAX_TITLE_CHARS})"
            )
        elif _has_control(title):
            errors.append(
                f"{shown}: line {first_line + 1}: Title field contains "
                "control characters"
            )

    page = None
    panel = None
    page_panel_count = 0
    total_pages = 0
    total_panels = 0
    seen_pages = set()
    seen_panels = set()
    seen_page_heading = False
    in_top = True
    page_count_value = None
    page_count_line = None

    for line_no, line in enumerate(lines, start=1):
        if len(line) > MAX_LINE_CHARS:
            errors.append(
                f"{shown}: line {line_no}: line is too long "
                f"({len(line)} characters; max {MAX_LINE_CHARS})"
            )
            continue
        if line.startswith(("## ", "### ")):
            in_top = False
        if PAGE_LIKE_RE.match(line):
            in_top = False
            seen_page_heading = True
            page = None
            panel = None
            match = PAGE_RE.match(line)
            if not match:
                errors.append(
                    f"{shown}: line {line_no}: Page field is malformed; "
                    "expected '## Page N' with a whole number of 1 or more"
                )
                continue
            number, problem = _parse_id(match.group(1), MAX_PAGE_NUMBER)
            if problem:
                errors.append(
                    f"{shown}: line {line_no}: Page field {problem}"
                )
                continue
            if number in seen_pages:
                errors.append(
                    f"{shown}: line {line_no}: Page field is a duplicate "
                    f"page id: Page {number}"
                )
            else:
                seen_pages.add(number)
            total_pages += 1
            if total_pages > MAX_PAGES:
                errors.append(
                    f"{shown}: line {line_no}: script has too many pages "
                    f"(max {MAX_PAGES})"
                )
                break
            page = number
            page_panel_count = 0
            continue
        if PANEL_LIKE_RE.match(line):
            in_top = False
            panel = None
            match = PANEL_RE.match(line)
            if not match:
                errors.append(
                    f"{shown}: line {line_no}: Panel field is malformed; "
                    "expected '### Panel N' with a whole number of 1 or more"
                )
                continue
            number, problem = _parse_id(match.group(1), MAX_PANEL_NUMBER)
            if problem:
                errors.append(
                    f"{shown}: line {line_no}: Panel field {problem}"
                )
                continue
            if page is None:
                if not seen_page_heading:
                    errors.append(
                        f"{shown}: line {line_no}: Panel field appears "
                        "before any Page"
                    )
                continue
            key = (page, number)
            if key in seen_panels:
                errors.append(
                    f"{shown}: line {line_no}: Panel field is a duplicate "
                    f"panel id on Page {page}: Panel {number}"
                )
            else:
                seen_panels.add(key)
            page_panel_count += 1
            total_panels += 1
            if page_panel_count > MAX_PANELS_PER_PAGE:
                errors.append(
                    f"{shown}: line {line_no}: Page {page} has too many "
                    f"panels (max {MAX_PANELS_PER_PAGE})"
                )
                break
            if total_panels > MAX_PANELS_TOTAL:
                errors.append(
                    f"{shown}: line {line_no}: script has too many panels "
                    f"(max {MAX_PANELS_TOTAL})"
                )
                break
            panel = number
            continue
        if line.startswith("#"):
            panel = None
            continue
        if panel is not None and not in_top:
            field_match = FIELD_RE.match(line)
            if field_match:
                raw_label = field_match.group(1).strip()
                value = field_match.group(2).strip()
                if (
                    not raw_label
                    or _has_control(raw_label)
                    or _has_non_ascii(raw_label)
                ):
                    errors.append(
                        f"{shown}: line {line_no}: Panel field contains "
                        "unsupported characters"
                    )
                    continue
                lowered = raw_label.lower()
                if (
                    lowered not in PANEL_FIELD_LABELS
                    and not lowered.startswith("dialogue")
                ):
                    errors.append(
                        f"{shown}: line {line_no}: unknown panel field "
                        f"'{raw_label}'"
                    )
                    continue
                if _has_control(value):
                    errors.append(
                        f"{shown}: line {line_no}: {raw_label} field "
                        "contains control characters"
                    )
                    continue
                if (
                    lowered == "caption"
                    or lowered.startswith("dialogue")
                    or lowered == "sfx"
                    or lowered == "shape"
                ) and len(value) > 200:
                    errors.append(
                        f"{shown}: line {line_no}: {raw_label} field is "
                        f"too long ({len(value)} characters; max 200)"
                    )
            continue
        if not in_top or not line.strip():
            continue
        match = TOP_FIELD_RE.match(line)
        if not match:
            continue
        raw_label = match.group(1).strip()
        value = match.group(2).strip()
        if _has_control(raw_label) or _has_non_ascii(raw_label):
            errors.append(
                f"{shown}: line {line_no}: field name contains "
                "unsupported characters"
            )
            continue
        lowered = raw_label.lower()
        if lowered == "status":
            if not value:
                errors.append(f"{shown}: line {line_no}: Status field is empty")
            elif len(value) > 50:
                errors.append(
                    f"{shown}: line {line_no}: Status field is too long "
                    f"({len(value)} characters; max 50)"
                )
            elif _has_control(value) or _has_non_ascii(value):
                errors.append(
                    f"{shown}: line {line_no}: Status field contains "
                    "unsupported characters"
                )
            elif value.lower() in ("null", "true", "false"):
                errors.append(
                    f"{shown}: line {line_no}: Status field must be text"
                )
            elif not re.fullmatch(r"[A-Za-z |]+", value):
                errors.append(
                    f"{shown}: line {line_no}: Status field must be text"
                )
        elif lowered == "page count":
            if not value:
                errors.append(
                    f"{shown}: line {line_no}: Page count field is empty"
                )
            elif len(value) > MAX_NUMBER_DIGITS:
                errors.append(
                    f"{shown}: line {line_no}: Page count field is too long"
                )
            elif not re.fullmatch(r"[0-9]+", value):
                errors.append(
                    f"{shown}: line {line_no}: Page count field must be "
                    "a whole number of 0 or more"
                )
            else:
                count = int(value)
                if count > MAX_PAGES:
                    errors.append(
                        f"{shown}: line {line_no}: Page count field is too "
                        f"large (max {MAX_PAGES})"
                    )
                else:
                    page_count_value = count
                    page_count_line = line_no
        elif raw_label.startswith("Canon references"):
            if not value:
                errors.append(
                    f"{shown}: line {line_no}: Canon references field is empty"
                )
            elif len(value) > 500:
                errors.append(
                    f"{shown}: line {line_no}: Canon references field is too long"
                )
            elif _has_control(value) or _has_non_ascii(value):
                errors.append(
                    f"{shown}: line {line_no}: Canon references field "
                    "contains unsupported characters"
                )
            elif value.lower() in ("null", "true", "false") or value.startswith(
                ("[", "{")
            ):
                errors.append(
                    f"{shown}: line {line_no}: Canon references field must be text"
                )
        elif raw_label.startswith("Game tie-in"):
            if value:
                if len(value) > 500:
                    errors.append(
                        f"{shown}: line {line_no}: Game tie-in field is too long"
                    )
                elif _has_control(value) or _has_non_ascii(value):
                    errors.append(
                        f"{shown}: line {line_no}: Game tie-in field "
                        "contains unsupported characters"
                    )
                elif value.lower() in ("null", "true", "false") or value.startswith(
                    ("[", "{")
                ):
                    errors.append(
                        f"{shown}: line {line_no}: Game tie-in field must be text"
                    )
        else:
            errors.append(
                f"{shown}: line {line_no}: unknown field '{raw_label}'"
            )

    if page_count_value is not None and page_count_value != total_pages:
        errors.append(
            f"{shown}: line {page_count_line}: Page count field says "
            f"{page_count_value}, but script has {total_pages} page(s)"
        )
    return errors


def parse_script_text(text, strict=False):
    """Return pages and panels in reading order from script Markdown."""
    pages = []
    page = None
    total_panels = 0
    seen_pages = set()
    seen_panels = set()
    for line in text.splitlines():
        if len(line) > MAX_LINE_CHARS:
            if strict:
                raise ValueError("line is too long")
            continue
        page_match = PAGE_RE.match(line)
        if page_match:
            number, problem = _parse_id(
                page_match.group(1), MAX_PAGE_NUMBER
            )
            if problem:
                if strict:
                    raise ValueError(f"Page field {problem}")
                continue
            if number in seen_pages:
                if strict:
                    raise ValueError(
                        f"duplicate page id: Page {number}"
                    )
                page = None
                continue
            if len(pages) >= MAX_PAGES:
                if strict:
                    raise ValueError(
                        f"script has too many pages (max {MAX_PAGES})"
                    )
                break
            seen_pages.add(number)
            page = {"number": number, "panels": []}
            pages.append(page)
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            number, problem = _parse_id(
                panel_match.group(1), MAX_PANEL_NUMBER
            )
            if problem:
                if strict:
                    raise ValueError(f"Panel field {problem}")
                continue
            if page is None:
                if strict:
                    raise ValueError("Panel field appears before any Page")
                page = {"number": 1, "panels": []}
                pages.append(page)
            key = (page["number"], number)
            if key in seen_panels:
                if strict:
                    raise ValueError(
                        f"duplicate panel id on Page {page['number']}: "
                        f"Panel {number}"
                    )
            else:
                seen_panels.add(key)
            if len(page["panels"]) >= MAX_PANELS_PER_PAGE:
                if strict:
                    raise ValueError(
                        f"Page {page['number']} has too many panels "
                        f"(max {MAX_PANELS_PER_PAGE})"
                    )
                continue
            if total_panels >= MAX_PANELS_TOTAL:
                if strict:
                    raise ValueError(
                        f"script has too many panels (max {MAX_PANELS_TOTAL})"
                    )
                break
            page["panels"].append({"number": number})
            total_panels += 1
    return pages


def validate_render_pages(pages):
    if not isinstance(pages, (list, tuple)):
        raise ValueError("pages data must be a list")
    if len(pages) > MAX_PAGES:
        raise ValueError(f"script has too many pages (max {MAX_PAGES})")
    seen_pages = set()
    total_panels = 0
    for page in pages:
        if not isinstance(page, dict):
            raise ValueError("page entry must be a map")
        number = page.get("number")
        if (
            isinstance(number, bool)
            or not isinstance(number, int)
            or not (1 <= number <= MAX_PAGE_NUMBER)
        ):
            raise ValueError(
                f"page number must be a whole number of 1 or more "
                f"(max {MAX_PAGE_NUMBER})"
            )
        if number in seen_pages:
            raise ValueError(f"duplicate page id: Page {number}")
        seen_pages.add(number)
        panels = page.get("panels")
        if not isinstance(panels, (list, tuple)):
            raise ValueError("page panels must be a list")
        if len(panels) > MAX_PANELS_PER_PAGE:
            raise ValueError(
                f"Page {number} has too many panels "
                f"(max {MAX_PANELS_PER_PAGE})"
            )
        seen_panels = set()
        for panel in panels:
            if not isinstance(panel, dict):
                raise ValueError("panel entry must be a map")
            panel_number = panel.get("number")
            if (
                isinstance(panel_number, bool)
                or not isinstance(panel_number, int)
                or not (1 <= panel_number <= MAX_PANEL_NUMBER)
            ):
                raise ValueError(
                    "panel number must be a whole number of 1 or more "
                    f"(max {MAX_PANEL_NUMBER})"
                )
            if panel_number in seen_panels:
                raise ValueError(
                    f"duplicate panel id on Page {number}: "
                    f"Panel {panel_number}"
                )
            seen_panels.add(panel_number)
            total_panels += 1
            if total_panels > MAX_PANELS_TOTAL:
                raise ValueError(
                    f"script has too many panels (max {MAX_PANELS_TOTAL})"
                )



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
    validate_layout_rules()
    validate_render_pages(pages)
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
    if len(raw) > MAX_ARG_CHARS:
        fail("issue argument is too long")
    if _has_control(raw):
        fail("issue argument contains control characters")
    raw = raw.strip()
    if not raw:
        fail("issue argument is empty")
    candidate = Path(raw)
    if candidate.is_absolute():
        fail("absolute paths are not allowed; give a path inside the repository")
    if ".." in raw.replace("\\", "/").split("/"):
        fail(
            f"issue path '{short_arg(raw)}' is outside the repository"
        )
    if candidate.suffix == ".md" or "/" in raw or "\\" in raw:
        label = (
            candidate.parent.name
            if candidate.name == "script.md"
            else candidate.stem
        )
        return label or "script", candidate
    match = re.fullmatch(r"(?:issue-)?([0-9]+)", raw)
    if not match:
        fail(f"issue number '{short_arg(raw)}' is not a whole number")
    digits = match.group(1)
    if len(digits) > MAX_NUMBER_DIGITS:
        fail(f"issue number '{short_arg(raw)}' is too long")
    number = int(digits)
    if number < 1:
        fail(
            f"issue number '{short_arg(raw)}' must be a whole number "
            "of 1 or more"
        )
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
    try:
        root_resolved = root.resolve()
    except (OSError, RuntimeError):
        return True
    candidate = path if path.is_absolute() else root_resolved / path
    current = candidate
    while True:
        try:
            if current.is_symlink():
                return True
        except OSError:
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


def display_path(root, path):
    try:
        root_resolved = root.resolve()
        raw = Path(path)
        candidate = raw if raw.is_absolute() else root_resolved / raw
        rel = candidate.resolve(strict=False).relative_to(root_resolved)
        return rel.as_posix() or "."
    except (OSError, RuntimeError, ValueError):
        name = Path(path).name
        return name or "output path"


def read_script_text(root, path):
    """Read a UTF-8 script inside the repo, or return one plain error line."""
    shown = path.as_posix()
    if has_symlink_component(root, path):
        return None, (
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    if not is_within(root, root / path if not path.is_absolute() else path):
        return None, f"{shown}: path is outside the repository"
    try:
        info = path.stat()
    except FileNotFoundError:
        return None, f"{shown} is not found"
    except OSError as exc:
        return None, f"{shown}: cannot read: {exc.strerror or 'cannot read'}"
    if not stat.S_ISREG(info.st_mode):
        return None, f"{shown}: not a regular file"
    if info.st_size == 0:
        return None, f"{shown}: file is empty"
    if info.st_size > MAX_TEXT_BYTES:
        return None, f"{shown}: file is too large ({info.st_size} bytes)"
    if (info.st_mode & 0o444) == 0:
        return None, f"{shown}: cannot read: permission denied"
    try:
        data = path.read_bytes()
    except OSError as exc:
        return None, f"{shown}: cannot read: {exc.strerror or 'cannot read'}"
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        return None, f"{shown}: not valid UTF-8: {exc}"


def check_output_path(root, output_path):
    raw = str(output_path)
    problem = argument_problem(raw)
    if problem:
        fail(problem)
    if not raw or not raw.strip():
        fail("output path is empty")
    shown = display_path(root, output_path)
    if has_symlink_component(root, output_path):
        fail(f"refusing to write through a symlink: {shown}")
    root_resolved = root.resolve()
    candidate = (
        output_path
        if output_path.is_absolute()
        else root_resolved / output_path
    )
    if not is_within(root, candidate):
        fail(f"refusing to write outside the repository: {shown}")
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
            fail(
                f"refusing to write inside protected path: {rel.as_posix()}"
            )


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
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            fail(problem)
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

    if args.sample and args.issue is not None:
        fail("use either --sample or an issue, not both")
    if not args.sample and args.issue is None:
        fail("give an issue or --sample")
    if args.output is not None and not args.output.strip():
        fail("output path is empty")

    root = Path(".")
    script_dir = root / "script"
    if args.sample:
        problems = validate_layout_text(Path("sample"), SAMPLE_SCRIPT)
        if problems:
            fail(problems[0])
        try:
            pages = parse_script_text(SAMPLE_SCRIPT, strict=True)
        except ValueError as exc:
            fail(str(exc))
        sample = True
        default_output = Path("build") / "layout-sample.html"
    else:
        label, script_path = issue_from_arg(args.issue)
        displayed = (
            script_path.as_posix()
            if not script_path.is_absolute()
            else script_path.name
        )
        if has_symlink_component(root, script_path):
            fail(
                f"{displayed}: path is a symlink; refusing to read "
                "outside the repository"
            )
        if not is_within(root, script_path):
            fail(f"{displayed}: path is outside the repository")
        issue_dir = script_dir / label
        if script_path.exists() and not script_path.is_file():
            fail(f"{displayed}: not a regular file")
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
                fail(f"{displayed} is not found")
        else:
            text, error = read_script_text(root, script_path)
            if error:
                fail(error)
            problems = validate_layout_text(script_path, text)
            if problems:
                fail(problems[0])
            try:
                pages = parse_script_text(text, strict=True)
            except ValueError as exc:
                fail(f"{displayed}: {exc}")
            sample = False
            default_output = Path("build") / f"layout-{label}.html"

    if args.output is not None:
        output_path = Path(args.output)
    else:
        output_path = default_output
    check_output_path(root, output_path)
    shown_output = display_path(root, output_path)
    try:
        sheet = render_sheet(pages, sample)
    except ValueError as exc:
        reason = " ".join(str(exc).splitlines())
        fail(reason[:300])
    try:
        write_output(output_path, sheet)
    except (OSError, ValueError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else ""
        if not reason:
            reason = str(exc) or "cannot write"
        reason = " ".join(reason.splitlines())
        try:
            reason = reason.replace(str(root.resolve()), ".")
        except OSError:
            pass
        fail(f"cannot write {shown_output}: {reason[:300]}")
    print(f"Built {shown_output}")


if __name__ == "__main__":
    main()
