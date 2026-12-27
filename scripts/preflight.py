#!/usr/bin/env python3
"""Print preflight report for the book, written to docs/preflight.md.

Usage:
  python scripts/preflight.py
  python scripts/preflight.py --help

Reads the current book files: spec/print_rules.json,
spec/panel_rules.json, script/issue-NN/script.md, lettering/issue-NN.md and
docs/art-review/missing-panels.md. It prints one table with one row per page
and PASS, FAIL or UNARTED for each rule, writes the same table and data to
docs/preflight.md and docs/preflight.json, and prints a final count.

Rules:
  Page size      one trim size for every page, read from spec/print_rules.json;
                 lists the pixel size each page needs at the required ppi.
  Safe margins   no panel box, art box or lettering box sits inside the safe
                 margin on any edge.
  Gutter         inner margin at least the gutter width for a bound page.
                 No book file records the gutter width, so this rule is
                 DECISION NEEDED and is left out of PASS and FAIL.
  Bleed          a panel that runs to the page edge extends past the trim line
                 by the bleed amount.
  Panel boxes    every panel box is inside the printable area and no two panel
                 boxes overlap.
  Lettering      the fit pass shrinks and re-wraps every balloon and caption
                 so it fits its panel box, then records the chosen font size,
                 the lines and whether the text was shrunk. A panel that still
                 does not fit at the minimum allowed size fails with its panel
                 id, how much text it holds and the smallest size it needs.
                 Overflow is also reported in millimetres, worst first.
  Missing art    cross-checks docs/art-review/missing-panels.md; a page with no
                 art is UNARTED, never PASS.

The script prints no story text. It exits 1 when any page breaks a rule or the
input is missing or invalid, and 0 when the report is written.
"""
import json
import math
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_review  # noqa: E402
import layout_sheet  # noqa: E402
import lettering_check  # noqa: E402
import lettering_fit  # noqa: E402
import page_proof  # noqa: E402
import panel_spec  # noqa: E402
import print_check  # noqa: E402
import safe_write  # noqa: E402

REPORT_REL = Path("docs/preflight.md")
NUMBERS_REL = Path("docs/preflight.json")
LETTERING_REPORT_REL = lettering_fit.REPORT_REL
LETTERING_DATA_REL = lettering_fit.DATA_REL
MISSING_ART_REL = Path("docs/art-review/missing-panels.md")
PRINT_RULES_REL = "spec/print_rules.json"
PANEL_RULES_REL = "spec/panel_rules.json"

RULE_PAGE_SIZE = "Page size"
RULE_SAFE_MARGINS = "Safe margins"
RULE_GUTTER = "Gutter"
RULE_BLEED = "Bleed"
RULE_PANEL_BOXES = "Panel boxes"
RULE_LETTERING = "Lettering"
RULE_MISSING_ART = "Missing art"
RULES = (
    RULE_PAGE_SIZE,
    RULE_SAFE_MARGINS,
    RULE_GUTTER,
    RULE_BLEED,
    RULE_PANEL_BOXES,
    RULE_LETTERING,
    RULE_MISSING_ART,
)
APPLIED_RULES = tuple(rule for rule in RULES if rule != RULE_GUTTER)
STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_UNARTED = "UNARTED"
STATUS_DECISION = "DECISION NEEDED"

GUTTER_QUESTION = (
    "What is the gutter (inner binding margin) width in millimetres for the "
    "bound book?"
)
DECISION_NEEDED = [
    {
        "rule": RULE_GUTTER,
        "question": GUTTER_QUESTION,
        "why": (
            "No book file records a gutter width, so the inner margin cannot "
            "be compared with it. The rule is left out of PASS and FAIL."
        ),
    }
]

TOL_MM = 0.01
ROW_RE = re.compile(
    r"^\|\s*(issue-[0-9]+)\s*\|\s*([0-9]+)\s*\|\s*(p[0-9]+)\s*\|"
    r"\s*([0-9]+\s*x\s*[0-9]+)\s*\|\s*([^|]+?)\s*\|\s*$"
)


class PreflightError(Exception):
    """One plain refusal line."""


def header_row():
    return (
        "| Issue | Page | Page size | Safe margins | Gutter | Bleed | "
        "Panel boxes | Lettering | Missing art | Result |"
    )


def separator_row():
    return (
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
    )


def round_mm(value):
    return round(float(value) + 0.0, 3)


def make_rect(x, y, w, h):
    return {
        "x": round_mm(x),
        "y": round_mm(y),
        "w": round_mm(w),
        "h": round_mm(h),
    }


def box_edges(box):
    return (
        float(box["x"]),
        float(box["y"]),
        float(box["x"]) + float(box["w"]),
        float(box["y"]) + float(box["h"]),
    )


def panel_label(page, panel):
    label = f"Issue {page.get('issue', '?')} Page {page['page']} " \
        f"Panel {panel['panel']}"
    panel_id = panel.get("panel_id")
    if panel_id:
        label += f" ({panel_id})"
    return label


