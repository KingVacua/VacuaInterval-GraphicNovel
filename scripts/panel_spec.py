#!/usr/bin/env python3
"""Print panel pixel sizes, or build a Markdown and JSON layout sheet.

Usage:
  python scripts/panel_spec.py
  python scripts/panel_spec.py 1
  python scripts/panel_spec.py script/issue-01/script.md
  python scripts/panel_spec.py --sheet 1
  python scripts/panel_spec.py --sheet script/issue-01/script.md

Without --sheet, the sizes come from the page layout rules in
scripts/layout_sheet.py. Each panel image is a PNG or JPEG at the exact size
printed for its panel, and at least 1000 x 750 pixels. The output has panel
locations and sizes only; it never prints story text.

With --sheet, one issue folder under script/ is read and two files are written:
build/spec/<issue>.md and build/spec/<issue>.json. Shapes, the safe margin,
the words-per-panel budget and line limits come from spec/panel_rules.json.
The sheet never includes story text; taste calls say "owner decides".
"""
import argparse
import json
import math
import os

import re
import stat
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import layout_sheet  # noqa: E402
import safe_write  # noqa: E402

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
PAGE_LIKE_RE = re.compile(r"^##\s+Page(?![A-Za-z])")
PANEL_LIKE_RE = re.compile(r"^###\s+Panel(?![A-Za-z])")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")
TOP_FIELD_RE = re.compile(r"^([A-Za-z][^:]*):(.*)$")

ART_SCALE = 4
MIN_WIDTH_PX = 1000
MIN_HEIGHT_PX = 750
MAX_TEXT_BYTES = 8 * 1024 * 1024
MAX_NUMBER_DIGITS = 6
MAX_NUMBER_VALUE = 1_000_000
MAX_SHORT_VALUE = 200
MAX_LONG_VALUE = 1000
MAX_PAGE_NUMBER = layout_sheet.MAX_PAGE_NUMBER
MAX_PANEL_NUMBER = layout_sheet.MAX_PANEL_NUMBER
MAX_PAGES = layout_sheet.MAX_PAGES
MAX_PANELS_PER_PAGE = layout_sheet.MAX_PANELS_PER_PAGE
MAX_PANELS_TOTAL = layout_sheet.MAX_PANELS_TOTAL
MAX_LINE_CHARS = layout_sheet.MAX_LINE_CHARS
MAX_SCRIPT_LINES = layout_sheet.MAX_SCRIPT_LINES
MAX_TITLE_CHARS = layout_sheet.MAX_TITLE_CHARS
MAX_ARG_CHARS = layout_sheet.MAX_ARG_CHARS
MAX_IMAGE_SIDE = 10_000
PANEL_FIELD_LABELS = {
    "shot / framing",
    "shape",
    "action",
    "caption",
    "sfx",
    "art notes",
}
SPEC_FIELDS = ("index", "page", "panel", "width", "height")
RULES_PATH = Path("spec/panel_rules.json")
SHEET_DIR = Path("build/spec")
MAX_RULE_NUMBER = 10_000
MAX_SHAPE_RATIO = 10
MAX_SAFE_MARGIN = 1000


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def fail_all(messages):
    for message in messages:
        print(f"Error: {message}")
    sys.exit(1)


class PlainArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        fail(message)


def is_within(root, path):
    try:
        root_res = Path(root).resolve(strict=False)
        path_res = Path(path).resolve(strict=False)
    except (OSError, RuntimeError):
        return False
    return path_res == root_res or root_res in path_res.parents


def has_symlink_component(root, path):
    path = Path(path)
    if path.is_absolute():
        current = Path(path.anchor)
        for part in path.parts[1:]:
            current = current / part
            try:
                if current.is_symlink():
                    return True
            except OSError:
                return True
        return False
    current = Path(root)
    for part in path.parts:
        if part in ("", "."):
            continue
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
    return False


def is_unreadable_dir(path):
    try:
        info = Path(path).stat()
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and (
        (info.st_mode & 0o444) == 0 or (info.st_mode & 0o111) == 0
    )


def first_unreadable_parent(root, path):
    path = Path(path)
    if path.is_absolute():
        return None
    current = Path(root)
    for part in path.parts[:-1]:
        if part in ("", "."):
            continue
        current = current / part
        if is_unreadable_dir(current):
            return current
    return None

