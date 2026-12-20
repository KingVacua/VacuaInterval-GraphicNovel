#!/usr/bin/env python3
"""Check that lettering matches the panels the issue script asks to letter.

File shape: one file per issue, lettering/issue-NN.md, with one entry per panel:

# Lettering: issue-01

## Page 1
### Panel 2
- Balloons: Placeholder line.
- Captions: Placeholder caption.
- SFX: Placeholder sound.

An entry is a "### Panel N" heading under a "## Page N" heading. The checker
checks presence, duplicate ids, empty lines and line length (max 200 characters
per lettering field). It also measures each caption, balloon, dialogue and SFX
line against the panel lettering box from spec/panel_rules.json, the same box
the layout sheet uses: the panel shape sets the characters per line and the
line count, and the panel box must stay inside the safe margin. A word longer
than the line width and text that needs more lines than the box holds are
refused. Entries that are not in layout sheet reading order give one warning
line, not a refusal. The checker prints one summary line with the counts and
the fullest box. It does not judge the words.
"""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import layout_sheet  # noqa: E402
import panel_spec  # noqa: E402

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
PAGE_LIKE_RE = re.compile(r"^##\s+Page(?![A-Za-z])")
PANEL_LIKE_RE = re.compile(r"^###\s+Panel(?![A-Za-z])")
HEADING_RE = re.compile(r"^#{1,6}\s")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")
LETTERING_TITLE_RE = re.compile(r"^#\s+Lettering:\s*issue-[0-9]+\s*$")
MAX_LETTERING_VALUE = 200
RULES_REL = Path("spec/panel_rules.json")
LETTERING_LABELS = {
    "balloons",
    "balloon",
    "captions",
    "caption",
    "sfx",
    "dialogue",
    "fonts",
}
BALLOON_LABELS = {"balloons", "balloon", "dialogue"}
CAPTION_LABELS = {"captions", "caption"}
FIT_LABELS = BALLOON_LABELS | CAPTION_LABELS | {"sfx"}


def script_requirements_text(text):
    """Return (panels, needs): panels by page, and lettering fields per panel."""
    panels = {}
    needs = {}
    page = None
    panel = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            panel = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            panel = int(panel_match.group(1))
            panels.setdefault(page, set()).add(panel)
            needs[(page, panel)] = set()
            continue
        if HEADING_RE.match(line):
            panel = None
            continue
        if panel is not None:
            field_match = FIELD_RE.match(line)
            if not field_match:
                continue
            label = field_match.group(1).strip().lower()
            value = field_match.group(2).strip()
            if not value:
                continue
            if label.startswith("dialogue"):
                needs[(page, panel)].add("dialogue")
            elif label == "caption":
                needs[(page, panel)].add("caption")
            elif label == "sfx":
                needs[(page, panel)].add("sfx")
    return panels, needs


def script_requirements(path):
    """Return (panels, needs): panels by page, and lettering fields per panel."""
    path = Path(path)
    try:
        if panel_spec.has_symlink_component(Path("."), path):
            return {}, {}
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}, {}
    return script_requirements_text(text)


def lettering_entries(path):
    """Return the (page, panel) entries in one lettering file."""
    path = Path(path)
    try:
        if panel_spec.has_symlink_component(Path("."), path):
            return []
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    entries = []
    page = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            entries.append((page, int(panel_match.group(1))))
    return entries


def page_text(page):
    return "unknown" if page is None else str(page)


def rules_base(root):
    """Return (base, path) for spec/panel_rules.json for this run."""
    root_path = Path(root)
    if (root_path / RULES_REL).exists() or panel_spec.has_symlink_component(
        root_path, RULES_REL
    ):
        return root_path, RULES_REL
    script_root = Path(__file__).resolve().parent.parent
    if script_root != root_path.resolve():
        return script_root, script_root / RULES_REL
    return root_path, RULES_REL


def load_panel_rules(root, errors):
    """Return the parsed panel rules, or None after one plain error line."""
    base, path = rules_base(root)
    if panel_spec.has_symlink_component(base, path):
        errors.append(
            "spec/panel_rules.json: path is a symlink; refusing to read "
            "outside the repo"
        )
        return None
    text, error = panel_spec.safe_read_text(base, path)
    if error:
        shown = RULES_REL.as_posix()
        raw = path.as_posix()
        if raw != shown and error.startswith(raw):
            error = shown + error[len(raw):]
        errors.append(error)
        return None
    try:
        data = json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        errors.append(f"spec/panel_rules.json: invalid JSON: {exc}")
        return None
    problems = panel_spec.validate_panel_rules(data)
    if problems:
        errors.append("spec/panel_rules.json: " + "; ".join(problems))
        return None
    return data