def check_page_size(page):
    """Every page has one trim size and a positive pixel requirement."""
    errors = []
    trim = page.get("trim_mm")
    page_size = page.get("page_size_mm")
    bleed = page.get("bleed_mm")
    valid = True
    for name, value in (
        ("trim_mm", trim),
        ("page_size_mm", page_size),
    ):
        if (
            not isinstance(value, (list, tuple))
            or len(value) != 2
            or not all(
                isinstance(part, (int, float))
                and not isinstance(part, bool)
                and math.isfinite(float(part))
                and float(part) > 0
                for part in value
            )
        ):
            errors.append(
                f"{RULE_PAGE_SIZE}: Page {page.get('page', '?')} has no "
                "valid trim size."
            )
            valid = False
    if (
        not isinstance(bleed, (int, float))
        or isinstance(bleed, bool)
        or not math.isfinite(float(bleed))
        or float(bleed) < 0
    ):
        errors.append(
            f"{RULE_PAGE_SIZE}: Page {page.get('page', '?')} has no valid "
            "bleed value."
        )
        valid = False
    if valid:
        for axis, index in (("width", 0), ("height", 1)):
            wanted = float(trim[index]) + 2.0 * float(bleed)
            if abs(float(page_size[index]) - wanted) > 0.5:
                errors.append(
                    f"{RULE_PAGE_SIZE}: Page {page.get('page', '?')} "
                    f"{axis} {page_size[index]} mm is not the trim size "
                    f"{trim[index]} mm plus two bleeds ({wanted:.3f} mm)."
                )
    pixels = page.get("required_pixels")
    if (
        not isinstance(pixels, (list, tuple))
        or len(pixels) != 2
        or not all(
            isinstance(part, int) and not isinstance(part, bool)
            and part > 0
            for part in pixels
        )
    ):
        errors.append(
            f"{RULE_PAGE_SIZE}: Page {page.get('page', '?')} has no "
            "required pixel size."
        )
    return errors


def check_safe_margins(page):
    """No panel, art or lettering box sits inside the safe margin."""
    errors = []
    margin = page.get("safe_margin_mm")
    trim = page.get("trim_box")
    if not isinstance(margin, (int, float)) or isinstance(margin, bool):
        return [
            f"{RULE_SAFE_MARGINS}: Page {page.get('page', '?')} has no safe "
            "margin value."
        ]
    if not isinstance(trim, dict):
        return [
            f"{RULE_SAFE_MARGINS}: Page {page.get('page', '?')} has no trim "
            "box."
        ]
    safe_left = float(trim["x"]) + float(margin)
    safe_top = float(trim["y"]) + float(margin)
    safe_right = float(trim["x"]) + float(trim["w"]) - float(margin)
    safe_bottom = float(trim["y"]) + float(trim["h"]) - float(margin)
    for panel in page.get("panels", []):
        label = panel_label(page, panel)
        for kind, key in (
            ("panel box", "panel_box"),
            ("art box", "art_box"),
            ("lettering box", "lettering_box"),
        ):
            box = panel.get(key)
            if not isinstance(box, dict):
                continue
            left, top, right, bottom = box_edges(box)
            intrusions = [
                ("left", safe_left - left),
                ("top", safe_top - top),
                ("right", right - safe_right),
                ("bottom", bottom - safe_bottom),
            ]
            side, amount = max(intrusions, key=lambda item: item[1])
            if amount > TOL_MM:
                errors.append(
                    f"{RULE_SAFE_MARGINS}: {label} {kind} sits "
                    f"{amount:.2f} mm inside the safe margin on the {side} "
                    "edge."
                )
    return errors


def check_gutter(page, gutter_mm):
    """Inner margin at least the gutter width; None means DECISION NEEDED."""
    if gutter_mm is None:
        return None
    errors = []
    trim = page.get("trim_box")
    if not isinstance(trim, dict):
        return [f"{RULE_GUTTER}: Page {page.get('page', '?')} has no trim box."]
    trim_left = float(trim["x"])
    trim_right = float(trim["x"]) + float(trim["w"])
    inner = None
    for panel in page.get("panels", []):
        box = panel.get("panel_box")
        if not isinstance(box, dict):
            continue
        left, _top, _right, _bottom = box_edges(box)
        margins = (left - trim_left, trim_right - left - float(box["w"]))
        if not margins:
            continue
        side_margin = min(margins)
        if inner is None or side_margin < inner:
            inner = side_margin
            worst = panel
    if inner is None:
        return []
    if inner < float(gutter_mm) - TOL_MM:
        label = panel_label(page, worst)
        errors.append(
            f"{RULE_GUTTER}: {label} leaves an inner margin of "
            f"{inner:.2f} mm, less than the {float(gutter_mm):.2f} mm "
            "gutter."
        )
    return errors


