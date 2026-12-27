#!/usr/bin/env python3
"""Lettering fit pass: shrink and re-wrap lettering so no panel overflows.

Usage:
  python scripts/preflight.py
  python scripts/lettering_fit.py
  python scripts/lettering_fit.py --help

The pass reads spec/lettering_fit.json (PLACEHOLDER numbers for Jermont: the
allowed font size list, the minimum size and the step), spec/panel_rules.json
and each panel's text box and page size. For one panel it tries the largest
allowed font size first, re-wraps the words at that size, and steps down the
allowed list until the text fits. It never cuts or rewrites a word and never
changes a line of dialogue. The fit result is the chosen font size, the
wrapped lines, the line break positions and whether the text was shrunk.

A panel that still does not fit at the minimum allowed size is a finding for
Jermont: the panel id, how much text it holds and the smallest size it would
need. The results are written to docs/lettering.json as computed fields next
to the authored panel fields, and the findings are written to docs/lettering.md
most severe first. scripts/preflight.py calls this pass and reports cannot-fit
panels as Lettering failures, so every preflight run stays current.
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

import panel_spec  # noqa: E402

FIT_RULES_REL = Path("spec/lettering_fit.json")
REPORT_REL = Path("docs/lettering.md")
DATA_REL = Path("docs/lettering.json")
WORD_RE = re.compile(r"\S+")
PLACEHOLDER = "PLACEHOLDER"
STATUS_FIT = "fit"
STATUS_SHRUNK = "shrunk"
STATUS_CANNOT_FIT = "cannot fit"
TOL = 1e-9
MAX_SEARCH_STEPS = 1000
MAX_FONT_SIZE_PT = 1000.0
MAX_TEXT_CHARS = 10000


class FitError(Exception):
    """One plain refusal line."""


def fmt_num(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def short_values(values):
    return ", ".join(fmt_num(value) for value in values)


def is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) > 0
    )


def has_control(value):
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def has_surrogate(value):
    return any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def value_note(value):
    return panel_spec._short_json_value(value, 40)


def check_rule_text(shown, field, value, allow_empty=False):
    if not isinstance(value, str):
        raise FitError(
            f"{shown}: {field} must be text (got {value_note(value)})"
        )
    if not allow_empty and not value.strip():
        raise FitError(f"{shown}: {field} must be non-empty text")
    if has_control(value):
        raise FitError(
            f"{shown}: {field} contains control characters"
        )
    if has_surrogate(value):
        raise FitError(
            f"{shown}: {field} contains a lone surrogate"
        )
    return value


def load_fit_rules(root):
    """Return the validated lettering fit rules, or raise FitError."""
    shown = FIT_RULES_REL.as_posix()
    if panel_spec.has_symlink_component(root, FIT_RULES_REL):
        raise FitError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    text, error = panel_spec.safe_read_text(root, FIT_RULES_REL)
    if error:
        raise FitError(error)
    try:
        data = json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise FitError(f"{shown}: invalid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise FitError(
            f"{shown}: must be a JSON object (got {value_note(data)})"
        )
    allowed = data.get("allowed_font_sizes_pt")
    if not isinstance(allowed, list) or not allowed:
        raise FitError(
            f"{shown}: allowed_font_sizes_pt must be a non-empty list of "
            f"positive numbers (got {value_note(allowed)})"
        )
    for value in allowed:
        if not is_number(value):
            raise FitError(
                f"{shown}: allowed_font_sizes_pt value {value_note(value)} "
                "must be a positive number"
            )
        if float(value) > MAX_FONT_SIZE_PT:
            raise FitError(
                f"{shown}: allowed_font_sizes_pt value {fmt_num(value)} is "
                f"too large (max {fmt_num(MAX_FONT_SIZE_PT)}) (got "
                f"{value_note(value)})"
            )
    allowed = [float(size) for size in allowed]
    for index in range(len(allowed) - 1):
        if allowed[index] <= allowed[index + 1] + TOL:
            raise FitError(
                f"{shown}: allowed_font_sizes_pt must be largest first with "
                f"no duplicates (got {value_note(data.get('allowed_font_sizes_pt'))})"
            )
    minimum = data.get("minimum_font_size_pt")
    if not is_number(minimum):
        raise FitError(
            f"{shown}: minimum_font_size_pt must be a positive number "
            f"(got {value_note(minimum)})"
        )
    if float(minimum) > MAX_FONT_SIZE_PT:
        raise FitError(
            f"{shown}: minimum_font_size_pt {fmt_num(minimum)} is too large "
            f"(max {fmt_num(MAX_FONT_SIZE_PT)}) (got {value_note(minimum)})"
        )
    step = data.get("step_pt")
    if not is_number(step):
        raise FitError(
            f"{shown}: step_pt must be a positive number "
            f"(got {value_note(step)})"
        )
    if float(step) > MAX_FONT_SIZE_PT:
        raise FitError(
            f"{shown}: step_pt {fmt_num(step)} is too large "
            f"(max {fmt_num(MAX_FONT_SIZE_PT)}) (got {value_note(step)})"
        )
    minimum = float(minimum)
    step = float(step)
    if abs(minimum - allowed[-1]) > TOL:
        raise FitError(
            f"{shown}: minimum_font_size_pt ({fmt_num(minimum)}) must equal "
            f"the smallest allowed size ({fmt_num(allowed[-1])})"
        )
    for index in range(len(allowed) - 1):
        gap = allowed[index] - allowed[index + 1]
        if gap < step - TOL:
            raise FitError(
                f"{shown}: allowed_font_sizes_pt steps are smaller than "
                f"step_pt ({fmt_num(step)}) (got {value_note(data.get('allowed_font_sizes_pt'))})"
            )
        multiples = gap / step
        if abs(multiples - round(multiples)) > 1e-6:
            raise FitError(
                f"{shown}: allowed_font_sizes_pt steps must be multiples of "
                f"step_pt ({fmt_num(step)}) (got {value_note(data.get('allowed_font_sizes_pt'))})"
            )
    status = check_rule_text(shown, "status", data.get("status", ""))
    owner = check_rule_text(shown, "owner", data.get("owner", ""), allow_empty=True)
    placeholder_fields = data.get("placeholder_fields", [])
    if not isinstance(placeholder_fields, list) or not all(
        isinstance(item, str) for item in placeholder_fields
    ):
        raise FitError(
            f"{shown}: placeholder_fields must be a list of field names "
            f"(got {value_note(placeholder_fields)})"
        )
    for item in placeholder_fields:
        check_rule_text(shown, "placeholder_fields item", item, allow_empty=True)
    note = check_rule_text(shown, "note", data.get("note", ""), allow_empty=True)
    return {
        "version": data.get("version", 1),
        "status": status.strip(),
        "owner": owner.strip(),
        "note": note.strip(),
        "placeholder_fields": list(placeholder_fields),
        "allowed_font_sizes_pt": allowed,
        "minimum_font_size_pt": minimum,
        "step_pt": step,
    }


def rules_summary(fit_rules):
    """Return the rules as plain data for reports and JSON."""
    return {
        "source": FIT_RULES_REL.as_posix(),
        "status": fit_rules["status"],
        "owner": fit_rules["owner"],
        "note": fit_rules["note"],
        "placeholder_fields": list(fit_rules["placeholder_fields"]),
        "allowed_font_sizes_pt": [
            number_out(size) for size in fit_rules["allowed_font_sizes_pt"]
        ],
        "minimum_font_size_pt": number_out(
            fit_rules["minimum_font_size_pt"]
        ),
        "step_pt": number_out(fit_rules["step_pt"]),
    }


def number_out(value):
    value = float(value)
    if value.is_integer():
        return int(value)
    return round(value, 4)


def capacity_at(panel_rules, shape, fit_rules, size, box=None):
    """Return (characters per line, lines allowed) at one font size.

    The base capacity comes from the panel shape in spec/panel_rules.json.
    The panel text box height in millimetres sets the base line height, so a
    smaller font size fits more lines and more characters per line.
    """
    if isinstance(box, dict):
        width = box.get("w")
        height = box.get("h")
        if not is_number(width) or not is_number(height):
            raise FitError("panel text box must have a positive size")
    base_size = float(fit_rules["allowed_font_sizes_pt"][0])
    base_chars, base_lines = panel_spec.shape_lettering_box(
        panel_rules, shape
    )
    scale = base_size / float(size)
    chars = max(1, int(math.floor(base_chars * scale + TOL)))
    lines = max(1, int(math.floor(base_lines * scale + TOL)))
    return chars, lines


def wrap_words(value, width):
    """Wrap words at width without cutting a word.

    Returns the wrapped lines, the end offset of each line in the original
    value, the longest word length and the count of words that cannot fit
    on one line at this width.
    """
    spans = [(match.start(), match.end()) for match in WORD_RE.finditer(value)]
    words = [value[start:end] for start, end in spans]
    lines = []
    breaks = []
    current = []
    current_len = 0
    too_long = 0
    longest = 0

    def flush(word_index):
        nonlocal current, current_len
        if not current:
            return
        lines.append(" ".join(current))
        breaks.append(spans[word_index][1])
        current = []
        current_len = 0

    for index, word in enumerate(words):
        length = len(word)
        if length > longest:
            longest = length
        if length > width:
            too_long += 1
            flush(index - 1 if current else index)
            lines.append(word)
            breaks.append(spans[index][1])
            continue
        if not current:
            current = [word]
            current_len = length
        elif current_len + 1 + length <= width:
            current.append(word)
            current_len += 1 + length
        else:
            flush(index - 1)
            current = [word]
            current_len = length
    flush(len(words) - 1)
    return {
        "lines": lines,
        "line_breaks": breaks,
        "longest_word": longest,
        "too_long_words": too_long,
    }


def evaluate_size(
    entries, shape, panel_rules, fit_rules, size, box
):
    chars, allowed_lines = capacity_at(
        panel_rules, shape, fit_rules, size, box
    )
    lines = []
    field_lines = []
    field_breaks = []
    too_long = 0
    longest = 0
    for entry in entries:
        wrapped = wrap_words(entry["text"], chars)
        lines.extend(wrapped["lines"])
        field_lines.append(wrapped["lines"])
        field_breaks.append(wrapped["line_breaks"])
        too_long += wrapped["too_long_words"]
        if wrapped["longest_word"] > longest:
            longest = wrapped["longest_word"]
    line_count = len(lines)
    fits = too_long == 0 and line_count <= allowed_lines
    return {
        "fits": fits,
        "font_size_pt": number_out(size),
        "characters_per_line": chars,
        "lines_allowed": allowed_lines,
        "lines": lines,
        "field_lines": field_lines,
        "line_breaks": field_breaks,
        "line_count": line_count,
        "too_long_words": too_long,
        "longest_word": longest,
    }


def validate_entries(entries, prefix=""):
    """Return checked entries or raise FitError with one plain line."""
    if not isinstance(entries, (list, tuple)):
        raise FitError(
            f"{prefix}panel entries must be a list "
            f"(got {value_note(entries)})"
        )
    checked = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise FitError(
                f"{prefix}panel entry {index} is not an object "
                f"(got {value_note(entry)})"
            )
        label = entry.get("label")
        if not isinstance(label, str) or not label.strip():
            raise FitError(
                f"{prefix}panel entry {index} label must be non-empty text "
                f"(got {value_note(label)})"
            )
        if has_control(label):
            raise FitError(
                f"{prefix}panel entry {index} label contains control "
                "characters"
            )
        if has_surrogate(label):
            raise FitError(
                f"{prefix}panel entry {index} label contains a lone surrogate"
            )
        if "text" not in entry:
            raise FitError(
                f"{prefix}panel entry {index} text is missing"
            )
        text = entry.get("text")
        if not isinstance(text, str):
            raise FitError(
                f"{prefix}panel entry {index} text must be text "
                f"(got {value_note(text)})"
            )
        if not text.strip():
            raise FitError(f"{prefix}panel text is empty")
        if has_control(text):
            raise FitError(
                f"{prefix}panel text contains control characters"
            )
        if has_surrogate(text):
            raise FitError(
                f"{prefix}panel text contains a lone surrogate"
            )
        if len(text) > MAX_TEXT_CHARS:
            raise FitError(
                f"{prefix}panel text is too long ({len(text)} characters; "
                f"max {MAX_TEXT_CHARS})"
            )
        checked.append({"label": label.strip(), "text": text})
    return checked


def overflow_mm_for(overflow_lines, box, lines_allowed):
    if overflow_lines <= 0 or not isinstance(box, dict) or lines_allowed <= 0:
        return 0.0
    height = float(box["h"])
    return round(overflow_lines * height / float(lines_allowed), 3)


def fit_panel(entries, shape, panel_rules, fit_rules, box=None, context=None):
    """Fit one panel's lettering. Return the computed fit fields.

    entries is a list of {"label": ..., "text": ...} maps in authored order.
    """
    prefix = f"{context}: " if context else ""
    entries = validate_entries(entries, prefix)
    if not isinstance(panel_rules, dict):
        raise FitError(
            f"{prefix}panel rules must be an object "
            f"(got {value_note(panel_rules)})"
        )
    shapes = panel_rules.get("allowed_shapes")
    if not isinstance(shapes, dict) or shape not in shapes:
        raise FitError(
            f"{prefix}panel shape {value_note(shape)} is not in "
            "spec/panel_rules.json"
        )
    if box is not None:
        if not isinstance(box, dict):
            raise FitError(
                f"{prefix}panel text box must be an object "
                f"(got {value_note(box)})"
            )
        if not is_number(box.get("w")) or not is_number(box.get("h")):
            raise FitError(
                f"{prefix}panel text box must have a positive size "
                f"(got width {value_note(box.get('w'))}, height "
                f"{value_note(box.get('h'))})"
            )
    allowed = fit_rules["allowed_font_sizes_pt"]
    minimum = float(fit_rules["minimum_font_size_pt"])
    step = float(fit_rules["step_pt"])
    words = sum(len(entry["text"].split()) for entry in entries)
    characters = sum(len(entry["text"]) for entry in entries)

    chosen = None
    chosen_result = None
    for size in allowed:
        result = evaluate_size(
            entries, shape, panel_rules, fit_rules, size, box
        )
        if result["fits"]:
            chosen = float(size)
            chosen_result = result
            break

    if chosen is not None:
        base_size = float(allowed[0])
        shrunk = chosen < base_size - TOL
        status = STATUS_SHRUNK if shrunk else STATUS_FIT
        chosen_result.update(
            {
                "status": status,
                "shrunk": shrunk,
                "smallest_font_size_pt": None,
                "overflow_lines": 0,
                "overflow_mm": 0.0,
                "reason": None,
            }
        )
    else:
        chosen = minimum
        chosen_result = evaluate_size(
            entries, shape, panel_rules, fit_rules, minimum, box
        )
        smallest = None
        size = round(minimum - step, 6)
        steps = 0
        while size >= 1.0 - TOL and steps < MAX_SEARCH_STEPS:
            result = evaluate_size(
                entries, shape, panel_rules, fit_rules, size, box
            )
            if result["fits"]:
                smallest = number_out(size)
                break
            size = round(size - step, 6)
            steps += 1
        overflow_lines = max(
            0, chosen_result["line_count"] - chosen_result["lines_allowed"]
        )
        if chosen_result["too_long_words"] and overflow_lines == 0:
            overflow_lines = 1
        if smallest is not None:
            reason = (
                f"needs {fmt_num(smallest)} pt, below the "
                f"{fmt_num(minimum)} pt minimum"
            )
        else:
            reason = (
                "a word is too long for the panel at any size down to 1 pt"
            )
        chosen_result.update(
            {
                "status": STATUS_CANNOT_FIT,
                "shrunk": True,
                "smallest_font_size_pt": smallest,
                "overflow_lines": overflow_lines,
                "overflow_mm": overflow_mm_for(
                    overflow_lines, box, chosen_result["lines_allowed"]
                ),
                "reason": reason,
            }
        )

    chosen_result["words"] = words
    chosen_result["characters"] = characters
    return chosen_result


def sort_findings(findings):
    """Most severe first: cannot fit, then shrunk; smallest size first."""
    rank = {STATUS_CANNOT_FIT: 0, STATUS_SHRUNK: 1}
    return sorted(
        findings,
        key=lambda item: (
            rank.get(item["status"], 2),
            0
            if item["status"] == STATUS_CANNOT_FIT
            and item["smallest_font_size_pt"] is None
            else 1,
            item["smallest_font_size_pt"]
            if item["smallest_font_size_pt"] is not None
            else 0,
            -float(item["overflow_mm"]),
            item["font_size_pt"],
            item["issue"],
            item["page"],
            item["panel"],
        ),
    )


def render_report(report):
    rules = report["rules"]
    summary = report["summary"]
    lines = [
        "# Lettering fit",
        "",
        "This file is generated by `python scripts/preflight.py` from the",
        "current book files. Do not edit it by hand.",
        "",
        f"Rules: `{rules['source']}` (status: {rules['status']}, owner: "
        f"{rules['owner'] or 'unset'}).",
        f"Allowed font sizes: {short_values(rules['allowed_font_sizes_pt'])} pt"
        f" ({PLACEHOLDER}).",
        f"Minimum font size: {fmt_num(rules['minimum_font_size_pt'])} pt"
        f" ({PLACEHOLDER}).",
        f"Step: {fmt_num(rules['step_pt'])} pt ({PLACEHOLDER}).",
        "",
        "The fit pass tries the largest allowed font size first and re-wraps",
        "the words at that size. When the text is too wide or too tall it",
        "steps down the allowed list and re-wraps. It never cuts or rewrites",
        "a word and never changes a line of dialogue. A panel that still",
        "does not fit at the minimum size is a finding for Jermont.",
        "",
        f"Panels checked: {summary['panels']}; fit first time: "
        f"{summary['fit']}; shrunk: {summary['shrunk']}; cannot fit: "
        f"{summary['cannot_fit']}",
        "",
        "## Findings (most severe first)",
        "",
        "| Result | Panel id | Issue | Page | Panel | Words | Characters | "
        "Font size pt | Smallest size needed pt | Lines | Lines allowed | "
        "Overflow mm |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | "
        "--- | --- |",
    ]
    findings = report["findings"]
    if not findings:
        lines.append(
            "| none | - | - | - | - | 0 | 0 | - | - | 0 | 0 | 0.00 |"
        )
    for item in findings:
        smallest = item["smallest_font_size_pt"]
        smallest_text = "-" if smallest is None else fmt_num(smallest)
        lines.append(
            f"| {item['status'].upper()} | {item['panel_id']} | "
            f"{item['issue']} | {item['page']} | {item['panel']} | "
            f"{item['words']} | {item['characters']} | "
            f"{fmt_num(item['font_size_pt'])} | {smallest_text} | "
            f"{item['line_count']} | {item['lines_allowed']} | "
            f"{float(item['overflow_mm']):.2f} |"
        )
    lines.extend(
        [
            "",
            "## Placeholder values for Jermont",
            "",
            "The allowed font size list, the minimum size and the step in",
            f"`{rules['source']}` are {PLACEHOLDER} numbers, not final",
            "decisions. Jermont sets them.",
            "",
        ]
    )
    return "\n".join(lines)


def summarize(panels):
    return {
        "panels": len(panels),
        "fit": sum(1 for item in panels if item["status"] == STATUS_FIT),
        "shrunk": sum(1 for item in panels if item["status"] == STATUS_SHRUNK),
        "cannot_fit": sum(
            1 for item in panels if item["status"] == STATUS_CANNOT_FIT
        ),
    }


def build_findings(panels):
    findings = []
    for item in panels:
        if item["status"] not in (STATUS_SHRUNK, STATUS_CANNOT_FIT):
            continue
        findings.append(
            {
                "issue": item["issue"],
                "page": item["page"],
                "panel": item["panel"],
                "panel_id": item["panel_id"],
                "status": item["status"],
                "words": item["words"],
                "characters": item["characters"],
                "font_size_pt": item["font_size_pt"],
                "smallest_font_size_pt": item["smallest_font_size_pt"],
                "line_count": item["line_count"],
                "lines_allowed": item["lines_allowed"],
                "overflow_mm": item["overflow_mm"],
            }
        )
    return sort_findings(findings)


def preflight_view(panels):
    """Return panel fit data with no story text, for docs/preflight.json."""
    return [
        {
            "issue": item["issue"],
            "page": item["page"],
            "panel": item["panel"],
            "panel_id": item["panel_id"],
            "shape": item["shape"],
            "font_size_pt": item["font_size_pt"],
            "lines": item["line_count"],
            "line_count": item["line_count"],
            "line_breaks": item["line_breaks"],
            "shrunk": item["shrunk"],
            "fits": item["fits"],
            "status": item["status"],
            "smallest_font_size_pt": item["smallest_font_size_pt"],
            "words": item["words"],
            "characters": item["characters"],
            "overflow_mm": item["overflow_mm"],
        }
        for item in panels
    ]


def print_usage():
    print("Usage: python scripts/lettering_fit.py")
    print("")
    print("Runs the lettering fit pass on the book, writes docs/lettering.md")
    print("and docs/lettering.json, and prints the counts and findings.")
    print("Rules come from spec/lettering_fit.json. Placeholder numbers for")
    print("Jermont: the allowed font size list, the minimum size and the step.")


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args in (["-h"], ["--help"]):
        print_usage()
        return 0
    if args:
        print(
            f"Error: unexpected argument '{panel_spec.short_arg(args[0])}'"
        )
        return 1
    import preflight  # local import: preflight imports this module
    try:
        root = Path.cwd()
        result = preflight.run_fit_pass(root)
        print(
            f"Lettering fit: panels {result['summary']['panels']}; fit first "
            f"time {result['summary']['fit']}; shrunk "
            f"{result['summary']['shrunk']}; cannot fit "
            f"{result['summary']['cannot_fit']}"
        )
        for item in result["findings"]:
            smallest = item["smallest_font_size_pt"]
            smallest_text = "-" if smallest is None else fmt_num(smallest)
            print(
                f"{item['status'].upper()}: {item['issue']} page "
                f"{item['page']} panel {item['panel']} "
                f"({item['panel_id']}): {item['words']} words, "
                f"{item['characters']} characters, font size "
                f"{fmt_num(item['font_size_pt'])} pt, smallest size needed "
                f"{smallest_text} pt, overflow {item['overflow_mm']:.2f} mm"
            )
        print(f"Wrote {REPORT_REL.as_posix()}")
        print(f"Wrote {DATA_REL.as_posix()}")
        return 1 if result["summary"]["cannot_fit"] else 0
    except (FitError, preflight.PreflightError) as exc:
        print(f"Error: {exc}")
        return 1
    except Exception as exc:
        print(f"Error: {exc.__class__.__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