def default_shape_for(rules, panel_count):
    mapping = rules["default_shape_by_panel_count"]
    value = mapping.get(str(panel_count), mapping.get("many"))
    if value is None:
        return None
    return panel_spec._lookup_shape(rules, value)


def layout_boxes(script_file, text, rules, errors):
    """Return (boxes, order) for the layout sheet panels in reading order."""
    shown = script_file.as_posix()
    pages = panel_spec.parse_sheet_pages(text, rules, script_file)
    boxes = {}
    order = []
    for page in pages:
        page_number = page["number"]
        panels = page["panels"]
        if page_number is None:
            continue
        default_shape = default_shape_for(rules, len(panels))
        for position, panel in enumerate(panels):
            panel_number = panel["number"]
            if panel_number is None:
                continue
            raw_shape = panel["shape"]
            if raw_shape:
                shape = panel_spec._lookup_shape(rules, raw_shape)
                if shape is None:
                    errors.append(
                        f"{shown}: Page {page_number} Panel {panel_number}: "
                        f"shape '{panel_spec.short_arg(raw_shape)}' is not in "
                        "spec/panel_rules.json"
                    )
                    continue
            else:
                if default_shape is None:
                    errors.append(
                        f"{shown}: Page {page_number} Panel {panel_number}: "
                        "default_shape_by_panel_count has no shape for "
                        f"{len(panels)} panels"
                    )
                    continue
                shape = default_shape
            characters_per_line, lines = panel_spec.shape_lettering_box(
                rules, shape
            )
            key = (page_number, panel_number)
            if key in boxes:
                continue
            boxes[key] = {
                "page": page_number,
                "panel": panel_number,
                "position": position,
                "panel_count": len(panels),
                "shape": shape,
                "characters_per_line": characters_per_line,
                "lines": lines,
            }
            order.append(key)
    return boxes, order


def margin_in_rem(rules):
    margin = rules.get("safe_margin", {})
    value = margin.get("value")
    unit = margin.get("unit")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    unit_key = str(unit).strip().lower()
    if unit_key == "rem":
        return float(value), value, unit
    if unit_key == "px":
        return (
            float(value) / float(layout_sheet.ROOT_FONT_PX),
            value,
            unit,
        )
    return None