def check_bleed(page):
    """Panels that run to the page edge extend past the trim by the bleed."""
    errors = []
    trim = page.get("trim_box")
    page_box = page.get("page_box")
    bleed = page.get("bleed_mm")
    if not isinstance(trim, dict) or not isinstance(page_box, dict):
        return [f"{RULE_BLEED}: Page {page.get('page', '?')} has no page box."]
    if not isinstance(bleed, (int, float)) or isinstance(bleed, bool):
        bleed = 0.0
    trim_left = float(trim["x"])
    trim_top = float(trim["y"])
    trim_right = trim_left + float(trim["w"])
    trim_bottom = trim_top + float(trim["h"])
    page_left = float(page_box["x"])
    page_top = float(page_box["y"])
    page_right = page_left + float(page_box["w"])
    page_bottom = page_top + float(page_box["h"])
    for panel in page.get("panels", []):
        box = panel.get("panel_box")
        if not isinstance(box, dict):
            continue
        left, top, right, bottom = box_edges(box)
        label = panel_label(page, panel)
        sides = []
        if left <= trim_left + TOL_MM:
            sides.append(
                (
                    "left",
                    trim_left - left,
                    left <= page_left + TOL_MM,
                )
            )
        if top <= trim_top + TOL_MM:
            sides.append(
                (
                    "top",
                    trim_top - top,
                    top <= page_top + TOL_MM,
                )
            )
        if right >= trim_right - TOL_MM:
            sides.append(
                (
                    "right",
                    right - trim_right,
                    right >= page_right - TOL_MM,
                )
            )
        if bottom >= trim_bottom - TOL_MM:
            sides.append(
                (
                    "bottom",
                    bottom - trim_bottom,
                    bottom >= page_bottom - TOL_MM,
                )
            )
        for side, extension, reaches_page in sides:
            needed = float(bleed)
            if needed <= 0 or not reaches_page or extension < needed - TOL_MM:
                errors.append(
                    f"{RULE_BLEED}: {label} runs to the {side} page edge but "
                    f"extends {extension:.2f} mm past the trim line; it needs "
                    f"{needed:.2f} mm bleed."
                )
    return errors


def check_panel_boxes(page):
    """Every panel box is inside the printable area and no two overlap."""
    errors = []
    trim = page.get("trim_box")
    if not isinstance(trim, dict):
        return [
            f"{RULE_PANEL_BOXES}: Page {page.get('page', '?')} has no trim "
            "box."
        ]
    trim_left, trim_top, trim_right, trim_bottom = box_edges(trim)
    boxes = []
    for panel in page.get("panels", []):
        box = panel.get("panel_box")
        if not isinstance(box, dict):
            continue
        label = panel_label(page, panel)
        left, top, right, bottom = box_edges(box)
        problems = []
        if left < trim_left - TOL_MM:
            problems.append(f"left by {trim_left - left:.2f} mm")
        if top < trim_top - TOL_MM:
            problems.append(f"top by {trim_top - top:.2f} mm")
        if right > trim_right + TOL_MM:
            problems.append(f"right by {right - trim_right:.2f} mm")
        if bottom > trim_bottom + TOL_MM:
            problems.append(f"bottom by {bottom - trim_bottom:.2f} mm")
        if problems:
            errors.append(
                f"{RULE_PANEL_BOXES}: {label} box is outside the printable "
                f"area ({', '.join(problems)})."
            )
        boxes.append((panel, box, left, top, right, bottom))
    for index, first in enumerate(boxes):
        for second in boxes[index + 1:]:
            overlap_w = min(first[4], second[4]) - max(first[2], second[2])
            overlap_h = min(first[5], second[5]) - max(first[3], second[3])
            if overlap_w > TOL_MM and overlap_h > TOL_MM:
                first_label = panel_label(page, first[0])
                second_label = panel_label(page, second[0])
                errors.append(
                    f"{RULE_PANEL_BOXES}: {first_label} box overlaps "
                    f"{second_label} box by {overlap_w:.2f} x "
                    f"{overlap_h:.2f} mm."
                )
    return errors


def check_lettering(page):
    """Every balloon and caption fits its panel box after the fit pass."""
    errors = []
    for panel in page.get("panels", []):
        label = panel_label(page, panel)
        overflow = panel.get("overflow_mm")
        has_overflow = (
            isinstance(overflow, (int, float))
            and not isinstance(overflow, bool)
            and float(overflow) > TOL_MM
        )
        if panel.get("fits") is False:
            size = panel.get("font_size_pt", "?")
            smallest = panel.get("smallest_font_size_pt")
            if smallest is None:
                need = "no font size fits a word this long"
            else:
                need = (
                    f"smallest size it would need: "
                    f"{lettering_fit.fmt_num(smallest)} pt"
                )
            words = panel.get("words", 0)
            characters = panel.get("characters", 0)
            extra = ""
            if has_overflow:
                extra = (
                    f"; overflow {float(overflow):.2f} mm past its panel box"
                )
            errors.append(
                f"{RULE_LETTERING}: {label} lettering cannot fit its panel "
                f"box at the {lettering_fit.fmt_num(size)} pt minimum "
                f"({words} words, {characters} characters; {need}){extra}."
            )
            continue
        if has_overflow:
            errors.append(
                f"{RULE_LETTERING}: {label} lettering overflows its panel "
                f"box by {float(overflow):.2f} mm."
            )
    return errors


