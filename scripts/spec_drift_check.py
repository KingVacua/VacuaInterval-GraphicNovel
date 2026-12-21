#!/usr/bin/env python3
"""Check that spec/panel_rules.json and spec/print_rules.json agree.

Usage:
  python scripts/spec_drift_check.py

The check reads both rule files and compares the values they both describe:
the print page shape against trim plus bleed, the panel safe margin against
the print safe area, and the line and character limits against the print page.
It also compares any value both files name at the same key path.

Each refusal is one plain FAIL line naming both values. Values that exist in
only one file get one Note line and never fail the check. The check exits 0
only when the two files agree. It makes no network calls.
"""
import json
import math
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import layout_sheet  # noqa: E402
import panel_spec  # noqa: E402

PANEL_REL = "spec/panel_rules.json"
PRINT_REL = "spec/print_rules.json"
PAGE_MAX_REM = float(layout_sheet.PAGE_MAX_REM)
ROOT_FONT_PX = float(layout_sheet.ROOT_FONT_PX)
IN_TOLERANCE = 0.02
MM_TOLERANCE = 0.5


class DriftError(Exception):
    """One plain error line for bad input."""


def clean_text(value):
    return "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(value)
    )


def fmt_number(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value)


def fmt_in(value):
    return f"{fmt_number(round(float(value), 3))}in"


