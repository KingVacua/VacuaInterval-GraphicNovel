#!/usr/bin/env python3
"""Make plain SVG page proof pictures from issue scripts.

Usage:
  python scripts/page_proof.py
  python scripts/page_proof.py --issue 1 --output proofs/issue-01
  python scripts/page_proof.py --help

The default issue is issue-01 and the default output folder is
proofs/<issue>/. One SVG file is written for each page in
script/<issue>/script.md: page-NN.svg. Each proof shows the bleed box, the trim
box, the safe margin and one plain frame per panel from the script and the
panel spec. Frames are numbered and carry the panel's caption or first line of
dialogue, cut to fit. No picture and no text art is drawn.

The proof reads the same page plan and panel rules as the existing checks. If
a page is missing, a panel is missing or a panel has no size, it stops with
one plain Error line naming the page and panel and exits 1. It writes no story
text, changes no script, canon or art, and makes no network calls.
"""
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import layout_sheet  # noqa: E402
import page_plan_check  # noqa: E402
import panel_spec  # noqa: E402
import print_check  # noqa: E402

DEFAULT_ISSUE = "issue-01"
DEFAULT_OUTPUT = "proofs"
UNITS_PER_INCH = 100.0
PANEL_GAP_UNITS = 10.0
LABEL_FONT_SIZE = 10.0
LABEL_LINE_HEIGHT = 12.0
NUMBER_FONT_SIZE = 13.0
MAX_NUMBER_DIGITS = 6
MAX_ARG_CHARS = 4096
MAX_SHAPE_CHARS = 80

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")


class ProofError(Exception):
    """One plain error line for a page proof problem."""


def plain_text(value):
    chars = []
    for char in str(value):
        code = ord(char)
        if (
            code < 32
            or code == 127
            or 0x80 <= code <= 0x9F
            or 0xD800 <= code <= 0xDFFF
        ):
            chars.append(" ")
        else:
            chars.append(char)
    return " ".join("".join(chars).split())


def short_arg(raw, limit=80):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def num(value):
    text = f"{float(value):.3f}".rstrip("0").rstrip(".")
    return text or "0"


def normalize_issue(raw):
    text = plain_text(raw).strip()
    if not text:
        raise ProofError("issue argument is empty")
    match = re.fullmatch(r"(?:issue-)?([0-9]+)", text)
    if not match:
        raise ProofError(
            f"issue argument '{short_arg(text)}' is not a whole number"
        )
    digits = match.group(1)
    if len(digits) > MAX_NUMBER_DIGITS:
        raise ProofError(f"issue argument '{short_arg(text)}' is too long")
    number = int(digits)
    if number < 1:
        raise ProofError(
            f"issue argument '{short_arg(text)}' must be 1 or more"
        )
    return f"issue-{number:02d}"


def load_json_object(root, rel):
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise ProofError(error)
    try:
        data = json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        reason = " ".join(str(exc).splitlines())
        raise ProofError(f"{rel.as_posix()}: invalid JSON: {reason}") from None
    if not isinstance(data, dict):
        raise ProofError(f"{rel.as_posix()}: must be a JSON object")
    return data


def load_panel_rules(root):
    rel = Path("spec/panel_rules.json")
    data = load_json_object(root, rel)
    problems = panel_spec.validate_panel_rules(data)
    if problems:
        raise ProofError(f"{rel.as_posix()}: " + "; ".join(problems))
    return data


def load_print_rules(root):
    try:
        return print_check.load_print_rules(root)
    except print_check.PrintError as exc:
        raise ProofError(str(exc)) from None