def check_missing_art(page):
    """Return (status, errors) from the missing panel art list."""
    statuses = page.get("art_statuses") or {}
    panels = page.get("panels", [])
    missing = []
    bad = []
    for panel in panels:
        panel_id = panel.get("panel_id") or f"panel {panel.get('panel')}"
        status = statuses.get(panel_id, "missing")
        if status == "present":
            continue
        if status in ("bad size", "bad format"):
            bad.append((panel_id, status))
        else:
            missing.append(panel_id)
    if bad:
        errors = [
            f"{RULE_MISSING_ART}: Page {page.get('page', '?')} panel "
            f"{panel_id} art is {status}."
            for panel_id, status in bad
        ]
        return STATUS_FAIL, errors
    if missing:
        return STATUS_UNARTED, [
            f"{RULE_MISSING_ART}: Page {page.get('page', '?')} has "
            f"{len(missing)} of {len(panels)} panels with no art (UNARTED)."
        ]
    return STATUS_PASS, []


def evaluate_page(page, gutter_mm=None):
    """Return one row with a verdict for each rule."""
    statuses = {}
    details = {}
    for rule, errors in (
        (RULE_PAGE_SIZE, check_page_size(page)),
        (RULE_SAFE_MARGINS, check_safe_margins(page)),
    ):
        statuses[rule] = STATUS_FAIL if errors else STATUS_PASS
        details[rule] = errors
    gutter_errors = check_gutter(page, gutter_mm)
    if gutter_errors is None:
        statuses[RULE_GUTTER] = STATUS_DECISION
        details[RULE_GUTTER] = []
    else:
        statuses[RULE_GUTTER] = STATUS_FAIL if gutter_errors else STATUS_PASS
        details[RULE_GUTTER] = gutter_errors
    for rule, errors in (
        (RULE_BLEED, check_bleed(page)),
        (RULE_PANEL_BOXES, check_panel_boxes(page)),
        (RULE_LETTERING, check_lettering(page)),
    ):
        statuses[rule] = STATUS_FAIL if errors else STATUS_PASS
        details[rule] = errors
    art_status, art_errors = check_missing_art(page)
    statuses[RULE_MISSING_ART] = art_status
    details[RULE_MISSING_ART] = art_errors
    if any(statuses[rule] == STATUS_FAIL for rule in RULES):
        result = STATUS_FAIL
    elif art_status == STATUS_UNARTED:
        result = STATUS_UNARTED
    elif art_status == STATUS_FAIL:
        result = STATUS_FAIL
    else:
        result = STATUS_PASS
    return {
        "issue": page.get("issue"),
        "page": page.get("page"),
        "statuses": statuses,
        "details": details,
        "result": result,
    }


