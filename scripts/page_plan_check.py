#!/usr/bin/env python3
"""Check the page plan before art is made.

Usage:
  python scripts/page_plan_check.py
  python scripts/page_plan_check.py --help

The page plan today lives in script/issue-NN/script.md: its "## Page N" and
"### Panel N" headings hold the page and panel numbers, and scripts/panel_spec.py
turns them into panel sizes. This check reads those headings, uses the existing
print fit code in scripts/print_check.py for panel sizes against
spec/print_rules.json, and refuses a broken plan with one plain FAIL line for
each fault. It writes no files and makes no network calls.
"""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402
import print_check  # noqa: E402

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
PAGE_LIKE_RE = re.compile(r"^##\s+Page(?![A-Za-z])")
PANEL_LIKE_RE = re.compile(r"^###\s+Panel(?![A-Za-z])")
PAGE_COUNT_RE = re.compile(r"^Page\s+count:\s*([0-9]+)\s*$")
MAX_ARG_CHARS = 4096


class PlanError(Exception):
    """One plain error line for bad input."""


def plain_text(value):
    return " ".join(str(value).split())


def short_arg(raw, limit=80):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def script_id_for(index):
    return f"p{index:02d}"


def _number(digits, maximum):
    if len(digits) > panel_spec.MAX_NUMBER_DIGITS:
        return None
    value = int(digits)
    if value < 1 or value > maximum:
        return None
    return value


def parse_plan_text(shown, text):
    """Return (pages, failures) for one script's page and panel headings."""
    failures = []
    pages = []
    current = None
    seen_pages = set()
    reported_skips = set()
    expected_page = 1
    declared_pages = None
    panel_index = 0

    for line_no, line in enumerate(text.splitlines(), start=1):
        if len(line) > panel_spec.MAX_LINE_CHARS:
            continue
        count_match = PAGE_COUNT_RE.match(line)
        if count_match and declared_pages is None:
            digits = count_match.group(1)
            if len(digits) <= panel_spec.MAX_NUMBER_DIGITS:
                value = int(digits)
                if value <= panel_spec.MAX_PAGES:
                    declared_pages = value
            continue
        if PAGE_LIKE_RE.match(line):
            match = PAGE_RE.match(line)
            if not match:
                failures.append(
                    f"FAIL: {shown}: line {line_no}: page heading has no "
                    "page number."
                )
                current = None
                continue
            number = _number(match.group(1), panel_spec.MAX_PAGE_NUMBER)
            if number is None:
                failures.append(
                    f"FAIL: {shown}: line {line_no}: page number "
                    f"{short_arg(match.group(1))} is not a whole number of "
                    f"1 or more (max {panel_spec.MAX_PAGE_NUMBER})."
                )
                current = None
                continue
            if number in seen_pages:
                failures.append(f"FAIL: {shown}: page {number} is repeated.")
            else:
                if number > expected_page:
                    for missing in range(expected_page, number):
                        key = (shown, missing)
                        if key not in reported_skips:
                            reported_skips.add(key)
                            failures.append(
                                f"FAIL: {shown}: page {missing} is skipped."
                            )
                elif number < expected_page:
                    failures.append(
                        f"FAIL: {shown}: page {number} is out of order."
                    )
                seen_pages.add(number)
                expected_page = max(expected_page, number + 1)
            current = {
                "number": number,
                "panels": [],
                "_seen_panels": set(),
                "_expected_panel": 1,
                "_panel_ids": {},
            }
            pages.append(current)
            continue

        if PANEL_LIKE_RE.match(line):
            if current is None:
                failures.append(
                    f"FAIL: {shown}: line {line_no}: panel appears before "
                    "any page."
                )
                continue
            match = PANEL_RE.match(line)
            if not match:
                failures.append(
                    f"FAIL: {shown}: page {current['number']} has a panel "
                    "with no script id."
                )
                current["panels"].append(
                    {"panel": None, "script_id": None}
                )
                continue
            number = _number(match.group(1), panel_spec.MAX_PANEL_NUMBER)
            if number is None:
                failures.append(
                    f"FAIL: {shown}: page {current['number']} has a panel "
                    "with no script id."
                )
                current["panels"].append(
                    {"panel": None, "script_id": None}
                )
                continue
            if number in current["_seen_panels"]:
                failures.append(
                    f"FAIL: {shown}: page {current['number']} panel "
                    f"{number} is repeated."
                )
                current["panels"].append(
                    {
                        "panel": number,
                        "script_id": current["_panel_ids"].get(number),
                    }
                )
                continue
            if number > current["_expected_panel"]:
                for missing in range(current["_expected_panel"], number):
                    failures.append(
                        f"FAIL: {shown}: page {current['number']} panel "
                        f"{missing} is skipped."
                    )
            elif number < current["_expected_panel"]:
                failures.append(
                    f"FAIL: {shown}: page {current['number']} panel "
                    f"{number} is out of order."
                )
            current["_seen_panels"].add(number)
            current["_expected_panel"] = max(
                current["_expected_panel"], number + 1
            )
            panel_index += 1
            script_id = script_id_for(panel_index)
            current["_panel_ids"][number] = script_id
            current["panels"].append(
                {"panel": number, "script_id": script_id}
            )
            continue

    if declared_pages is not None:
        for missing in range(1, declared_pages + 1):
            if missing in seen_pages:
                continue
            key = (shown, missing)
            if key in reported_skips:
                continue
            reported_skips.add(key)
            failures.append(f"FAIL: {shown}: page {missing} is skipped.")

    for page in pages:
        for private in ("_seen_panels", "_expected_panel", "_panel_ids"):
            page.pop(private, None)
    return pages, failures