def safe_read_text(root, path, label=""):
    """Read a UTF-8 text file inside root, or return one plain error line."""
    shown = path.as_posix()
    prefix = f"{shown}: {label}" if label else shown
    if has_symlink_component(root, path):
        return None, f"{prefix}: path is a symlink; refusing to read outside the repo"
    if not is_within(root, path):
        return None, f"{prefix}: path is outside the repo"
    bad_parent = first_unreadable_parent(root, path)
    if bad_parent is not None:
        return None, (
            f"{bad_parent.as_posix()}: cannot read folder: permission denied"
        )
    try:
        info = path.stat()
    except FileNotFoundError:
        return None, f"{prefix} is not found"
    except OSError as exc:
        reason = exc.strerror or "cannot read"
        return None, f"{prefix}: cannot read: {reason}"
    if not stat.S_ISREG(info.st_mode):
        return None, f"{prefix}: not a regular file"
    if info.st_size == 0:
        return None, f"{prefix}: file is empty"
    if info.st_size > MAX_TEXT_BYTES:
        return None, f"{prefix}: file is too large ({info.st_size} bytes)"
    if (info.st_mode & 0o444) == 0:
        return None, f"{prefix}: cannot read: permission denied"
    try:
        data = path.read_bytes()
    except OSError as exc:
        reason = exc.strerror or "cannot read"
        return None, f"{prefix}: cannot read: {reason}"
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        return None, f"{prefix}: not valid UTF-8: {exc}"


def _has_control(value):
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def _has_non_ascii(value):
    return any(ord(char) > 126 for char in value)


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


NEW_ISSUE_HEADINGS = (
    "## Logline",
    "## Pages",
    "## Panel beats",
    "## Lettering notes",
    "## Continuity",
)


def is_new_issue_blank(text):
    """Return True for the empty five-heading new-issue template only."""
    if text.startswith("# Issue") or "## Logline" not in text:
        return False
    headings = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("#"):
            return False
        headings.append(stripped)
    return headings == list(NEW_ISSUE_HEADINGS)


def validate_script_text(path, text, check_page_count=False):
    """Return plain messages for malformed script headings and spec fields."""
    shown = path.as_posix()
    errors = []
    lines = text.splitlines()
    if len(lines) > MAX_SCRIPT_LINES:
        return [
            f"{shown}: script has too many lines ({len(lines)}; "
            f"max {MAX_SCRIPT_LINES})"
        ]
    if is_new_issue_blank(text):
        return []
    title_line = next(
        (line for line in lines if re.match(r"^#\s+Issue\b", line)),
        None,
    )
    if title_line is None:
        errors.append(
            f"{shown}: line 1: Title field is missing: expected '# Issue NN: Title'"
        )
    elif (
        len(title_line) <= MAX_LINE_CHARS
        and len(title_line) > MAX_TITLE_CHARS
    ):
        errors.append(
            f"{shown}: Title field is too long ({len(title_line)} "
            f"characters; max {MAX_TITLE_CHARS})"
        )

    page = None
    panel = None
    in_panel = False
    in_top = True
    seen_panels = set()
    seen_top = set()
    seen_pages = set()
    seen_page_heading = False
    total_pages = 0
    total_panels = 0
    page_panel_count = 0
    page_count_value = None
    page_count_line = None

    for line_no, line in enumerate(lines, start=1):
        if len(line) > MAX_LINE_CHARS:
            errors.append(
                f"{shown}: line {line_no}: line is too long "
                f"({len(line)} characters; max {MAX_LINE_CHARS})"
            )
            continue
        if line.startswith("#"):
            if line.startswith("## ") or line.startswith("### "):
                in_top = False
            if PAGE_LIKE_RE.match(line):
                panel = None
                in_panel = False
                seen_page_heading = True
                page = None
                match = PAGE_RE.match(line)
                if not match:
                    errors.append(
                        f"{shown}: line {line_no}: Page field is malformed; "
                        "expected '## Page N' with a whole number of 1 or more"
                    )
                    continue
                number, problem = _parse_id(
                    match.group(1), MAX_PAGE_NUMBER
                )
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
                in_panel = False
                match = PANEL_RE.match(line)
                if not match:
                    errors.append(
                        f"{shown}: line {line_no}: Panel field is malformed; "
                        "expected '### Panel N' with a whole number of 1 or more"
                    )
                    panel = None
                    continue
                number, problem = _parse_id(
                    match.group(1), MAX_PANEL_NUMBER
                )
                if problem:
                    errors.append(
                        f"{shown}: line {line_no}: Panel field {problem}"
                    )
                    panel = None
                    continue
                if page is None:
                    if not seen_page_heading:
                        errors.append(
                            f"{shown}: line {line_no}: Panel field appears "
                            "before any Page"
                        )
                    panel = None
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
                    panel = None
                    break
                if total_panels > MAX_PANELS_TOTAL:
                    errors.append(
                        f"{shown}: line {line_no}: script has too many panels "
                        f"(max {MAX_PANELS_TOTAL})"
                    )
                    panel = None
                    break
                panel = number
                in_panel = True
                continue
            panel = None
            in_panel = False
            continue

        if in_top:
            match = TOP_FIELD_RE.match(line)
            if match:
                raw_label = match.group(1).strip()
                label = raw_label.lower()
                value = match.group(2).strip()
                if _has_control(raw_label) or _has_non_ascii(raw_label):
                    errors.append(
                        f"{shown}: line {line_no}: field name {raw_label!r} "
                        "contains unsupported characters"
                    )
                    continue
                if label == "status":
                    if raw_label != "Status" and raw_label not in seen_top:
                        pass
                    if raw_label in seen_top:
                        errors.append(
                            f"{shown}: line {line_no}: Status field is duplicated"
                        )
                    seen_top.add(raw_label)
                    if not value:
                        errors.append(
                            f"{shown}: line {line_no}: Status field is empty"
                        )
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
                elif label == "page count":
                    seen_top.add(raw_label)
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
                                f"{shown}: line {line_no}: Page count field is "
                                f"too large (max {MAX_PAGES})"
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
                        elif value.lower() in (
                            "null",
                            "true",
                            "false",
                        ) or value.startswith(("[", "{")):
                            errors.append(
                                f"{shown}: line {line_no}: Game tie-in field must be text"
                            )
                else:
                    errors.append(
                        f"{shown}: line {line_no}: unknown field '{raw_label}'"
                    )
            continue

        if in_panel and panel is not None:
            field_match = FIELD_RE.match(line)
            if not field_match:
                continue
            raw_label = field_match.group(1).strip()
            value = field_match.group(2).strip()
            if not raw_label or _has_control(raw_label) or _has_non_ascii(raw_label):
                errors.append(
                    f"{shown}: line {line_no}: Panel field {raw_label!r} "
                    "contains unsupported characters"
                )
                continue
            lowered = raw_label.lower()
            if lowered not in PANEL_FIELD_LABELS and not lowered.startswith(
                "dialogue"
            ):
                errors.append(
                    f"{shown}: line {line_no}: unknown panel field '{raw_label}'"
                )
                continue
            if _has_control(value):
                errors.append(
                    f"{shown}: line {line_no}: {raw_label} field contains "
                    "control characters"
                )
                continue
            limit = (
                MAX_SHORT_VALUE
                if lowered == "caption"
                or lowered.startswith("dialogue")
                or lowered == "sfx"
                or lowered == "shape"
                else MAX_LONG_VALUE
            )
            if len(value) > limit:
                errors.append(
                    f"{shown}: line {line_no}: {raw_label} field is too long "
                    f"({len(value)} characters; max {limit})"
                )

    if (
        check_page_count
        and page_count_value is not None
        and page_count_value != total_pages
    ):
        errors.append(
            f"{shown}: line {page_count_line}: Page count field says "
            f"{page_count_value}, but script has {total_pages} page(s)"
        )
    return errors