def load_missing_art(root):
    shown = MISSING_ART_REL.as_posix()
    if panel_spec.has_symlink_component(root, MISSING_ART_REL):
        raise PreflightError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    path = root / MISSING_ART_REL
    if not path.exists():
        raise PreflightError(
            f"{shown}: is missing; run python scripts/art_review.py --write"
        )
    if not path.is_file():
        raise PreflightError(f"{shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, MISSING_ART_REL)
    if error:
        raise PreflightError(error)
    statuses = {}
    for line in text.splitlines():
        match = ROW_RE.match(line)
        if not match:
            continue
        issue = match.group(1)
        page = int(match.group(2))
        panel_id = match.group(3)
        status = match.group(5).strip().lower()
        statuses[(issue, page, panel_id)] = status
    return statuses


def check_lettering_folder(root):
    folder_rel = Path("lettering")
    folder = root / folder_rel
    shown = folder_rel.as_posix()
    if panel_spec.has_symlink_component(root, folder_rel):
        raise PreflightError(
            f"{shown}: folder is a symlink; refusing to read outside the repo"
        )
    if not folder.exists():
        return False
    if not folder.is_dir():
        raise PreflightError(f"{shown}: not a folder")
    if panel_spec.is_unreadable_dir(folder):
        raise PreflightError(
            f"{shown}: cannot read folder: permission denied"
        )
    return True


def check_panel_folder(root, issue):
    """Refuse an unreadable or symlinked panel folder for one issue."""
    rel = Path("panels") / issue
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise PreflightError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    folder = root / rel
    if not folder.exists():
        return
    if not folder.is_dir():
        raise PreflightError(f"{shown}: not a folder")
    if panel_spec.is_unreadable_dir(folder):
        raise PreflightError(
            f"{shown}: cannot read folder: permission denied"
        )


def load_lettering_fields(root, issue):
    """Return {(page, panel): [authored field]} without printing any text."""
    lettering_ok = check_lettering_folder(root)
    rel = Path("lettering") / f"{issue}.md"
    if not lettering_ok:
        return {}
    path = root / rel
    if panel_spec.has_symlink_component(root, rel):
        raise PreflightError(
            f"{rel.as_posix()}: path is a symlink; refusing to read outside "
            "the repo"
        )
    if not path.exists():
        return {}
    if not path.is_file():
        raise PreflightError(f"{rel.as_posix()}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise PreflightError(error)
    fields = {}
    seen = set()
    page = None
    panel = None
    for line in text.splitlines():
        page_match = lettering_check.PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            panel = None
            continue
        panel_match = lettering_check.PANEL_RE.match(line)
        if panel_match:
            panel = int(panel_match.group(1))
            key = (page, panel)
            if page is not None and key in seen:
                raise PreflightError(
                    f"{rel.as_posix()}: {issue} page {page} panel {panel}: "
                    "duplicate lettering panel id"
                )
            if page is not None:
                seen.add(key)
            continue
        if line.startswith("#"):
            panel = None
            continue
        if page is None or panel is None:
            continue
        field_match = lettering_check.FIELD_RE.match(line)
        if not field_match:
            continue
        label = field_match.group(1).strip().lower()
        value = field_match.group(2).strip()
        if label in lettering_check.FIT_LABELS and value:
            fields.setdefault((page, panel), []).append(
                {"label": field_match.group(1).strip(), "text": value}
            )
    return fields


def panel_boxes(page_number, proof_panels, print_rules):
    """Lay out panel and art boxes in millimetres from the book layout rules."""
    trim_w_mm = float(print_rules["trim"]["width"]["mm"])
    trim_h_mm = float(print_rules["trim"]["height"]["mm"])
    bleed_mm = float(print_rules["bleed"]["mm"])
    scale = trim_w_mm / float(layout_sheet.PAGE_MAX_REM)
    page_h_rem = trim_h_mm / scale
    padding = float(layout_sheet.PAGE_PADDING_REM)
    gap = float(layout_sheet.PANEL_GAP_REM)
    min_col = float(layout_sheet.PANEL_MIN_REM)
    content_w = float(layout_sheet.PAGE_MAX_REM) - 2.0 * padding
    count = len(proof_panels)
    if count == 0:
        return {}
    capacity = max(1, int((content_w + gap) // (min_col + gap)))
    columns = max(1, min(count, capacity))
    rows = [
        proof_panels[index:index + columns]
        for index in range(0, count, columns)
    ]
    weights = [
        max(float(panel["height_ratio"]) for panel in row) for row in rows
    ]
    total_weight = sum(weights) or float(len(rows))
    content_h = page_h_rem - 2.0 * padding
    available_h = content_h - gap * (len(rows) - 1)
    if available_h <= 0:
        available_h = 0.0
    cell_w = (content_w - gap * (columns - 1)) / columns
    inset = (
        float(layout_sheet.PANEL_BORDER_PX)
        / float(layout_sheet.ROOT_FONT_PX)
        + float(layout_sheet.PANEL_PADDING_REM)
    ) * scale
    boxes = {}
    y_rem = padding
    for row, weight in zip(rows, weights):
        row_h = available_h * weight / total_weight
        for column, panel in enumerate(row):
            x_rem = padding + column * (cell_w + gap)
            x = bleed_mm + x_rem * scale
            y = bleed_mm + y_rem * scale
            width = cell_w * scale
            height = row_h * scale
            panel_box = make_rect(x, y, width, height)
            art_box = make_rect(
                x + inset,
                y + inset,
                max(0.0, width - 2.0 * inset),
                max(0.0, height - 2.0 * inset),
            )
            panel_number = panel.get("panel")
            panel_id = panel.get("script_id") or f"p{panel_number:02d}"
            boxes[(page_number, panel_number)] = {
                "panel_box": panel_box,
                "art_box": art_box,
            }
        y_rem += row_h + gap
    return boxes


def build_data(root):
    try:
        print_rules = print_check.load_print_rules(root, include_values=True)
    except print_check.PrintError as exc:
        raise PreflightError(str(exc)) from None
    try:
        panel_rules = page_proof.load_panel_rules(root, include_values=True)
    except page_proof.ProofError as exc:
        raise PreflightError(str(exc)) from None
    missing_statuses = load_missing_art(root)
    try:
        fit_rules = lettering_fit.load_fit_rules(root)
    except lettering_fit.FitError as exc:
        raise PreflightError(str(exc)) from None

    trim_w_in = float(print_rules["trim"]["width"]["in"])
    trim_h_in = float(print_rules["trim"]["height"]["in"])
    page_w_in = float(print_rules["page_size"]["width"]["in"])
    page_h_in = float(print_rules["page_size"]["height"]["in"])
    trim_w_mm = float(print_rules["trim"]["width"]["mm"])
    trim_h_mm = float(print_rules["trim"]["height"]["mm"])
    bleed_mm = float(print_rules["bleed"]["mm"])
    page_w_mm = float(print_rules["page_size"]["width"]["mm"])
    page_h_mm = float(print_rules["page_size"]["height"]["mm"])
    ppi = float(print_rules["required_ppi"])
    required_pixels = [
        print_check.required_pixels(trim_w_in, ppi),
        print_check.required_pixels(trim_h_in, ppi),
    ]
    with_bleed_pixels = [
        print_check.required_pixels(page_w_in, ppi),
        print_check.required_pixels(page_h_in, ppi),
    ]
    try:
        safe_margin_mm = round_mm(
            page_proof.margin_inches(panel_rules, trim_w_in) * 25.4
        )
    except page_proof.ProofError as exc:
        raise PreflightError(str(exc)) from None

    try:
        issues = art_review.discover_issues(root)
    except art_review.ReviewError as exc:
        raise PreflightError(str(exc)) from None

    trim_box = make_rect(bleed_mm, bleed_mm, trim_w_mm, trim_h_mm)
    page_box = make_rect(0.0, 0.0, page_w_mm, page_h_mm)

    pages = []
    panel_overflows = []
    fit_panels = []
    for issue, _script_file in issues:
        check_panel_folder(root, issue)
        try:
            _shown, _plan, proof_pages, _pr, _pan = page_proof.build_model(
                root, issue
            )
        except page_proof.ProofError as exc:
            raise PreflightError(str(exc)) from None
        fields = load_lettering_fields(root, issue)
        for proof_page in proof_pages:
            page_number = proof_page["number"]
            boxes = panel_boxes(
                page_number, proof_page["panels"], print_rules
            )
            panels = []
            for proof_panel in proof_page["panels"]:
                panel_number = proof_panel["panel"]
                panel_id = (
                    proof_panel.get("script_id")
                    or f"p{panel_number:02d}"
                )
                box = boxes[(page_number, panel_number)]
                shape = proof_panel["shape"]
                entries = fields.get((page_number, panel_number), [])
                context = (
                    f"{issue} page {page_number} panel {panel_number} "
                    f"(panel {panel_id})"
                )
                try:
                    fit = lettering_fit.fit_panel(
                        entries,
                        shape,
                        panel_rules,
                        fit_rules,
                        box["panel_box"],
                        context=context,
                    )
                except lettering_fit.FitError as exc:
                    raise PreflightError(
                        f"lettering/{issue}.md: {exc}"
                    ) from None
                overflow_mm = fit["overflow_mm"]
                panels.append(
                    {
                        "panel": panel_number,
                        "panel_id": panel_id,
                        "shape": shape,
                        "panel_box": box["panel_box"],
                        "art_box": box["art_box"],
                        "lettering_box": box["panel_box"],
                        "font_size_pt": fit["font_size_pt"],
                        "lines": fit["line_count"],
                        "line_count": fit["line_count"],
                        "line_breaks": fit["line_breaks"],
                        "shrunk": fit["shrunk"],
                        "fits": fit["fits"],
                        "fit_status": fit["status"],
                        "smallest_font_size_pt": fit["smallest_font_size_pt"],
                        "words": fit["words"],
                        "characters": fit["characters"],
                        "lines_needed": fit["line_count"],
                        "lines_allowed": fit["lines_allowed"],
                        "overflow_mm": overflow_mm,
                    }
                )
                fit_panels.append(
                    {
                        "issue": issue,
                        "page": page_number,
                        "panel": panel_number,
                        "panel_id": panel_id,
                        "shape": shape,
                        "authored_fields": [
                            {
                                "field": entry["label"],
                                "text": entry["text"],
                            }
                            for entry in entries
                        ],
                        "font_size_pt": fit["font_size_pt"],
                        "lines": fit["lines"],
                        "line_breaks": fit["line_breaks"],
                        "line_count": fit["line_count"],
                        "lines_allowed": fit["lines_allowed"],
                        "characters_per_line": fit["characters_per_line"],
                        "shrunk": fit["shrunk"],
                        "fits": fit["fits"],
                        "status": fit["status"],
                        "smallest_font_size_pt": fit["smallest_font_size_pt"],
                        "words": fit["words"],
                        "characters": fit["characters"],
                        "overflow_mm": overflow_mm,
                    }
                )
                panel_overflows.append(
                    {
                        "issue": issue,
                        "page": page_number,
                        "panel": panel_number,
                        "panel_id": panel_id,
                        "overflow_mm": overflow_mm,
                    }
                )
            art_statuses = {}
            for panel in panels:
                key = (issue, page_number, panel["panel_id"])
                art_statuses[panel["panel_id"]] = missing_statuses.get(
                    key, "missing"
                )
            pages.append(
                {
                    "issue": issue,
                    "page": page_number,
                    "trim_mm": [trim_w_mm, trim_h_mm],
                    "page_size_mm": [page_w_mm, page_h_mm],
                    "bleed_mm": bleed_mm,
                    "required_pixels": required_pixels,
                    "with_bleed_pixels": with_bleed_pixels,
                    "page_box": page_box,
                    "trim_box": trim_box,
                    "safe_margin_mm": safe_margin_mm,
                    "panels": panels,
                    "art_statuses": art_statuses,
                }
            )

    rows = [evaluate_page(page, gutter_mm=None) for page in pages]
    panel_overflows.sort(
        key=lambda item: (
            -item["overflow_mm"],
            item["issue"],
            item["page"],
            item["panel"],
        )
    )
    failures_by_rule = {}
    for rule in APPLIED_RULES:
        failures_by_rule[rule] = sum(
            1
            for row in rows
            if row["statuses"].get(rule) == STATUS_FAIL
        )
    results = [row["result"] for row in rows]
    summary = {
        "pages": len(rows),
        "pass": results.count(STATUS_PASS),
        "unarted": results.count(STATUS_UNARTED),
        "fail": results.count(STATUS_FAIL),
        "failures_by_rule": failures_by_rule,
        "decision_needed": len(DECISION_NEEDED),
    }
    fit_summary = lettering_fit.summarize(fit_panels)
    fit_findings = lettering_fit.build_findings(fit_panels)
    fit_rules_data = lettering_fit.rules_summary(fit_rules)
    lettering_report = {
        "generated_by": "scripts/preflight.py",
        "report": LETTERING_REPORT_REL.as_posix(),
        "rules": fit_rules_data,
        "summary": fit_summary,
        "findings": fit_findings,
    }
    lettering_data = {
        "generated_by": "scripts/preflight.py",
        "report": LETTERING_REPORT_REL.as_posix(),
        "rules": fit_rules_data,
        "summary": fit_summary,
        "findings": fit_findings,
        "panels": fit_panels,
    }
    data = {
        "generated_by": "scripts/preflight.py",
        "report": REPORT_REL.as_posix(),
        "numbers": NUMBERS_REL.as_posix(),
        "sources": {
            "print_rules": PRINT_RULES_REL,
            "panel_rules": PANEL_RULES_REL,
            "missing_art": MISSING_ART_REL.as_posix(),
            "scripts": "script/issue-NN/script.md",
            "lettering": "lettering/issue-NN.md",
        },
        "page_geometry": {
            "trim_in": [trim_w_in, trim_h_in],
            "trim_mm": [trim_w_mm, trim_h_mm],
            "page_size_mm": [page_w_mm, page_h_mm],
            "bleed_mm": bleed_mm,
            "required_ppi": ppi,
            "required_pixels": required_pixels,
            "with_bleed_pixels": with_bleed_pixels,
            "safe_margin_mm": safe_margin_mm,
        },
        "rules": list(RULES),
        "applied_rules": list(APPLIED_RULES),
        "decision_needed": DECISION_NEEDED,
        "pages": rows,
        "page_details": pages,
        "lettering_overflows": panel_overflows,
        "lettering_fit": {
            "report": LETTERING_REPORT_REL.as_posix(),
            "data": LETTERING_DATA_REL.as_posix(),
            "rules": fit_rules_data,
            "summary": fit_summary,
            "findings": fit_findings,
            "panels": lettering_fit.preflight_view(fit_panels),
        },
        "summary": summary,
    }
    return data, lettering_report, lettering_data


def render_table(data):
    lines = [header_row(), separator_row()]
    for row in data["pages"]:
        statuses = row["statuses"]
        cells = [row["issue"], str(row["page"])]
        for rule in RULES:
            cells.append(statuses.get(rule, STATUS_DECISION))
        cells.append(row["result"])
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def final_count_line(data):
    summary = data["summary"]
    return (
        f"Pages: {summary['pages']}; PASS: {summary['pass']}; "
        f"UNARTED: {summary['unarted']}; FAIL: {summary['fail']}; "
        f"DECISION NEEDED: {summary['decision_needed']}"
    )


def render_markdown(data):
    geometry = data["page_geometry"]
    trim_in = geometry["trim_in"]
    trim_mm = geometry["trim_mm"]
    pixels = geometry["required_pixels"]
    bleed_pixels = geometry["with_bleed_pixels"]
    lines = [
        "# Print preflight",
        "",
        "This file is generated by `python scripts/preflight.py` from the",
        "current book files. Do not edit it by hand.",
        "",
        f"Page trim size: {trim_in[0]:g} x {trim_in[1]:g} in "
        f"({trim_mm[0]:g} x {trim_mm[1]:g} mm), recorded once in "
        f"`{PRINT_RULES_REL}`.",
        f"At {geometry['required_ppi']:g} pixels per inch, every page needs "
        f"{pixels[0]} x {pixels[1]} pixels at trim size, and "
        f"{bleed_pixels[0]} x {bleed_pixels[1]} pixels with "
        f"{geometry['bleed_mm']:g} mm bleed.",
        f"Safe margin: {geometry['safe_margin_mm']:g} mm on each side.",
        "",
        "Rules: Page size, Safe margins, Bleed, Panel boxes, Lettering and",
        "Missing art. Gutter is DECISION NEEDED and is left out of PASS and",
        "FAIL. Lettering runs the fit pass first: it shrinks and re-wraps in",
        "small steps and fails only when a panel cannot fit at the minimum",
        "allowed size.",
        "",
        "## Page table",
        "",
    ]
    lines.extend(render_table(data))
    lines.extend(
        [
            "",
            "## Failures by rule",
            "",
            "| Rule | Pages failed |",
            "| --- | --- |",
        ]
    )
    for rule in APPLIED_RULES:
        lines.append(
            f"| {rule} | {data['summary']['failures_by_rule'][rule]} |"
        )
    fit = data["lettering_fit"]
    fit_rules = fit["rules"]
    fit_summary = fit["summary"]
    lines.extend(
        [
            "",
            "## Lettering fit",
            "",
            "Rules: "
            f"`{fit_rules['source']}` (status: {fit_rules['status']}, "
            f"owner: {fit_rules['owner'] or 'unset'}).",
            "Allowed font sizes: "
            f"{lettering_fit.short_values(fit_rules['allowed_font_sizes_pt'])} pt "
            "(PLACEHOLDER).",
            "Minimum font size: "
            f"{lettering_fit.fmt_num(fit_rules['minimum_font_size_pt'])} pt "
            "(PLACEHOLDER).",
            "Step: "
            f"{lettering_fit.fmt_num(fit_rules['step_pt'])} pt (PLACEHOLDER).",
            "",
            f"Panels checked: {fit_summary['panels']}; fit first time: "
            f"{fit_summary['fit']}; shrunk: {fit_summary['shrunk']}; "
            f"cannot fit: {fit_summary['cannot_fit']}",
            "",
            "See "
            f"`{LETTERING_REPORT_REL.as_posix()}` and "
            f"`{LETTERING_DATA_REL.as_posix()}`.",
            "",
            "## Lettering overflow (worst first)",
            "",
            "Overflow is the balloon and caption box height that does not fit",
            "its panel box, in millimetres.",
            "",
            "| Issue | Page | Panel | Panel id | Overflow mm |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for item in data["lettering_overflows"]:
        lines.append(
            f"| {item['issue']} | {item['page']} | {item['panel']} | "
            f"{item['panel_id']} | {item['overflow_mm']:.2f} |"
        )
    lines.extend(
        [
            "",
            "## Final count",
            "",
            final_count_line(data),
            "",
            "## DECISION NEEDED",
            "",
        ]
    )
    for item in data["decision_needed"]:
        lines.append(f"- {item['rule']}: {item['question']}")
        lines.append(f"  {item['why']}")
    lines.append("")
    return "\n".join(lines)


def write_texts(root, items):
    """Write generated text files together, or leave all old files in place."""
    shown_items = []
    for rel, text in items:
        shown = rel.as_posix()
        if panel_spec.has_symlink_component(root, rel):
            raise PreflightError(
                f"cannot write {shown}: path is a symlink; refusing to write "
                "through it"
            )
        shown_items.append((shown, rel, text))
    try:
        safe_write.write_text_many(
            root,
            [(rel, text) for _shown, rel, text in shown_items],
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
    except OSError as exc:
        target = shown_items[0][0] if shown_items else "output"
        for shown, _rel, _text in shown_items:
            if shown in str(exc):
                target = shown
                break
        raise PreflightError(
            f"cannot write {target}: {safe_write.reason_of(exc)}"
        ) from None


def print_usage():
    print("Usage: python scripts/preflight.py")
    print("")
    print("Reads the current book files and writes docs/preflight.md and")
    print("docs/preflight.json with one row per page and PASS, FAIL or")
    print("UNARTED for each print rule, plus a final count.")
    print("Rules that need a value Jermont owns are listed as DECISION")
    print("NEEDED and are left out of PASS and FAIL.")


def parse_args(argv):
    if not argv:
        return "run"
    if argv in (["-h"], ["--help"]):
        return "help"
    raise PreflightError(
        f"unexpected argument '{panel_spec.short_arg(argv[0])}'"
    )


def run_fit_pass(root):
    """Run the lettering fit pass and write docs/lettering.md and .json."""
    data, lettering_report, lettering_data = build_data(root)
    markdown = lettering_fit.render_report(lettering_report)
    numbers = json.dumps(lettering_data, indent=2, ensure_ascii=True) + "\n"
    write_texts(
        root,
        [
            (LETTERING_REPORT_REL, markdown),
            (LETTERING_DATA_REL, numbers),
        ],
    )
    return {
        "summary": lettering_report["summary"],
        "findings": lettering_report["findings"],
    }


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        action = parse_args(args)
        if action == "help":
            print_usage()
            return 0
        root = Path.cwd()
        data, lettering_report, lettering_data = build_data(root)
        markdown = render_markdown(data)
        numbers = json.dumps(data, indent=2, ensure_ascii=True) + "\n"
        fit_markdown = lettering_fit.render_report(lettering_report)
        fit_numbers = (
            json.dumps(lettering_data, indent=2, ensure_ascii=True) + "\n"
        )
        write_texts(
            root,
            [
                (LETTERING_REPORT_REL, fit_markdown),
                (LETTERING_DATA_REL, fit_numbers),
                (REPORT_REL, markdown),
                (NUMBERS_REL, numbers),
            ],
        )
        print("Print preflight: one row per page")
        print("\n".join(render_table(data)))
        print(final_count_line(data))
        fit_summary = lettering_report["summary"]
        print(
            f"Lettering fit: panels {fit_summary['panels']}; fit first time "
            f"{fit_summary['fit']}; shrunk {fit_summary['shrunk']}; cannot "
            f"fit {fit_summary['cannot_fit']}"
        )
        for item in data["decision_needed"]:
            print(f"DECISION NEEDED ({item['rule']}): {item['question']}")
        print(f"Wrote {REPORT_REL.as_posix()}")
        print(f"Wrote {NUMBERS_REL.as_posix()}")
        print(f"Wrote {LETTERING_REPORT_REL.as_posix()}")
        print(f"Wrote {LETTERING_DATA_REL.as_posix()}")
        return 1 if data["summary"]["fail"] else 0
    except PreflightError as exc:
        print(f"Error: {exc}")
        return 1
    except Exception as exc:
        print(f"Error: {exc.__class__.__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