def margin_inches(panel_rules, trim_w_in):
    margin = panel_rules.get("safe_margin", {})
    if not isinstance(margin, dict):
        raise ProofError("spec/panel_rules.json: safe_margin must be an object")
    value = margin.get("value")
    unit = margin.get("unit")
    if not is_number(value) or value < 0:
        raise ProofError(
            "spec/panel_rules.json: safe_margin value must be a number of 0 or more"
        )
    if not isinstance(unit, str) or not unit.strip():
        raise ProofError(
            "spec/panel_rules.json: safe_margin unit must be non-empty text"
        )
    unit_key = unit.strip().lower()
    number = float(value)
    if unit_key == "in":
        return number
    if unit_key == "mm":
        return number / 25.4
    if unit_key == "rem":
        return number / float(layout_sheet.PAGE_MAX_REM) * trim_w_in
    if unit_key == "px":
        return (
            number
            / float(layout_sheet.ROOT_FONT_PX)
            / float(layout_sheet.PAGE_MAX_REM)
            * trim_w_in
        )
    raise ProofError(
        f"spec/panel_rules.json: safe_margin unit '{short_arg(unit)}' is not supported"
    )


def read_issue_script(root, issue):
    """Return (text, shown) for the issue script, or (None, shown) if empty."""
    script_rel = Path("script") / issue / "script.md"
    shown = script_rel.as_posix()
    script_dir = root / "script"
    folder = script_dir / issue
    if panel_spec.has_symlink_component(root, script_rel):
        raise ProofError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    if not script_dir.exists():
        return None, shown
    if panel_spec.has_symlink_component(root, Path("script")):
        raise ProofError(
            "script/: path is a symlink; refusing to read outside the repo"
        )
    if not script_dir.is_dir():
        raise ProofError("script/: not a folder")
    if panel_spec.is_unreadable_dir(script_dir):
        raise ProofError("script/: cannot read folder: permission denied")
    if not folder.exists():
        return None, shown
    if folder.is_symlink():
        raise ProofError(
            f"script/{issue}: path is a symlink; refusing to read outside the repo"
        )
    if not folder.is_dir():
        raise ProofError(f"script/{issue}: not a folder")
    if panel_spec.is_unreadable_dir(folder):
        raise ProofError(
            f"script/{issue}: cannot read folder: permission denied"
        )
    try:
        children = [child for child in folder.iterdir() if child.name != ".gitkeep"]
    except OSError as exc:
        raise ProofError(
            f"script/{issue}: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    if not children:
        return None, shown
    if not (root / script_rel).exists():
        raise ProofError(f"{shown}: script.md is missing")
    text, error = panel_spec.safe_read_text(root, script_rel)
    if error:
        raise ProofError(error)
    return text, shown


def parse_panel_fields(text):
    """Return { (page, panel): {shape, caption, dialogue} } from script lines."""
    fields = {}
    page_number = None
    panel_number = None
    current = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page_number = int(page_match.group(1))
            panel_number = None
            current = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            if page_number is None:
                panel_number = None
                current = None
                continue
            panel_number = int(panel_match.group(1))
            current = {
                "shape": "",
                "caption": "",
                "dialogue": [],
            }
            fields[(page_number, panel_number)] = current
            continue
        if line.startswith("#"):
            if line.startswith("## "):
                page_number = None
            panel_number = None
            current = None
            continue
        if current is None:
            continue
        match = FIELD_RE.match(line)
        if not match:
            continue
        label = match.group(1).strip().lower()
        value = match.group(2).strip()
        if label == "shape":
            if value:
                current["shape"] = value
        elif label == "caption":
            current["caption"] = value
        elif label.startswith("dialogue") and value:
            current["dialogue"].append(value)
    return fields


def plan_failure_text(failure):
    text = plain_text(failure)
    if text.startswith("FAIL: "):
        text = text[len("FAIL: "):]
    return text


def resolve_shape(shown, page_number, panel_number, panel_count, raw_shape, rules):
    if raw_shape:
        shape_name = panel_spec._lookup_shape(rules, raw_shape)
        if shape_name is None:
            raise ProofError(
                f"{shown}: Page {page_number} Panel {panel_number} has no "
                f"size: shape '{short_arg(raw_shape, MAX_SHAPE_CHARS)}' is "
                "not in spec/panel_rules.json."
            )
    else:
        mapping = rules["default_shape_by_panel_count"]
        default_shape = mapping.get(str(panel_count), mapping.get("many"))
        if not isinstance(default_shape, str) or not default_shape.strip():
            raise ProofError(
                f"{shown}: Page {page_number} Panel {panel_number} has no "
                "size: default_shape_by_panel_count has no shape for "
                f"{panel_count} panels."
            )
        shape_name = panel_spec._lookup_shape(rules, default_shape)
        if shape_name is None:
            raise ProofError(
                f"{shown}: Page {page_number} Panel {panel_number} has no "
                f"size: default shape '{short_arg(default_shape)}' is not "
                "in spec/panel_rules.json."
            )
    shape_spec = rules["allowed_shapes"].get(shape_name)
    if not isinstance(shape_spec, dict):
        raise ProofError(
            f"{shown}: Page {page_number} Panel {panel_number} has no "
            f"size: shape '{short_arg(shape_name)}' is missing from "
            "spec/panel_rules.json."
        )
    width_ratio = shape_spec.get("width_ratio")
    height_ratio = shape_spec.get("height_ratio")
    if (
        not is_number(width_ratio)
        or not is_number(height_ratio)
        or float(width_ratio) <= 0
        or float(height_ratio) <= 0
    ):
        raise ProofError(
            f"{shown}: Page {page_number} Panel {panel_number} has no "
            f"size: shape '{short_arg(shape_name)}' needs positive "
            "width_ratio and height_ratio in spec/panel_rules.json."
        )
    return shape_name, float(width_ratio), float(height_ratio)


def build_model(root, issue=DEFAULT_ISSUE):
    """Return (shown, plan_pages, proof_pages, print_rules, panel_rules)."""
    print_rules = load_print_rules(root)
    panel_rules = load_panel_rules(root)
    text, shown = read_issue_script(root, issue)
    if text is None:
        return shown, [], [], print_rules, panel_rules
    plan_pages, failures = page_plan_check.parse_plan_text(shown, text)
    if failures:
        raise ProofError(plan_failure_text(failures[0]))
    failures, _total = page_plan_check.validate_plan_pages(
        shown, plan_pages, print_rules
    )
    if failures:
        raise ProofError(plan_failure_text(failures[0]))
    fields = parse_panel_fields(text)
    proof_pages = []
    for plan_page in plan_pages:
        page_number = plan_page["number"]
        panels = plan_page["panels"]
        if not panels:
            raise ProofError(
                f"{shown}: Page {page_number} has no panels; Panel 1 is missing."
            )
        proof_panels = []
        for panel in panels:
            panel_number = panel.get("panel")
            if panel_number is None:
                raise ProofError(
                    f"{shown}: Page {page_number} has a panel that is missing "
                    "its panel number."
                )
            panel_fields = fields.get((page_number, panel_number))
            if panel_fields is None:
                raise ProofError(
                    f"{shown}: Page {page_number} Panel {panel_number} is "
                    "missing from the script blocks."
                )
            shape_name, width_ratio, height_ratio = resolve_shape(
                shown,
                page_number,
                panel_number,
                len(panels),
                panel_fields["shape"],
                panel_rules,
            )
            if panel_fields["caption"]:
                label = panel_fields["caption"]
            elif panel_fields["dialogue"]:
                label = panel_fields["dialogue"][0]
            else:
                label = ""
            proof_panels.append(
                {
                    "panel": panel_number,
                    "script_id": panel.get("script_id"),
                    "shape": shape_name,
                    "width_ratio": width_ratio,
                    "height_ratio": height_ratio,
                    "label": label,
                    "width_px": panel.get("width"),
                    "height_px": panel.get("height"),
                }
            )
        proof_pages.append({"number": page_number, "panels": proof_panels})
    return shown, plan_pages, proof_pages, print_rules, panel_rules


def layout_frames(panels, safe_x, safe_y, safe_w, safe_h):
    """Place panel frames in reading order inside the safe box."""
    gap = PANEL_GAP_UNITS
    rows = []
    current = []
    used = 0.0
    for panel in panels:
        ratio = panel["width_ratio"]
        if current and used + ratio > 1.0 + 1e-6:
            rows.append(current)
            current = []
            used = 0.0
        current.append(panel)
        used += ratio
    if current:
        rows.append(current)
    if not rows:
        return []
    total_weight = sum(
        max(panel["height_ratio"] for panel in row) for row in rows
    )
    if total_weight <= 0:
        total_weight = float(len(rows))
    available_h = safe_h - gap * max(0, len(rows) - 1)
    if available_h <= 0:
        gap = 0.0
        available_h = safe_h
    frames = []
    y = safe_y
    for row in rows:
        row_max = max(panel["height_ratio"] for panel in row)
        row_h = available_h * row_max / total_weight
        total_ratio = sum(panel["width_ratio"] for panel in row) or 1.0
        scale = 1.0 if total_ratio <= 1.0 + 1e-6 else 1.0 / total_ratio
        row_avail_w = safe_w - gap * max(0, len(row) - 1)
        x = safe_x
        for panel in row:
            width = row_avail_w * panel["width_ratio"] * scale
            height = (
                row_h * panel["height_ratio"] / row_max
                if row_max > 0
                else row_h
            )
            frames.append((panel, x, y, width, height))
            x += width + gap
        y += row_h + gap
    return frames


def cut_label(text, max_chars, max_lines):
    words = plain_text(text).split()
    if not words or max_chars < 1 or max_lines < 1:
        return []
    lines = []
    index = 0
    while index < len(words) and len(lines) < max_lines:
        line = ""
        while index < len(words):
            word = words[index]
            if len(word) > max_chars:
                word = word[:max_chars]
            candidate = word if not line else line + " " + word
            if len(candidate) <= max_chars:
                line = candidate
                index += 1
            else:
                if line:
                    break
                line = word
                index += 1
                break
        if line:
            lines.append(line)
        else:
            break
    truncated = index < len(words)
    if truncated and lines:
        last = lines[-1]
        if len(last) + 3 > max_chars:
            last = last[: max(1, max_chars - 3)].rstrip()
        lines[-1] = last + "..."
    return lines


def label_lines_for_frame(text, width, height):
    available_w = max(1.0, width - 12.0)
    available_h = max(0.0, height - 28.0)
    max_chars = max(1, int(available_w / (LABEL_FONT_SIZE * 0.55)))
    if available_h >= LABEL_LINE_HEIGHT:
        max_lines = max(1, int(available_h // LABEL_LINE_HEIGHT))
    else:
        max_lines = 1
    return cut_label(text, max_chars, max_lines)


def render_page_svg(page, print_rules, panel_rules):
    page_w_in = float(print_rules["page_size"]["width"]["in"])
    page_h_in = float(print_rules["page_size"]["height"]["in"])
    trim_w_in = float(print_rules["trim"]["width"]["in"])
    trim_h_in = float(print_rules["trim"]["height"]["in"])
    bleed_in = float(print_rules["bleed"]["in"])
    margin_in = margin_inches(panel_rules, trim_w_in)
    page_w = page_w_in * UNITS_PER_INCH
    page_h = page_h_in * UNITS_PER_INCH
    trim_x = bleed_in * UNITS_PER_INCH
    trim_y = bleed_in * UNITS_PER_INCH
    trim_w = trim_w_in * UNITS_PER_INCH
    trim_h = trim_h_in * UNITS_PER_INCH
    safe_x = trim_x + margin_in * UNITS_PER_INCH
    safe_y = trim_y + margin_in * UNITS_PER_INCH
    safe_w = trim_w - 2.0 * margin_in * UNITS_PER_INCH
    safe_h = trim_h - 2.0 * margin_in * UNITS_PER_INCH
    if safe_w <= 0 or safe_h <= 0:
        panel_number = page["panels"][0]["panel"] if page["panels"] else 1
        raise ProofError(
            f"Page {page['number']} Panel {panel_number} has no size: "
            "the safe margin leaves no room inside the trim."
        )
    frames = layout_frames(page["panels"], safe_x, safe_y, safe_w, safe_h)
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'class="page-proof" data-page="{page["number"]}" '
            f'width="{num(page_w_in)}in" height="{num(page_h_in)}in" '
            f'viewBox="0 0 {num(page_w)} {num(page_h)}">'
        ),
        f"<title>Page {page['number']} proof</title>",
        (
            f'<rect class="bleed-box" x="0" y="0" width="{num(page_w)}" '
            f'height="{num(page_h)}" fill="#f4f4f4" stroke="#000000" '
            'stroke-width="1.2"/>'
        ),
        (
            f'<rect class="trim-box" x="{num(trim_x)}" y="{num(trim_y)}" '
            f'width="{num(trim_w)}" height="{num(trim_h)}" fill="#ffffff" '
            'stroke="#000000" stroke-width="1" stroke-dasharray="6 4"/>'
        ),
        (
            f'<rect class="safe-margin" x="{num(safe_x)}" y="{num(safe_y)}" '
            f'width="{num(safe_w)}" height="{num(safe_h)}" fill="none" '
            'stroke="#777777" stroke-width="1" stroke-dasharray="3 3"/>'
        ),
    ]
    for panel, x, y, width, height in frames:
        number = panel["panel"]
        parts.append(f'<g class="panel" data-panel="{number}">')
        parts.append(
            f'<rect class="panel-frame" data-panel="{number}" '
            f'x="{num(x)}" y="{num(y)}" width="{num(width)}" '
            f'height="{num(height)}" fill="#ffffff" stroke="#222222" '
            'stroke-width="1.5"/>'
        )
        parts.append(
            f'<text class="panel-number" x="{num(x + 7)}" '
            f'y="{num(y + 17)}" font-family="sans-serif" '
            f'font-size="{num(NUMBER_FONT_SIZE)}" font-weight="bold">'
            f"Panel {number}</text>"
        )
        lines = label_lines_for_frame(panel["label"], width, height)
        for line_index, line in enumerate(lines):
            line_y = y + 17 + NUMBER_FONT_SIZE + (line_index + 1) * LABEL_LINE_HEIGHT
            parts.append(
                f'<text class="panel-label" x="{num(x + 7)}" '
                f'y="{num(line_y)}" font-family="sans-serif" '
                f'font-size="{num(LABEL_FONT_SIZE)}">'
                f"{xml_escape(line)}</text>"
            )
        parts.append("</g>")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def write_svgs(output_dir, svgs):
    if not svgs:
        return
    output_dir = Path(output_dir)
    if output_dir.exists():
        if output_dir.is_symlink():
            raise ProofError(
                f"{output_dir.as_posix()}: path is a symlink; refusing to "
                "write through it"
            )
        if not output_dir.is_dir():
            raise ProofError(f"{output_dir.as_posix()}: not a folder")
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ProofError(
            f"{output_dir.as_posix()}: cannot create folder: "
            f"{exc.strerror or 'cannot create'}"
        ) from None
    for existing in sorted(output_dir.glob("page-*.svg")):
        if existing.is_symlink():
            raise ProofError(
                f"{existing.as_posix()}: path is a symlink; refusing to "
                "write through it"
            )
        if existing.is_file():
            try:
                existing.unlink()
            except OSError as exc:
                raise ProofError(
                    f"{existing.as_posix()}: cannot replace: "
                    f"{exc.strerror or 'cannot replace'}"
                ) from None
    for name, content in svgs:
        path = output_dir / name
        if path.is_symlink():
            raise ProofError(
                f"{path.as_posix()}: path is a symlink; refusing to write "
                "through it"
            )
        try:
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{name}.", suffix=".tmp", dir=str(output_dir)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_name, path)
                temp_name = None
            finally:
                if temp_name is not None:
                    try:
                        os.unlink(temp_name)
                    except OSError:
                        pass
        except OSError as exc:
            raise ProofError(
                f"{path.as_posix()}: cannot write proof: "
                f"{exc.strerror or 'write failed'}"
            ) from None


def build_proof(root, issue=DEFAULT_ISSUE, output_dir=None):
    shown, _plan_pages, proof_pages, print_rules, panel_rules = build_model(
        root, issue
    )
    svgs = []
    for page in proof_pages:
        svg = render_page_svg(page, print_rules, panel_rules)
        svgs.append((f"page-{page['number']:02d}.svg", svg))
    if output_dir is None:
        output_dir = Path(DEFAULT_OUTPUT) / issue
    else:
        output_dir = Path(output_dir)
    write_svgs(output_dir, svgs)
    total_panels = sum(len(page["panels"]) for page in proof_pages)
    return {
        "shown": shown,
        "pages": len(proof_pages),
        "panels": total_panels,
        "gaps": 0,
        "output": output_dir,
    }


def print_usage():
    print(
        "Usage: python scripts/page_proof.py [--issue <number>] "
        "[--output <folder>]\n"
        "\n"
        "Read script/<issue>/script.md (default issue-01) and write one plain\n"
        "SVG proof per page to proofs/<issue>/page-NN.svg. Each proof shows\n"
        "the bleed box, the trim box, the safe margin and one numbered frame\n"
        "per panel from the panel spec, with a short caption or first\n"
        "dialogue line cut to fit.\n"
        "\n"
        "A clean run prints 'ok (N pages, M panels, 0 gaps)' and exits 0.\n"
        "A missing page, missing panel or panel with no size prints one\n"
        "Error line naming the page and panel and exits 1.\n"
    )


def parse_args(argv):
    if not argv:
        return {"issue": DEFAULT_ISSUE, "output": None}
    if argv in (["-h"], ["--help"]):
        return {"help": True, "issue": DEFAULT_ISSUE, "output": None}
    issue = DEFAULT_ISSUE
    output = None
    positional = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg in ("-h", "--help"):
            return {"help": True, "issue": DEFAULT_ISSUE, "output": None}
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise ProofError("--issue needs an issue number")
            index += 1
            issue = normalize_issue(argv[index])
        elif arg.startswith("--issue="):
            issue = normalize_issue(arg.split("=", 1)[1])
        elif arg == "--output":
            if index + 1 >= len(argv):
                raise ProofError("--output needs a folder path")
            index += 1
            output = argv[index]
            if not output.strip():
                raise ProofError("--output needs a folder path")
        elif arg.startswith("--output="):
            output = arg.split("=", 1)[1]
            if not output.strip():
                raise ProofError("--output needs a folder path")
        elif arg.startswith("-"):
            raise ProofError(f"unknown option '{short_arg(arg)}'")
        else:
            positional.append(arg)
        index += 1
    if len(positional) > 1:
        raise ProofError("give at most one issue number")
    if positional:
        issue = normalize_issue(positional[0])
    if output is not None:
        if len(output) > MAX_ARG_CHARS:
            raise ProofError("--output path is too long")
        if any(ord(char) < 32 or ord(char) == 127 for char in output):
            raise ProofError("--output path contains control characters")
    return {"issue": issue, "output": output}


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args.get("help"):
            print_usage()
            return 0
        summary = build_proof(
            Path("."), args["issue"], args.get("output")
        )
    except ProofError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except OSError as exc:
        print(
            "Error: cannot finish page proof: "
            f"{plain_text(exc.strerror or 'filesystem error')}"
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1
    print(
        f"ok ({summary['pages']} pages, {summary['panels']} panels, "
        f"{summary['gaps']} gaps)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