def validate_plan_pages(shown, pages, print_rules):
    """Return (failures, total_panels) for parsed page entries."""
    failures = []
    total_panels = 0
    seen_script_ids = set()
    for page in pages:
        panels = page["panels"]
        if not panels:
            continue
        try:
            width, height = panel_spec.panel_pixel_size(len(panels))
        except ValueError as exc:
            failures.append(
                f"FAIL: {shown}: page {page['number']}: {exc}."
            )
            continue
        for panel in panels:
            panel["width"] = width
            panel["height"] = height
            total_panels += 1
            script_id = panel.get("script_id")
            if not script_id:
                continue
            if script_id in seen_script_ids:
                failures.append(
                    f"FAIL: {shown}: page {page['number']} panel "
                    f"{panel.get('panel')} shares script id {script_id} "
                    "with another panel."
                )
            else:
                seen_script_ids.add(script_id)
            image = {
                "width": width,
                "height": height,
                "file_bytes": 0,
                "colour_space": print_rules["colour_space"]["required"],
            }
            try:
                warnings = print_check.image_warnings(image, print_rules)
            except (KeyError, TypeError, ValueError) as exc:
                failures.append(
                    f"FAIL: {shown}: cannot check panel size: "
                    f"{plain_text(exc)}."
                )
                continue
            for warning in warnings:
                if not warning.startswith("page is above the size cap"):
                    continue
                cap = print_rules["size_cap"]
                cap_w = int(cap["width_px"])
                cap_h = int(cap["height_px"])
                failures.append(
                    f"FAIL: {shown}: page {page['number']} panel "
                    f"{panel.get('panel')} ({script_id}) size {width} x "
                    f"{height} pixels does not fit its page under "
                    f"spec/print_rules.json (size cap is {cap_w} x {cap_h} "
                    "pixels)."
                )
    return failures, total_panels


def _check_script_dir(root):
    script_rel = Path("script")
    if panel_spec.has_symlink_component(root, script_rel):
        raise PlanError(
            "script/: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, script_rel):
        raise PlanError("script/: path is outside the repository")
    path = root / script_rel
    if not path.exists():
        raise PlanError("script/: folder is missing")
    if not path.is_dir():
        raise PlanError("script/: not a folder")
    if panel_spec.is_unreadable_dir(path):
        raise PlanError("script/: cannot read folder: permission denied")
    return path


def load_issue_plans(root):
    """Return one parsed plan for every issue folder under script/."""
    script_dir = _check_script_dir(root)
    try:
        entries = sorted(script_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise PlanError(
            f"script/: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    plans = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            raise PlanError(
                f"script/{entry.name}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not entry.is_dir():
            continue
        if panel_spec.is_unreadable_dir(entry):
            raise PlanError(
                f"script/{entry.name}: cannot read folder: permission denied"
            )
        try:
            children = [
                child for child in entry.iterdir()
                if child.name != ".gitkeep"
            ]
        except OSError as exc:
            raise PlanError(
                f"script/{entry.name}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        if not children:
            continue
        script_rel = Path("script") / entry.name / "script.md"
        if panel_spec.has_symlink_component(root, script_rel):
            raise PlanError(
                f"{script_rel.as_posix()}: path is a symlink; refusing to "
                "read outside the repo"
            )
        if not (root / script_rel).exists():
            raise PlanError(
                f"script/{entry.name}: missing required file 'script.md'"
            )
        text, error = panel_spec.safe_read_text(root, script_rel)
        if error:
            raise PlanError(error)
        pages, failures = parse_plan_text(script_rel.as_posix(), text)
        plans.append(
            {
                "issue": entry.name,
                "source": script_rel.as_posix(),
                "pages": pages,
                "failures": failures,
            }
        )
    return plans


def check_repo(root):
    """Return (total_pages, total_panels, failure_lines)."""
    print_rules = print_check.load_print_rules(root)
    plans = load_issue_plans(root)
    total_pages = 0
    total_panels = 0
    failures = []
    for plan in plans:
        shown = plan["source"]
        failures.extend(plan["failures"])
        failures.extend(
            validate_plan_pages(shown, plan["pages"], print_rules)[0]
        )
        page_numbers = set()
        for page in plan["pages"]:
            number = page.get("number")
            if isinstance(number, int):
                page_numbers.add(number)
            total_panels += len(page["panels"])
        total_pages += len(page_numbers)
    return total_pages, total_panels, failures


def print_usage():
    print(
        "Usage: python scripts/page_plan_check.py\n"
        "\n"
        "Read the page plan in script/issue-NN/script.md and refuse repeated\n"
        "or skipped page and panel numbers, a panel with no script id, two\n"
        "panels with one script id, and a panel size that does not fit its\n"
        "page under spec/print_rules.json. Print one plain FAIL line for each\n"
        "fault, or one line like 'ok (2 pages, 3 panels checked)'.\n"
        "It writes no files and makes no network calls.\n"
    )


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print_usage()
        return 0
    if argv:
        raw = argv[0]
        if len(raw) > MAX_ARG_CHARS:
            print("Error: argument is too long")
        else:
            print(
                f"Error: unexpected argument '{short_arg(raw)}'"
            )
        return 1
    try:
        root = Path(".")
        total_pages, total_panels, failures = check_repo(root)
    except (PlanError, print_check.PrintError) as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except OSError as exc:
        print(
            "Error: cannot finish page plan check: "
            f"{plain_text(exc.strerror or 'filesystem error')}"
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1
    if failures:
        for line in failures:
            print(plain_text(line))
        return 1
    print(f"ok ({total_pages} pages, {total_panels} panels checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
