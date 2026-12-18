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
import stat
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import layout_sheet  # noqa: E402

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
PANEL_FIELD_LABELS = {
    "shot / framing",
    "action",
    "caption",
    "sfx",
    "art notes",
}
SPEC_FIELDS = ("index", "page", "panel", "width", "height")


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


def validate_script_text(path, text):
    """Return plain messages for malformed script headings and spec fields."""
    shown = path.as_posix()
    errors = []
    lines = text.splitlines()
    if not any(re.match(r"^#\s+Issue\b", line) for line in lines):
        errors.append(
            f"{shown}: line 1: Title field is missing: expected '# Issue NN: Title'"
        )

    page = None
    panel = None
    in_panel = False
    in_top = True
    seen_panels = set()
    seen_top = set()

    for line_no, line in enumerate(lines, start=1):
        if line.startswith("#"):
            if line.startswith("## ") or line.startswith("### "):
                in_top = False
            if PAGE_LIKE_RE.match(line):
                panel = None
                in_panel = False
                match = PAGE_RE.match(line)
                if not match:
                    errors.append(
                        f"{shown}: line {line_no}: Page field is malformed; "
                        "expected '## Page N' with a whole number of 1 or more"
                    )
                    page = None
                    continue
                digits = match.group(1)
                if len(digits) > MAX_NUMBER_DIGITS:
                    errors.append(
                        f"{shown}: line {line_no}: Page field value is too long"
                    )
                    page = None
                    continue
                number = int(digits)
                if number < 1:
                    errors.append(
                        f"{shown}: line {line_no}: Page field must be 1 or more"
                    )
                    page = None
                    continue
                page = number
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
                digits = match.group(1)
                if len(digits) > MAX_NUMBER_DIGITS:
                    errors.append(
                        f"{shown}: line {line_no}: Panel field value is too long"
                    )
                    panel = None
                    continue
                number = int(digits)
                if number < 1:
                    errors.append(
                        f"{shown}: line {line_no}: Panel field must be 1 or more"
                    )
                    panel = None
                    continue
                if page is None:
                    errors.append(
                        f"{shown}: line {line_no}: Panel field appears before any Page"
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
                else MAX_LONG_VALUE
            )
            if len(value) > limit:
                errors.append(
                    f"{shown}: line {line_no}: {raw_label} field is too long "
                    f"({len(value)} characters; max {limit})"
                )

    return errors


def validate_spec_entry(entry):
    if not isinstance(entry, dict):
        return ["spec entry must be a map"]
    errors = []
    for field in SPEC_FIELDS:
        if field not in entry:
            errors.append(f"{field} field is missing")
            continue
        value = entry[field]
        if isinstance(value, bool) or not isinstance(value, int):
            errors.append(f"{field} field must be a whole number")
        elif value < 1:
            errors.append(f"{field} field must be 1 or more")
        elif value > MAX_NUMBER_VALUE:
            errors.append(f"{field} field is too large")
    for field in sorted(set(entry) - set(SPEC_FIELDS), key=str):
        errors.append(f"{field} field is unknown")
    return errors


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
    if (
        isinstance(panel_count, bool)
        or not isinstance(panel_count, int)
        or panel_count < 1
    ):
        raise ValueError(
            "panel_count field must be a whole number of 1 or more"
        )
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


def issue_panels_text(text):
    """Return one spec entry for each scripted panel in reading order."""
    pages = parse_script_text(text)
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
    raw = raw.strip()
    candidate = Path(raw)
    if candidate.suffix == ".md" or "/" in raw or "\\" in raw:
        if candidate.name == "script.md":
            label = candidate.parent.name
        else:
            label = candidate.stem
        return label, candidate
    match = re.fullmatch(r"(?:issue-)?([0-9]+)", raw)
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
    text, error = safe_read_text(root, script_path)
    if error:
        fail(error)
    problems = validate_script_text(script_path, text)
    if not problems:
        entries = issue_panels_text(text)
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


def main():
    argv = sys.argv[1:]
    parser = PlainArgumentParser(description=__doc__, add_help=False)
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
    script_dir = root / "script"
    if has_symlink_component(root, script_dir):
        fail("script: folder is a symlink; refusing to read outside the repo")
    if not script_dir.is_dir():
        fail("script/: folder is missing")
    if is_unreadable_dir(script_dir):
        fail("script/: cannot read folder: permission denied")

    if args.issue:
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