def is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def json_no_duplicates(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate key {key!r}")
        data[key] = value
    return data


def load_json_object(root, rel):
    text, error = panel_spec.safe_read_text(root, Path(rel))
    if error:
        raise DriftError(error)
    try:
        data = json.loads(text, object_pairs_hook=json_no_duplicates)
    except ValueError as exc:
        reason = " ".join(str(exc).splitlines())
        raise DriftError(f"{rel}: invalid JSON: {reason}") from None
    if not isinstance(data, dict):
        raise DriftError(f"{rel}: top level must be a JSON object")
    return data


def dimension_value(container, label):
    if container is None:
        return None, None
    if not isinstance(container, dict):
        raise DriftError(f"{label} must be an object")
    inches = container.get("in")
    millimetres = container.get("mm")
    if inches is None and millimetres is None:
        raise DriftError(f"{label} needs an in or mm value")
    if inches is not None and (not is_number(inches) or inches <= 0):
        raise DriftError(f"{label} in must be a positive number")
    if millimetres is not None and (
        not is_number(millimetres) or millimetres <= 0
    ):
        raise DriftError(f"{label} mm must be a positive number")
    return (
        float(inches) if inches is not None else None,
        float(millimetres) if millimetres is not None else None,
    )


def to_inches(value, unit, trim_width_in):
    key = str(unit).strip().lower()
    number = float(value)
    if key == "in":
        return number
    if key == "mm":
        return number / 25.4
    if trim_width_in is None:
        return None
    if key == "rem":
        return number / PAGE_MAX_REM * trim_width_in
    if key == "px":
        return number / ROOT_FONT_PX / PAGE_MAX_REM * trim_width_in
    raise DriftError(
        f"unit {clean_text(unit)!r} is not supported; use in, mm, rem or px"
    )


def section_dict(data, key, rel):
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise DriftError(f"{rel}: {key} must be an object")
    return value


def print_geometry(print_rules):
    page_size = section_dict(print_rules, "page_size", PRINT_REL)
    trim = section_dict(print_rules, "trim", PRINT_REL)
    bleed = section_dict(print_rules, "bleed", PRINT_REL)
    page_w = dimension_value(
        page_size.get("width") if page_size is not None else None,
        f"{PRINT_REL}: page_size width",
    )
    page_h = dimension_value(
        page_size.get("height") if page_size is not None else None,
        f"{PRINT_REL}: page_size height",
    )
    trim_w = dimension_value(
        trim.get("width") if trim is not None else None,
        f"{PRINT_REL}: trim width",
    )
    trim_h = dimension_value(
        trim.get("height") if trim is not None else None,
        f"{PRINT_REL}: trim height",
    )
    bleed_value = dimension_value(bleed, f"{PRINT_REL}: bleed")
    ppi = print_rules.get("required_ppi")
    if ppi is not None and (not is_number(ppi) or ppi <= 0):
        raise DriftError(
            f"{PRINT_REL}: required_ppi must be a positive number"
        )
    tolerance = print_rules.get("shape_tolerance", 0.02)
    if not is_number(tolerance) or tolerance <= 0:
        raise DriftError(
            f"{PRINT_REL}: shape_tolerance must be a positive number"
        )
    return {
        "page_w_in": page_w[0],
        "page_w_mm": page_w[1],
        "page_h_in": page_h[0],
        "page_h_mm": page_h[1],
        "trim_w_in": trim_w[0],
        "trim_w_mm": trim_w[1],
        "trim_h_in": trim_h[0],
        "trim_h_mm": trim_h[1],
        "bleed_in": bleed_value[0],
        "bleed_mm": bleed_value[1],
        "ppi": float(ppi) if ppi is not None else None,
        "shape_tolerance": float(tolerance),
    }


def page_shape_failures(geometry):
    fails = []
    for axis in ("width", "height"):
        short = "w" if axis == "width" else "h"
        page_in = geometry[f"page_{short}_in"]
        page_mm = geometry[f"page_{short}_mm"]
        trim_in = geometry[f"trim_{short}_in"]
        trim_mm = geometry[f"trim_{short}_mm"]
        bleed_in = geometry["bleed_in"]
        bleed_mm = geometry["bleed_mm"]
        if None not in (page_in, trim_in, bleed_in):
            wanted_in = trim_in + 2.0 * bleed_in
            if abs(page_in - wanted_in) > IN_TOLERANCE:
                fails.append(
                    f"FAIL: {PRINT_REL} page_size {axis} {fmt_in(page_in)} "
                    f"does not match trim {axis} {fmt_in(trim_in)} plus "
                    f"2 x bleed {fmt_in(bleed_in)} = {fmt_in(wanted_in)}."
                )
        if None not in (page_mm, trim_mm, bleed_mm):
            wanted_mm = trim_mm + 2.0 * bleed_mm
            if abs(page_mm - wanted_mm) > MM_TOLERANCE:
                fails.append(
                    f"FAIL: {PRINT_REL} page_size {axis} "
                    f"{fmt_number(page_mm)}mm does not match trim {axis} "
                    f"{fmt_number(trim_mm)}mm plus 2 x bleed "
                    f"{fmt_number(bleed_mm)}mm = {fmt_number(wanted_mm)}mm."
                )
    keys = (
        "page_w_in",
        "page_h_in",
        "trim_w_in",
        "trim_h_in",
        "bleed_in",
    )
    if all(geometry[key] is not None for key in keys):
        page_ratio = geometry["page_w_in"] / geometry["page_h_in"]
        wanted_ratio = (
            geometry["trim_w_in"] + 2.0 * geometry["bleed_in"]
        ) / (geometry["trim_h_in"] + 2.0 * geometry["bleed_in"])
        tolerance = geometry["shape_tolerance"]
        if (
            abs(page_ratio - wanted_ratio) / wanted_ratio > tolerance
            and not fails
        ):
            fails.append(
                f"FAIL: {PRINT_REL} page shape "
                f"{fmt_number(round(page_ratio, 4))} does not match trim "
                "plus bleed shape "
                f"{fmt_number(round(wanted_ratio, 4))} "
                f"(tolerance {fmt_number(tolerance)})."
            )
    return fails


def panel_safe_margin_in(panel_rules, trim_width_in):
    margin = panel_rules.get("safe_margin")
    if margin is None:
        return None, None, None
    if not isinstance(margin, dict):
        raise DriftError(f"{PANEL_REL}: safe_margin must be an object")
    value = margin.get("value")
    unit = margin.get("unit")
    if not is_number(value) or value < 0:
        raise DriftError(
            f"{PANEL_REL}: safe_margin value must be a number of 0 or more"
        )
    if not isinstance(unit, str) or not unit.strip():
        raise DriftError(
            f"{PANEL_REL}: safe_margin unit must be non-empty text"
        )
    try:
        inches = to_inches(value, unit, trim_width_in)
    except DriftError as exc:
        raise DriftError(f"{PANEL_REL}: safe_margin {exc}") from None
    return inches, value, unit


def print_safe_area_in(print_rules, geometry):
    if "safe_area" in print_rules:
        area = print_rules["safe_area"]
        if is_number(area):
            value = float(area)
            if value < 0:
                raise DriftError(
                    f"{PRINT_REL}: safe_area must be 0 or more"
                )
            return value
        if isinstance(area, dict):
            if "in" in area or "mm" in area:
                inches, millimetres = dimension_value(
                    area, f"{PRINT_REL}: safe_area"
                )
                if inches is not None:
                    return inches
                return millimetres / 25.4
            if "value" in area and "unit" in area:
                value = area["value"]
                unit = area["unit"]
                if not is_number(value) or value < 0:
                    raise DriftError(
                        f"{PRINT_REL}: safe_area value must be 0 or more"
                    )
                if not isinstance(unit, str) or not unit.strip():
                    raise DriftError(
                        f"{PRINT_REL}: safe_area unit must be non-empty text"
                    )
                try:
                    return to_inches(
                        value, unit, geometry["trim_w_in"]
                    )
                except DriftError as exc:
                    raise DriftError(
                        f"{PRINT_REL}: safe_area {exc}"
                    ) from None
        raise DriftError(
            f"{PRINT_REL}: safe_area must be a number or an object"
        )
    return geometry["bleed_in"]


def safe_margin_failures(panel_rules, print_rules, geometry):
    fails = []
    margin_in, value, unit = panel_safe_margin_in(
        panel_rules, geometry["trim_w_in"]
    )
    if margin_in is None:
        return fails
    area_in = print_safe_area_in(print_rules, geometry)
    if area_in is None:
        return fails
    if margin_in > area_in + 1e-9:
        ppi_text = (
            f" at {fmt_number(geometry['ppi'])} ppi"
            if geometry["ppi"] is not None
            else ""
        )
        fails.append(
            f"FAIL: {PANEL_REL} safe_margin "
            f"{fmt_number(value)}{clean_text(unit)} is larger than the "
            f"print safe area of {fmt_in(area_in)}{ppi_text}."
        )
    return fails


def line_limit_failures(panel_rules, geometry):
    fails = []
    limits = panel_rules.get("line_limits")
    if limits is None:
        return fails
    if not isinstance(limits, dict):
        raise DriftError(f"{PANEL_REL}: line_limits must be an object")
    trim_w_in = geometry["trim_w_in"]
    trim_h_in = geometry["trim_h_in"]
    characters = limits.get("characters_per_line")
    if characters is not None:
        if (
            isinstance(characters, bool)
            or not isinstance(characters, int)
            or characters < 1
        ):
            raise DriftError(
                f"{PANEL_REL}: line_limits characters_per_line must be "
                "a whole number of 1 or more"
            )
        if trim_w_in is not None:
            needed_in = characters / PAGE_MAX_REM * trim_w_in
            if needed_in > trim_w_in + 1e-9:
                fails.append(
                    f"FAIL: {PANEL_REL} line_limits characters_per_line "
                    f"{characters} needs {fmt_in(needed_in)}, larger than the "
                    f"print width of {fmt_in(trim_w_in)}."
                )
    lines = limits.get("lines")
    if lines is not None:
        if isinstance(lines, bool) or not isinstance(lines, int) or lines < 1:
            raise DriftError(
                f"{PANEL_REL}: line_limits lines must be a whole number "
                "of 1 or more"
            )
        if trim_w_in is not None and trim_h_in is not None:
            needed_in = lines / PAGE_MAX_REM * trim_w_in
            if needed_in > trim_h_in + 1e-9:
                fails.append(
                    f"FAIL: {PANEL_REL} line_limits lines {lines} needs "
                    f"{fmt_in(needed_in)}, taller than the print height of "
                    f"{fmt_in(trim_h_in)}."
                )
    return fails


def value_text(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True)


def same_value(left, right):
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if is_number(left) and is_number(right):
        return math.isclose(
            float(left), float(right), rel_tol=1e-9, abs_tol=1e-9
        )
    if type(left) is not type(right):
        return False
    return left == right


def compare_shared(left, right, prefix, notes, fails):
    for key in sorted(set(left) | set(right), key=str):
        path = f"{prefix}.{key}" if prefix else str(key)
        if key not in right:
            notes.append(
                f"Note: {PANEL_REL} holds {path}; {PRINT_REL} does not."
            )
            continue
        if key not in left:
            notes.append(
                f"Note: {PRINT_REL} holds {path}; {PANEL_REL} does not."
            )
            continue
        left_value = left[key]
        right_value = right[key]
        if isinstance(left_value, dict) and isinstance(right_value, dict):
            compare_shared(left_value, right_value, path, notes, fails)
            continue
        if isinstance(left_value, dict) or isinstance(right_value, dict):
            fails.append(
                f"FAIL: {PANEL_REL} {path} {value_text(left_value)} does "
                f"not match {PRINT_REL} {path} {value_text(right_value)}."
            )
            continue
        if not same_value(left_value, right_value):
            fails.append(
                f"FAIL: {PANEL_REL} {path} {value_text(left_value)} does "
                f"not match {PRINT_REL} {path} {value_text(right_value)}."
            )


def check_rules(root):
    panel_rules = load_json_object(root, PANEL_REL)
    print_rules = load_json_object(root, PRINT_REL)
    notes = []
    fails = []
    geometry = print_geometry(print_rules)
    fails.extend(page_shape_failures(geometry))
    fails.extend(safe_margin_failures(panel_rules, print_rules, geometry))
    fails.extend(line_limit_failures(panel_rules, geometry))
    compare_shared(panel_rules, print_rules, "", notes, fails)
    return sorted(notes), fails


def print_usage():
    print(
        "Usage: python scripts/spec_drift_check.py\n"
        "\n"
        "Check that spec/panel_rules.json and spec/print_rules.json agree.\n"
        "Print one FAIL line for each disagreement and one Note line for each\n"
        "value held by only one file. Exit 0 only when the two files agree.\n"
    )


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print_usage()
        return 0
    if argv:
        print(
            "Error: unexpected argument '"
            + clean_text(str(argv[0]))[:80]
            + "'"
        )
        return 1
    try:
        notes, fails = check_rules(Path("."))
    except DriftError as exc:
        print(f"Error: {clean_text(exc)}")
        return 1
    except OSError as exc:
        print(f"Error: {clean_text(exc.strerror or 'filesystem error')}")
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1
    for note in notes:
        print(note)
    if fails:
        for line in fails:
            print(line)
        return 1
    print(
        "OK: spec drift check passed: spec/panel_rules.json and "
        "spec/print_rules.json agree."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