def validate_spec_entry(entry):
    if not isinstance(entry, dict):
        return ["spec entry must be a map"]
    limits = {
        "index": (1, MAX_PANELS_TOTAL),
        "page": (1, MAX_PAGE_NUMBER),
        "panel": (1, MAX_PANEL_NUMBER),
        "width": (MIN_WIDTH_PX, MAX_IMAGE_SIDE),
        "height": (MIN_HEIGHT_PX, MAX_IMAGE_SIDE),
    }
    errors = []
    for field in SPEC_FIELDS:
        if field not in entry:
            errors.append(f"{field} field is missing")
            continue
        value = entry[field]
        minimum, maximum = limits[field]
        if isinstance(value, bool) or not isinstance(value, int):
            errors.append(f"{field} field must be a whole number")
        elif value < minimum:
            if minimum == 1:
                errors.append(f"{field} field must be 1 or more")
            else:
                errors.append(
                    f"{field} field must be {minimum} or more"
                )
        elif value > maximum:
            errors.append(
                f"{field} field is too large (max {maximum})"
            )
    for field in sorted(set(entry) - set(SPEC_FIELDS), key=str):
        errors.append(f"{field} field is unknown")
    return errors


def parse_script_text(text, strict=False):
    """Return pages with panel numbers in reading order."""
    pages = []
    page = None
    seen_pages = set()
    seen_panels = set()
    total_panels = 0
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
            page["panels"].append(number)
            total_panels += 1
    return pages