def margin_bad_positions(panel_count, rules):
    margin = margin_in_rem(rules)
    if margin is None:
        return set()
    margin_rem = margin[0]
    page_width = float(layout_sheet.PAGE_MAX_REM)
    padding = float(layout_sheet.PAGE_PADDING_REM)
    gap = float(layout_sheet.PANEL_GAP_REM)
    min_col = float(layout_sheet.PANEL_MIN_REM)
    content = page_width - 2.0 * padding
    if content <= 0 or min_col <= 0 or gap < 0:
        return set()
    capacity = max(1, int((content + gap) // (min_col + gap)))
    columns = max(1, min(panel_count, capacity))
    cell_width = (content - (columns - 1) * gap) / columns
    bad = set()
    for index in range(panel_count):
        column = index % columns
        x = padding + column * (cell_width + gap)
        if (
            x < margin_rem - 1e-9
            or x + cell_width > page_width - margin_rem + 1e-9
        ):
            bad.add(index)
    return bad


def wrapped_line_count(words, width):
    lines = 1
    current = 0
    for word in words:
        length = len(word)
        if current == 0:
            current = length
        elif current + 1 + length <= width:
            current += 1 + length
        else:
            lines += 1
            current = length
    return lines


def measure_blocks(blocks, boxes, lettering_file, issue, errors, stats):
    shown = lettering_file.as_posix()
    for block in blocks:
        key = (block["page"], block["panel"])
        box = boxes.get(key)
        context = (
            f"{shown}: {issue} page {page_text(block['page'])} "
            f"panel {block['panel']}"
        )
        for raw_label, value, _line_no in block["fields"]:
            lowered = raw_label.lower()
            if lowered not in FIT_LABELS:
                continue
            if lowered in BALLOON_LABELS:
                stats["balloons"] += 1
            elif lowered in CAPTION_LABELS:
                stats["captions"] += 1
            if box is None:
                continue
            if (
                not value
                or panel_spec._has_control(value)
                or len(value) > MAX_LETTERING_VALUE
            ):
                continue
            width = box["characters_per_line"]
            words = value.split()
            long_word = next(
                (word for word in words if len(word) > width), None
            )
            if long_word is not None:
                errors.append(
                    f"{context}: {raw_label} word is too long "
                    f"({len(long_word)} characters; max {width} per line)"
                )
                continue
            lines = wrapped_line_count(words, width)
            limit = box["lines"]
            if lines > limit:
                errors.append(
                    f"{context}: {raw_label} text needs {lines} lines; "
                    f"the box holds {limit} lines at {width} characters "
                    "per line"
                )
                continue
            fraction = lines / limit
            position = (issue, key[0], key[1])
            fullest = stats["fullest"]
            if (
                fullest is None
                or fraction > fullest["fraction"] + 1e-12
                or (
                    abs(fraction - fullest["fraction"]) <= 1e-12
                    and position < fullest["position"]
                )
            ):
                stats["fullest"] = {
                    "fraction": fraction,
                    "lines": lines,
                    "limit": limit,
                    "page": key[0],
                    "panel": key[1],
                    "issue": issue,
                    "position": position,
                }


def reading_order_problem(blocks, boxes, order, lettering_file, issue):
    positions = {key: index for index, key in enumerate(order)}
    seen = set()
    highest = None
    for block in blocks:
        key = (block["page"], block["panel"])
        if key in seen:
            continue
        seen.add(key)
        if key not in boxes:
            continue
        position = positions[key]
        if highest is not None and position < highest[0]:
            first = highest[1]
            return (
                f"{lettering_file.as_posix()}: {issue}: reading order "
                "differs from the layout sheet: "
                f"page {key[0]} panel {key[1]} is listed after "
                f"page {first[0]} panel {first[1]}"
            )
        if highest is None or position > highest[0]:
            highest = (position, key)
    return None


def summary_line(stats):
    text = (
        f"Summary: panels checked: {stats['panels']}; "
        f"balloons: {stats['balloons']}; "
        f"captions: {stats['captions']}; "
    )
    fullest = stats["fullest"]
    if fullest is None:
        return text + "fullest box: none"
    return (
        text
        + f"fullest box: {fullest['issue']} page {fullest['page']} "
        f"panel {fullest['panel']}, {fullest['lines']}/{fullest['limit']} "
        f"lines ({fullest['fraction']:.3f} of its limit)"
    )


def parse_lettering_text(text, shown, issue):
    """Return (blocks, errors) for one lettering file."""
    errors = []
    blocks = []
    lines = text.splitlines()
    first = next((line.strip() for line in lines if line.strip()), "")
    if not LETTERING_TITLE_RE.match(first):
        errors.append(
            f"{shown}: Lettering heading is missing; "
            "expected '# Lettering: issue-NN'"
        )

    page = None
    current = None
    seen = set()
    for line_no, line in enumerate(lines, start=1):
        if PAGE_LIKE_RE.match(line):
            if not PAGE_RE.match(line):
                errors.append(
                    f"{shown}: line {line_no}: Page field is malformed in "
                    "lettering file; expected '## Page N'"
                )
                page = None
                current = None
                continue
            page = int(PAGE_RE.match(line).group(1))
            current = None
            continue
        if PANEL_LIKE_RE.match(line):
            match = PANEL_RE.match(line)
            if not match:
                errors.append(
                    f"{shown}: line {line_no}: Panel field is malformed in "
                    "lettering file; expected '### Panel N'"
                )
                current = None
                continue
            panel = int(match.group(1))
            if page is None:
                errors.append(
                    f"{shown}: {issue} page {page_text(page)} panel {panel}: "
                    "Panel field appears before any Page"
                )
                current = None
                continue
            key = (page, panel)
            if key in seen:
                errors.append(
                    f"{shown}: {issue} page {page} panel {panel}: "
                    "duplicate lettering panel id"
                )
            else:
                seen.add(key)
            current = {
                "page": page,
                "panel": panel,
                "line": line_no,
                "fields": [],
            }
            blocks.append(current)
            continue
        if HEADING_RE.match(line):
            current = None
            continue
        if current is not None:
            field_match = FIELD_RE.match(line)
            if field_match:
                raw_label = field_match.group(1).strip()
                value = field_match.group(2).strip()
                current["fields"].append((raw_label, value, line_no))

    for block in blocks:
        page = block["page"]
        panel = block["panel"]
        context = f"{shown}: {issue} page {page_text(page)} panel {panel}"
        if not block["fields"]:
            errors.append(f"{context}: empty lettering entry")
            continue
        for raw_label, value, line_no in block["fields"]:
            if (
                not raw_label
                or panel_spec._has_control(raw_label)
                or panel_spec._has_non_ascii(raw_label)
            ):
                errors.append(
                    f"{context}: line {line_no}: lettering field "
                    f"{raw_label!r} contains unsupported characters"
                )
                continue
            lowered = raw_label.lower()
            if lowered not in LETTERING_LABELS:
                errors.append(
                    f"{context}: line {line_no}: unknown lettering field "
                    f"'{raw_label}'"
                )
                continue
            if not value:
                errors.append(f"{context}: empty {raw_label} line")
                continue
            if panel_spec._has_control(value):
                errors.append(
                    f"{context}: {raw_label} field contains control characters"
                )
                continue
            if len(value) > MAX_LETTERING_VALUE:
                errors.append(
                    f"{context}: {raw_label} field is too long "
                    f"({len(value)} characters; max {MAX_LETTERING_VALUE})"
                )

    return blocks, errors


def main():
    argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/lettering_check.py")
        return
    if argv:
        print(f"Error: unexpected argument '{argv[0]}'")
        sys.exit(1)

    root = Path(".")
    script_dir = root / "script"
    lettering_dir = root / "lettering"
    errors = []
    warnings = []
    stats = {"panels": 0, "balloons": 0, "captions": 0, "fullest": None}
    rules = load_panel_rules(root, errors)

    script_states = {}
    if panel_spec.has_symlink_component(root, script_dir):
        errors.append(
            "script: folder is a symlink; refusing to read outside the repo"
        )
    elif not script_dir.is_dir():
        errors.append("script/: folder is missing")
    elif panel_spec.is_unreadable_dir(script_dir):
        errors.append("script/: cannot read folder: permission denied")
    else:
        try:
            script_children = sorted(script_dir.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            errors.append(
                f"script/: cannot read folder: {exc.strerror or exc}"
            )
            script_children = []
        for issue_dir in script_children:
            if issue_dir.name == ".gitkeep" or issue_dir.name.startswith("."):
                continue
            if issue_dir.is_symlink():
                script_states[issue_dir.name] = (
                    "error",
                    f"{issue_dir.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo",
                )
                continue
            if not issue_dir.is_dir():
                continue
            if panel_spec.is_unreadable_dir(issue_dir):
                script_states[issue_dir.name] = (
                    "error",
                    f"{issue_dir.as_posix()}: cannot read folder: "
                    "permission denied",
                )
                continue
            try:
                entries = [
                    p for p in issue_dir.iterdir() if p.name != ".gitkeep"
                ]
            except OSError as exc:
                script_states[issue_dir.name] = (
                    "error",
                    f"{issue_dir.as_posix()}: cannot read folder: "
                    f"{exc.strerror or exc}",
                )
                continue
            if not entries:
                continue
            script_file = issue_dir / "script.md"
            if panel_spec.has_symlink_component(root, script_file):
                script_states[issue_dir.name] = (
                    "error",
                    f"{script_file.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo",
                )
                continue
            if not script_file.exists():
                script_states[issue_dir.name] = (
                    "error",
                    f"{script_file.as_posix()}: is not found",
                )
                continue
            if not script_file.is_file():
                script_states[issue_dir.name] = (
                    "error",
                    f"{script_file.as_posix()}: not a regular file",
                )
                continue
            text, error = panel_spec.safe_read_text(root, script_file)
            if error:
                script_states[issue_dir.name] = ("error", error)
            else:
                script_states[issue_dir.name] = ("ok", script_file, text)

    lettering_files = {}
    lettering_enabled = True
    if panel_spec.has_symlink_component(root, lettering_dir):
        errors.append(
            "lettering: folder is a symlink; refusing to read outside the repo"
        )
        lettering_enabled = False
    elif not lettering_dir.is_dir():
        errors.append("lettering/: folder is missing")
        lettering_enabled = False
    elif panel_spec.is_unreadable_dir(lettering_dir):
        errors.append("lettering/: cannot read folder: permission denied")
        lettering_enabled = False
    else:
        try:
            lettering_children = sorted(
                lettering_dir.iterdir(), key=lambda p: p.name
            )
        except OSError as exc:
            errors.append(
                f"lettering/: cannot read folder: {exc.strerror or exc}"
            )
            lettering_children = []
        for path in lettering_children:
            if path.is_symlink():
                errors.append(
                    f"{path.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo"
                )
                continue
            if (
                path.is_file()
                and path.suffix.lower() == ".md"
                and path.name.lower() != "readme.md"
            ):
                lettering_files[path.stem] = path

    for issue in sorted(
        set(script_states) | (set(lettering_files) if lettering_enabled else set())
    ):
        state = script_states.get(issue)
        lettering_file = lettering_files.get(
            issue, lettering_dir / f"{issue}.md"
        )
        if state is not None and state[0] == "error":
            errors.append(state[1])
            continue

        if state is None:
            if issue in lettering_files:
                text, error = panel_spec.safe_read_text(
                    root, lettering_file
                )
                if error:
                    errors.append(error)
                    continue
                blocks, problems = parse_lettering_text(
                    text, lettering_file.as_posix(), issue
                )
                errors.extend(problems)
                for block in blocks:
                    errors.append(
                        f"{lettering_file.as_posix()}: {issue} page "
                        f"{page_text(block['page'])} panel {block['panel']}: "
                        "extra lettering entry; panel does not exist in "
                        "script"
                    )
            continue

        script_file, text = state[1], state[2]
        errors.extend(panel_spec.validate_script_text(script_file, text))
        panels, needs = script_requirements_text(text)
        required = {key for key, labels in needs.items() if labels}
        entries = []
        blocks = []
        if lettering_enabled:
            if lettering_file.is_symlink():
                entries = []
            elif lettering_file.exists():
                lettering_text, error = panel_spec.safe_read_text(
                    root, lettering_file
                )
                if error:
                    errors.append(error)
                else:
                    blocks, problems = parse_lettering_text(
                        lettering_text, lettering_file.as_posix(), issue
                    )
                    errors.extend(problems)
                    entries = [
                        (block["page"], block["panel"]) for block in blocks
                    ]
        entry_keys = set(entries)

        boxes = {}
        order = []
        if rules is not None:
            boxes, order = layout_boxes(script_file, text, rules, errors)
            stats["panels"] += len(boxes)
            bad_by_count = {}
            margin = margin_in_rem(rules)
            for key in order:
                box = boxes[key]
                count = box["panel_count"]
                if count not in bad_by_count:
                    bad_by_count[count] = margin_bad_positions(count, rules)
                if box["position"] in bad_by_count[count] and margin is not None:
                    value = panel_spec._format_rule_number(margin[1])
                    errors.append(
                        f"{lettering_file.as_posix()}: {issue} page "
                        f"{key[0]} panel {key[1]}: panel box lands inside "
                        f"the {value} {margin[2]} safe margin"
                    )
            measure_blocks(
                blocks, boxes, lettering_file, issue, errors, stats
            )
            problem = reading_order_problem(
                blocks, boxes, order, lettering_file, issue
            )
            if problem:
                warnings.append(problem)

        for page, panel in sorted(required):
            if (page, panel) not in entry_keys:
                labels = ", ".join(sorted(needs[(page, panel)]))
                errors.append(
                    f"{lettering_file.as_posix()}: {issue} page {page} "
                    f"panel {panel}: missing lettering entry (script has "
                    f"{labels})"
                )

        ordered = sorted(
            entry_keys,
            key=lambda key: (
                -1 if key[0] is None else key[0],
                -1 if key[1] is None else key[1],
            ),
        )
        for page, panel in ordered:
            if page is None or panel not in panels.get(page, set()):
                errors.append(
                    f"{lettering_file.as_posix()}: {issue} page "
                    f"{page_text(page)} panel {panel}: extra lettering entry; "
                    "panel does not exist in script"
                )
            elif (page, panel) not in required:
                errors.append(
                    f"{lettering_file.as_posix()}: {issue} page {page} "
                    f"panel {panel}: extra lettering entry; script has no "
                    "speech, caption or SFX for this panel"
                )

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        sys.exit(1)
    for warning in warnings:
        print(f"Warning: {warning}")
    print("OK: lettering passed all checks")
    print(summary_line(stats))


if __name__ == "__main__":
    main()