def panel_pixel_size(panel_count):
    """Return (width, height) in image pixels for one panel on a page."""
    if (
        isinstance(panel_count, bool)
        or not isinstance(panel_count, int)
        or panel_count < 1
    ):
        raise ValueError(
            "panel_count field must be a whole number of 1 or more"
        )
    if panel_count > MAX_PANELS_PER_PAGE:
        raise ValueError(
            f"panel_count field must be {MAX_PANELS_PER_PAGE} or less"
        )
    layout_sheet.validate_layout_rules()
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
    if (
        width < MIN_WIDTH_PX
        or height < MIN_HEIGHT_PX
        or width > MAX_IMAGE_SIDE
        or height > MAX_IMAGE_SIDE
    ):
        raise ValueError(
            "layout rules produce an invalid panel image size"
        )
    return width, height


def issue_panels_text(text):
    """Return one spec entry for each scripted panel in reading order."""
    pages = parse_script_text(text, strict=True)
    entries = []
    index = 0
    for page in pages:
        if not page["panels"]:
            continue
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


def issue_panels(path):
    """Return one spec entry for each scripted panel in reading order."""
    path = Path(path)
    try:
        if has_symlink_component(Path("."), path):
            return []
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    try:
        return issue_panels_text(text)
    except ValueError:
        return []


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
        fail(f"issue path '{short_arg(raw)}' is outside the repository")
    if candidate.suffix == ".md" or "/" in raw or "\\" in raw:
        if candidate.name == "script.md":
            label = candidate.parent.name
        else:
            label = candidate.stem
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
    text, error = safe_read_text(root, script_path)
    if error:
        fail(error)
    problems = validate_script_text(
        script_path, text, check_page_count=True
    )
    if not problems:
        try:
            entries = issue_panels_text(text)
        except ValueError as exc:
            fail(f"{script_path.as_posix()}: {exc}")
        for entry in entries:
            for problem in validate_spec_entry(entry):
                problems.append(f"{script_path.as_posix()}: {problem}")
        if not entries:
            problems.append(
                f"{script_path.as_posix()} has no scripted panels"
            )
    if problems:
        fail_all(problems)
    return entries


def _is_number(value):
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _json_no_duplicates(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate key {key!r}")
        data[key] = value
    return data


def _short_json_value(value, limit=60):
    try:
        text = json.dumps(value)
    except (TypeError, ValueError):
        text = str(value)
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in text
    )
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def _rule_note(value, include_values):
    if not include_values:
        return ""
    return f" (got {_short_json_value(value)})"


def validate_panel_rules(data, include_values=False):
    if not isinstance(data, dict):
        return [
            "rules must be a JSON object"
            f"{_rule_note(data, include_values)}"
        ]
    errors = []
    shapes = data.get("allowed_shapes")
    if not isinstance(shapes, dict) or not shapes:
        errors.append(
            "allowed_shapes must be a non-empty object"
            f"{_rule_note(shapes, include_values)}"
        )
        shapes = None
    else:
        seen = set()
        for name, spec in shapes.items():
            if not isinstance(name, str) or not name.strip():
                errors.append(
                    "allowed_shapes names must be non-empty text"
                    f"{_rule_note(name, include_values)}"
                )
                continue
            if _has_control(name) or _has_non_ascii(name):
                errors.append(
                    f"shape name {short_arg(name)!r} contains unsupported characters"
                )
                continue
            lowered = name.lower()
            if lowered in seen:
                errors.append(f"shape name {name!r} is duplicated")
            seen.add(lowered)
            if not isinstance(spec, dict):
                errors.append(
                    f"shape {name!r} must be an object"
                    f"{_rule_note(spec, include_values)}"
                )
                continue
            for field in ("width_ratio", "height_ratio"):
                value = spec.get(field)
                if not _is_number(value):
                    errors.append(
                        f"shape {name!r} {field} must be a number"
                        f"{_rule_note(value, include_values)}"
                    )
                elif value <= 0 or value > MAX_SHAPE_RATIO:
                    errors.append(
                        f"shape {name!r} {field} is out of range "
                        f"(min greater than 0, max {MAX_SHAPE_RATIO})"
                        f"{_rule_note(value, include_values)}"
                    )
    limits = data.get("line_limits")
    if not isinstance(limits, dict):
        errors.append(
            f"line_limits must be an object"
            f"{_rule_note(limits, include_values)}"
        )
    else:
        for field in ("characters_per_line", "lines"):
            value = limits.get(field)
            if isinstance(value, bool) or not isinstance(value, int):
                errors.append(
                    f"line_limits {field} must be a whole number"
                    f"{_rule_note(value, include_values)}"
                )
            elif value < 1 or value > MAX_RULE_NUMBER:
                errors.append(
                    f"line_limits {field} is out of range "
                    f"(min 1, max {MAX_RULE_NUMBER})"
                    f"{_rule_note(value, include_values)}"
                )
    budget = data.get("words_per_panel_budget")
    if isinstance(budget, bool) or not isinstance(budget, int):
        errors.append(
            "words_per_panel_budget must be a whole number"
            f"{_rule_note(budget, include_values)}"
        )
    elif budget < 0 or budget > MAX_RULE_NUMBER:
        errors.append(
            "words_per_panel_budget is out of range "
            f"(min 0, max {MAX_RULE_NUMBER})"
            f"{_rule_note(budget, include_values)}"
        )
    margin = data.get("safe_margin")
    if not isinstance(margin, dict):
        errors.append(
            f"safe_margin must be an object"
            f"{_rule_note(margin, include_values)}"
        )
    else:
        value = margin.get("value")
        if not _is_number(value):
            errors.append(
                "safe_margin value must be a number"
                f"{_rule_note(value, include_values)}"
            )
        elif value < 0 or value > MAX_SAFE_MARGIN:
            errors.append(
                "safe_margin value is out of range "
                f"(min 0, max {MAX_SAFE_MARGIN})"
                f"{_rule_note(value, include_values)}"
            )
        unit = margin.get("unit")
        if not isinstance(unit, str) or not unit.strip():
            errors.append(
                "safe_margin unit must be non-empty text"
                f"{_rule_note(unit, include_values)}"
            )
        elif _has_control(unit) or _has_non_ascii(unit):
            errors.append(
                "safe_margin unit contains unsupported characters"
                f"{_rule_note(unit, include_values)}"
            )
    defaults = data.get("default_shape_by_panel_count")
    if not isinstance(defaults, dict) or not defaults:
        errors.append(
            "default_shape_by_panel_count must be a non-empty object"
            f"{_rule_note(defaults, include_values)}"
        )
    else:
        for key, value in defaults.items():
            if not isinstance(key, str) or not key.strip():
                errors.append(
                    "default_shape_by_panel_count keys must be non-empty text"
                    f"{_rule_note(key, include_values)}"
                )
                continue
            if not isinstance(value, str) or not value.strip():
                errors.append(
                    "default_shape_by_panel_count values must be shape names"
                    f"{_rule_note(value, include_values)}"
                )
            elif shapes is not None and value.lower() not in {
                name.lower() for name in shapes
            }:
                errors.append(
                    f"default shape {value!r} is not in allowed_shapes"
                )
    return errors


def load_panel_rules(root):
    rules_path = root / RULES_PATH
    if has_symlink_component(root, rules_path):
        fail(
            "spec/panel_rules.json: path is a symlink; "
            "refusing to read outside the repo"
        )
    text, error = safe_read_text(root, rules_path)
    if error:
        fail(error)
    try:
        data = json.loads(text, object_pairs_hook=_json_no_duplicates)
    except ValueError as exc:
        fail(f"spec/panel_rules.json: invalid JSON: {exc}")
    problems = validate_panel_rules(data)
    if problems:
        fail("spec/panel_rules.json: " + "; ".join(problems))
    return data


def _lookup_shape(rules, raw):
    wanted = " ".join(str(raw).strip().split()).lower()
    for name in rules["allowed_shapes"]:
        if name.lower() == wanted:
            return name
    return None


def _default_shape(rules, panel_count):
    mapping = rules["default_shape_by_panel_count"]
    value = mapping.get(str(panel_count), mapping.get("many"))
    if value is None:
        fail(
            "spec/panel_rules.json: default_shape_by_panel_count has no "
            f"shape for {panel_count} panels"
        )
    shape = _lookup_shape(rules, value)
    if shape is None:
        fail(
            f"spec/panel_rules.json: default shape {short_arg(value)!r} "
            "is not in allowed_shapes"
        )
    return shape


def shape_lettering_box(rules, shape):
    shape_spec = rules["allowed_shapes"][shape]
    limits = rules["line_limits"]
    characters = max(
        1,
        int(round(limits["characters_per_line"] * shape_spec["width_ratio"])),
    )
    lines = max(
        1,
        int(round(limits["lines"] * shape_spec["height_ratio"])),
    )
    return characters, lines


def _format_rule_number(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def safe_margin_text(rules):
    margin = rules["safe_margin"]
    value = margin["value"]
    unit = margin["unit"]
    text = f"{_format_rule_number(value)} {unit} on each side"
    if unit == "rem":
        px = round(value * layout_sheet.ROOT_FONT_PX, 2)
        text += f" ({_format_rule_number(px)} px)"
    return text


def sheet_target_from_arg(root, raw):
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
        fail(f"issue path '{short_arg(raw)}' is outside the repository")
    if candidate.suffix == ".md" or "/" in raw or "\\" in raw:
        if candidate.name == "script.md":
            folder = candidate.parent
        elif candidate.suffix == ".md":
            fail(
                f"issue path '{short_arg(raw)}' must be a folder under "
                "script/ or end in script.md"
            )
        else:
            folder = candidate
        if folder.parent.as_posix() != "script" or not folder.name:
            fail(
                f"issue path '{short_arg(raw)}' is not an issue folder "
                "under script/"
            )
        label = folder.name
    else:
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
        folder = Path("script") / label
    if _has_control(label) or _has_non_ascii(label):
        fail("issue folder name contains unsupported characters")
    if not is_within(root, root / folder):
        fail(f"issue path '{short_arg(raw)}' is outside the repository")
    return label, folder, folder / "script.md"


def sheet_structure_problem(script_path, text):
    shown = script_path.as_posix()
    pages = []
    current = None
    for line in text.splitlines():
        if len(line) > MAX_LINE_CHARS:
            continue
        if PAGE_LIKE_RE.match(line):
            current = None
            match = PAGE_RE.match(line)
            if match:
                number, problem = _parse_id(
                    match.group(1), MAX_PAGE_NUMBER
                )
                if not problem:
                    current = {"number": number, "panels": 0}
                    pages.append(current)
            continue
        if PANEL_LIKE_RE.match(line):
            if re.match(r"^###\s+Panel\s*:?\s*$", line):
                if current is None:
                    return f"{shown}: a panel has no id"
                return (
                    f"{shown}: Page {current['number']} has a panel with no id"
                )
            match = PANEL_RE.match(line)
            if match and current is not None:
                _, problem = _parse_id(
                    match.group(1), MAX_PANEL_NUMBER
                )
                if not problem:
                    current["panels"] += 1
    if not pages:
        return f"{shown}: script has no pages or panels"
    for page in pages:
        if page["panels"] == 0:
            return f"{shown}: Page {page['number']} has no panels"
    return None


def parse_sheet_pages(text, rules, script_path):
    pages = []
    current_page = None
    current_panel = None
    index = 0
    for line in text.splitlines():
        if len(line) > MAX_LINE_CHARS:
            continue
        page_match = PAGE_RE.match(line)
        if page_match:
            number, _ = _parse_id(page_match.group(1), MAX_PAGE_NUMBER)
            current_page = {"number": number, "panels": []}
            pages.append(current_page)
            current_panel = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            number, _ = _parse_id(panel_match.group(1), MAX_PANEL_NUMBER)
            index += 1
            current_panel = {
                "number": number,
                "index": index,
                "shape": None,
                "dialogue": [],
            }
            if current_page is not None:
                current_page["panels"].append(current_panel)
            continue
        if line.startswith("#"):
            current_panel = None
            if line.startswith("## "):
                current_page = None
            continue
        if current_panel is None:
            continue
        field_match = FIELD_RE.match(line)
        if not field_match:
            continue
        lowered = field_match.group(1).strip().lower()
        value = field_match.group(2).strip()
        if lowered == "shape":
            if value:
                current_panel["shape"] = value
        elif lowered.startswith("dialogue") and value:
            current_panel["dialogue"].append(value)
    return pages


def build_sheet_data(label, script_path, rules, pages):
    budget = rules["words_per_panel_budget"]
    limits = rules["line_limits"]
    sheet_pages = []
    warnings = []
    for page in pages:
        default_shape = _default_shape(rules, len(page["panels"]))
        sheet_panels = []
        for panel in page["panels"]:
            raw_shape = panel["shape"]
            if raw_shape:
                shape = _lookup_shape(rules, raw_shape)
                if shape is None:
                    fail(
                        f"{script_path.as_posix()}: Page {page['number']} "
                        f"Panel {panel['number']}: shape "
                        f"'{short_arg(raw_shape)}' is not in "
                        "spec/panel_rules.json"
                    )
            else:
                shape = default_shape
            characters_per_line, lines = shape_lettering_box(rules, shape)
            panel_id = f"p{panel['index']:02d}"
            dialogue = " ".join(panel["dialogue"])
            words = len(dialogue.split()) if dialogue else 0
            characters = len(dialogue)
            capacity = characters_per_line * lines
            word_over = max(0, words - budget)
            character_over = max(0, characters - capacity)
            reasons = []
            if word_over:
                reasons.append(
                    f"dialogue has {words} words, {word_over} over the "
                    f"{budget}-word budget"
                )
            if character_over:
                reasons.append(
                    f"dialogue has {characters} characters, {character_over} "
                    f"over the {characters_per_line} x {lines} lettering box"
                )
            message = "; ".join(reasons) if reasons else None
            sheet_panel = {
                "panel": panel["number"],
                "id": panel_id,
                "shape": shape,
                "characters_per_line": characters_per_line,
                "lines": lines,
                "dialogue_words": words,
                "word_budget": budget,
                "dialogue_over_budget": word_over,
                "dialogue_characters": characters,
                "lettering_box_characters": capacity,
                "dialogue_over_box": character_over,
                "warning": message,
            }
            sheet_panels.append(sheet_panel)
            if message:
                warning = {
                    "page": page["number"],
                    "panel": panel["number"],
                    "id": panel_id,
                    "shape": shape,
                    "message": message,
                    "dialogue_words": words,
                    "word_budget": budget,
                    "word_overage": word_over,
                    "dialogue_characters": characters,
                    "box_capacity_characters": capacity,
                    "character_overage": character_over,
                }
                warnings.append(warning)
        sheet_pages.append({"page": page["number"], "panels": sheet_panels})
    shapes = {}
    for name in rules["allowed_shapes"]:
        chars, lines = shape_lettering_box(rules, name)
        shapes[name] = {"characters_per_line": chars, "lines": lines}
    return {
        "issue": label,
        "source": script_path.as_posix(),
        "rules": RULES_PATH.as_posix(),
        "safe_margin": {
            "value": rules["safe_margin"]["value"],
            "unit": rules["safe_margin"]["unit"],
            "text": safe_margin_text(rules),
        },
        "words_per_panel_budget": budget,
        "line_limits": {
            "characters_per_line": limits["characters_per_line"],
            "lines": limits["lines"],
        },
        "shapes": shapes,
        "owner_decides": [
            "art direction",
            "staging",
            "line weights",
            "dialogue wording",
        ],
        "pages": sheet_pages,
        "warnings": warnings,
    }


def render_sheet_markdown(data):
    lines = [
        f"# Layout sheet: {data['issue']}",
        "",
        f"Source: `{data['source']}`",
        f"Rules: `{data['rules']}`",
        f"Safe margin: {data['safe_margin']['text']}",
        f"Words per panel budget: {data['words_per_panel_budget']} words",
        "Line limits: "
        f"{data['line_limits']['characters_per_line']} characters per line, "
        f"{data['line_limits']['lines']} lines (full-width base; shape "
        "ratios apply)",
        f"Warnings: {len(data['warnings'])}",
        "Art direction, staging, line weights, and dialogue wording: "
        "owner decides.",
        "",
    ]
    for page in data["pages"]:
        lines.extend(
            [
                f"## Page {page['page']}",
                "",
                f"Safe margin: {data['safe_margin']['text']}.",
                "",
                "Panels in reading order:",
                "",
            ]
        )
        for panel in page["panels"]:
            lines.extend(
                [
                    f"### Panel {panel['panel']} (panel {panel['id']}) — "
                    f"shape: {panel['shape']}",
                    "",
                    "- Lettering box: "
                    f"{panel['characters_per_line']} characters per line, "
                    f"{panel['lines']} lines",
                ]
            )
            dialogue_line = f"- Dialogue: {panel['dialogue_words']} words"
            if panel["dialogue_over_budget"]:
                dialogue_line += (
                    f" ({panel['dialogue_over_budget']} over the "
                    f"{panel['word_budget']}-word budget)"
                )
            else:
                dialogue_line += (
                    f" (within the {panel['word_budget']}-word budget)"
                )
            lines.append(dialogue_line)
            if panel["warning"]:
                lines.append(
                    f"- Note: Page {page['page']} Panel {panel['panel']} "
                    f"(panel {panel['id']}): dialogue may be too long for "
                    f"this panel: {panel['warning']}."
                )
            lines.append("")
    if not data["pages"]:
        lines.extend(["No pages.", ""])
    return "\n".join(lines).rstrip() + "\n"


def write_sheet_outputs(root, outputs):
    for path, _ in outputs:
        shown = path.as_posix()
        if has_symlink_component(root, path):
            fail(
                f"{path.as_posix()}: path is a symlink; refusing to write "
                "outside the repo"
            )
        if not is_within(root, root / path):
            fail(f"{path.as_posix()}: path is outside the repository")
        target = root / path
        if target.exists():
            if not target.is_file():
                fail(f"cannot write {shown}: path is not a regular file")
            try:
                mode = target.stat().st_mode
            except OSError as exc:
                fail(f"cannot write {shown}: {exc.strerror or 'cannot stat'}")
            if (mode & 0o222) == 0:
                fail(f"cannot write {shown}: file is read-only")
        parent = target.parent
        if parent.exists():
            if not parent.is_dir():
                fail(
                    f"cannot write {shown}: parent path is not a folder"
                )
            try:
                mode = parent.stat().st_mode
            except OSError as exc:
                fail(f"cannot write {shown}: {exc.strerror or 'cannot stat'}")
            if (mode & 0o222) == 0:
                fail(f"cannot write {shown}: folder is read-only")
    staged = []
    try:
        for path, text in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            item = safe_write.stage_text(
                root, path, text, newline="\n", mode=0o644, preserve_mode=False
            )
            staged.append((item, path))
        for index, (item, _path) in enumerate(staged):
            item.commit()
            staged[index] = (None, _path)
    except OSError as exc:
        for item, _path in staged:
            if item is not None:
                item.discard()
        fail(
            "build/spec: cannot write layout sheet: "
            f"{safe_write.reason_of(exc)}"
        )


def sheet_for(root, label, folder, script_path):
    if has_symlink_component(root, folder):
        fail(
            f"{folder.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not folder.exists():
        fail(f"{folder.as_posix()}: issue folder is not found")
    if not folder.is_dir():
        fail(f"{folder.as_posix()}: issue folder is not a directory")
    if is_unreadable_dir(folder):
        fail(f"{folder.as_posix()}: cannot read folder: permission denied")
    try:
        entries = [
            path for path in folder.iterdir() if path.name != ".gitkeep"
        ]
    except OSError as exc:
        fail(
            f"{folder.as_posix()}: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        )
    if not entries:
        fail(f"{folder.as_posix()}: issue folder is empty")
    text, error = safe_read_text(root, script_path)
    if error:
        fail(error)
    structure_problem = sheet_structure_problem(script_path, text)
    if structure_problem:
        fail(structure_problem)
    problems = validate_script_text(
        script_path, text, check_page_count=True
    )
    if problems:
        fail(problems[0])
    rules = load_panel_rules(root)
    pages = parse_sheet_pages(text, rules, script_path)
    data = build_sheet_data(label, script_path, rules, pages)
    markdown = render_sheet_markdown(data)
    json_text = json.dumps(data, indent=2, ensure_ascii=True) + "\n"
    md_path = SHEET_DIR / f"{label}.md"
    json_path = SHEET_DIR / f"{label}.json"
    write_sheet_outputs(
        root,
        [(md_path, markdown), (json_path, json_text)],
    )
    for warning in data["warnings"]:
        print(
            f"Warning: Page {warning['page']} Panel {warning['panel']} "
            f"(panel {warning['id']}): dialogue may be too long for this "
            f"panel: {warning['message']}."
        )
    print(f"Wrote {md_path.as_posix()} and {json_path.as_posix()}")


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            fail(problem)
    parser = PlainArgumentParser(description=__doc__, add_help=False)
    parser.add_argument(
        "--sheet",
        action="store_true",
        help="write build/spec/<issue>.md and .json layout sheets",
    )
    parser.add_argument(
        "issue",
        nargs="?",
        help="issue number (for example 1) or path to script.md",
    )
    if argv in (["-h"], ["--help"]):
        parser.print_help()
        return
    args = parser.parse_args(argv)

    root = Path(".")
    if args.sheet:
        if args.issue is None:
            fail("--sheet needs an issue number or folder under script/")
        label, folder, script_path = sheet_target_from_arg(root, args.issue)
        sheet_for(root, label, folder, script_path)
        return
    script_dir = root / "script"
    if has_symlink_component(root, script_dir):
        fail("script: folder is a symlink; refusing to read outside the repo")
    if not script_dir.is_dir():
        fail("script/: folder is missing")
    if is_unreadable_dir(script_dir):
        fail("script/: cannot read folder: permission denied")

    if args.issue is not None:
        label, script_path = issue_from_arg(args.issue)
        entries = spec_for(root, label, script_path)
        print_spec(label, entries)
        return

    targets = []
    try:
        children = sorted(script_dir.iterdir())
    except OSError as exc:
        fail(f"script/: cannot read: {exc.strerror or exc}")
    for issue_dir in children:
        if issue_dir.is_symlink():
            fail(
                f"{issue_dir.as_posix()}: path is a symlink; "
                "refusing to read outside the repo"
            )
        if not issue_dir.is_dir():
            continue
        if not issue_dir.name.startswith("issue-"):
            continue
        if is_unreadable_dir(issue_dir):
            fail(f"{issue_dir.as_posix()}: cannot read folder: permission denied")
        try:
            entries = [
                p for p in issue_dir.iterdir() if p.name != ".gitkeep"
            ]
        except OSError as exc:
            fail(
                f"{issue_dir.as_posix()}: cannot read folder: "
                f"{exc.strerror or exc}"
            )
        if not entries:
            continue
        script_path = issue_dir / "script.md"
        if not script_path.is_file() and not script_path.is_symlink():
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
