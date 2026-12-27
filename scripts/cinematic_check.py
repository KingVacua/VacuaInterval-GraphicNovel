#!/usr/bin/env python3
"""Cinematic check: shots, angles, lenses, prose, rhythm and review records.

Reads spec/cinematic_rules.json, every issue script, its panel images and
docs/art-review/issue-NN.json. Prints
`ok (N panels, N records, N problems)` on success or one `Error:` line per
problem and exits 1.

Usage:
  python scripts/cinematic_check.py [issue]
"""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_check  # noqa: E402
import panel_spec  # noqa: E402

RULES_REL = Path("spec/cinematic_rules.json")
PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")


def clean(value):
    return " ".join(str(value or "").split())


def load_json(root, rel, errors):
    text, error = panel_spec.safe_read_text(root, Path(rel))
    if error:
        errors.append(error)
        return None
    try:
        return json.loads(text)
    except ValueError as exc:
        errors.append(f"{rel}: invalid JSON: {exc}")
        return None


def issue_folder(raw):
    text = clean(raw)
    if re.fullmatch(r"[0-9]+", text):
        return f"issue-{int(text):02d}"
    if re.fullmatch(r"issue-[0-9]+", text):
        return text
    return None


def issue_list(root, requested):
    script_dir = root / "script"
    if requested is not None:
        folder = issue_folder(requested)
        if folder is None:
            return [], "issue name must look like issue-01"
        if not (script_dir / folder / "script.md").is_file():
            return [], f"script/{folder}/script.md is not found"
        return [folder], None
    if not script_dir.is_dir():
        return [], None
    folders = []
    for child in sorted(script_dir.iterdir(), key=lambda p: p.name):
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        if (child / "script.md").is_file():
            folders.append(child.name)
    return folders, None


def parse_script_panels(text):
    panels = []
    page = None
    current = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            current = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            current = {
                "id": f"p{len(panels) + 1:02d}",
                "page": page,
                "panel": int(panel_match.group(1)),
                "fields": {},
            }
            panels.append(current)
            continue
        if current is not None:
            match = FIELD_RE.match(line)
            if match:
                label = match.group(1).strip().lower()
                current["fields"].setdefault(label, []).append(
                    match.group(2).strip()
                )
    return panels


def shot_in_prose(shot, prose):
    pattern = r"(?<![A-Za-z])" + re.escape(shot) + r"(?![A-Za-z])"
    return re.search(pattern, prose, re.I) is not None


def check_issue(root, issue, rules, errors):
    script_rel = Path("script") / issue / "script.md"
    text, error = panel_spec.safe_read_text(root, script_rel)
    if error:
        errors.append(error)
        return 0, 0
    panels = parse_script_panels(text)
    shots = set(rules.get("shots", []))
    angles = set(rules.get("angles", []))
    lenses = set(rules.get("lenses", []))
    lens_fits = rules.get("lens_fits_shot", {})
    wide_shots = set(rules.get("wide_shots", []))
    close_shots = set(rules.get("close_shots", []))
    max_run = int(rules.get("max_same_shot_run", 3))
    window = int(rules.get("rhythm_window", 6))
    review_rel = Path("docs") / "art-review" / f"{issue}.json"
    review = load_json(root, review_rel, errors)
    if not isinstance(review, dict) or not isinstance(
        review.get("records"), list
    ):
        if not errors:
            errors.append(
                f"{review_rel.as_posix()}: records must be a list"
            )
        return len(panels), 0
    record_by_panel = {}
    for record in review["records"]:
        if not isinstance(record, dict):
            errors.append(f"{review_rel.as_posix()}: record must be an object")
            continue
        panel_id = record.get("panel")
        if panel_id in record_by_panel:
            errors.append(f"Error: {panel_id}: duplicate review record")
            continue
        record_by_panel[panel_id] = record
    script_ids = [panel["id"] for panel in panels]
    for panel_id in script_ids:
        if panel_id not in record_by_panel:
            errors.append(f"Error: {panel_id}: no review record")
    for panel_id in record_by_panel:
        if panel_id not in script_ids:
            errors.append(
                f"Error: {panel_id}: review record has no script panel"
            )
    # Panel image dimensions from panel_spec.
    specs = {}
    try:
        for entry in panel_spec.issue_panels_text(text):
            specs[entry["index"]] = entry
    except ValueError as exc:
        errors.append(f"Error: {script_rel.as_posix()}: {exc}")
    drawn = set()
    for path in art_check.art_files(root / "panels" / issue):
        prefix = f"{issue}_p"
        if path.name.startswith(prefix):
            number = path.name[len(prefix):].split("_", 1)[0]
            if number.isdigit():
                drawn.add(f"p{int(number):02d}")
    declared_shots = []
    for index, panel in enumerate(panels, start=1):
        panel_id = panel["id"]
        record = record_by_panel.get(panel_id)
        if record is None:
            declared_shots.append(None)
            continue
        shot = clean(record.get("shot"))
        angle = clean(record.get("angle"))
        lens = clean(record.get("lens"))
        declared_shots.append(shot)
        if shot not in shots:
            errors.append(
                f"Error: {panel_id}: shot {shot!r} is not in "
                "spec/cinematic_rules.json"
            )
        if angle not in angles:
            errors.append(
                f"Error: {panel_id}: angle {angle!r} is not in "
                "spec/cinematic_rules.json"
            )
        if lens not in lenses:
            errors.append(
                f"Error: {panel_id}: lens {lens!r} is not in "
                "spec/cinematic_rules.json"
            )
        if lens in lens_fits and shot in shots and shot not in lens_fits[lens]:
            errors.append(
                f"Error: {panel_id}: lens {lens} does not fit shot {shot!r}"
            )
        prose = " ".join(panel["fields"].get("shot / framing", []))
        if shot and not shot_in_prose(shot, prose):
            errors.append(
                f"Error: {panel_id}: Shot / framing prose does not name "
                f"declared shot {shot!r}"
            )
        panel_drawn = panel_id in drawn
        result = record.get("result")
        if result != "pass" and not (
            not panel_drawn and result == "unset"
        ):
            errors.append(
                f"Error: {panel_id}: result is {result!r}, "
                "not pass"
            )
        reviewer = clean(record.get("reviewer"))
        if not reviewer or reviewer.lower() == "unreviewed":
            errors.append(f"Error: {panel_id}: no reviewer")
        if not clean(record.get("date")):
            errors.append(f"Error: {panel_id}: no review date")
        spec = specs.get(index)
        if spec is not None and panel_drawn:
            rel = (
                Path("panels")
                / issue
                / f"{issue}_p{index:02d}_inks.png"
            )
            if rel.is_symlink() or not rel.exists():
                errors.append(f"Error: {panel_id}: panel image {rel.as_posix()} is missing")
            else:
                size, reason = art_check.inspect_image(root, rel)
                if size is None:
                    errors.append(
                        f"Error: {panel_id}: panel image {rel.as_posix()}: {reason}"
                    )
                else:
                    width, height = size
                    expected_w = spec["width"]
                    expected_h = spec["height"]
                    if width != expected_w or height != expected_h:
                        errors.append(
                            f"Error: {panel_id}: panel image is {width} x "
                            f"{height} pixels, needs {expected_w} x "
                            f"{expected_h} pixels"
                        )
                    if abs(width / height - expected_w / expected_h) * expected_w > 1:
                        errors.append(
                            f"Error: {panel_id}: panel image aspect ratio "
                            "does not match the panel box"
                        )
    for start in range(0, max(0, len(declared_shots) - max_run)):
        run = declared_shots[start : start + max_run + 1]
        if len(run) == max_run + 1 and None not in run and len(set(run)) == 1:
            errors.append(
                f"Error: panels p{start + 1:02d}-p{start + max_run + 1:02d} "
                f"have {max_run + 1} same shots in a row: {run[0]!r}"
            )
    for start in range(0, max(0, len(declared_shots) - window + 1)):
        run = declared_shots[start : start + window]
        if None in run:
            continue
        if not any(shot in wide_shots for shot in run):
            errors.append(
                f"Error: panels p{start + 1:02d}-p{start + window:02d} "
                "need at least one wide shot"
            )
        if not any(shot in close_shots for shot in run):
            errors.append(
                f"Error: panels p{start + 1:02d}-p{start + window:02d} "
                "need at least one close or insert shot"
            )
    return len(panels), len(review["records"])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(".")
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/cinematic_check.py [issue]")
        return 0
    if len(argv) > 1 or any(arg.startswith("-") for arg in argv):
        print(f"Error: unexpected argument '{argv[0] if argv else ''}'")
        return 1
    requested = argv[0] if argv else None
    issues, error = issue_list(root, requested)
    if error:
        print(f"Error: {error}")
        return 1
    if not issues:
        print("ok (0 panels, 0 records, 0 problems)")
        return 0
    errors = []
    rules = load_json(root, RULES_REL, errors)
    if not isinstance(rules, dict):
        for line in errors:
            print(f"Error: {line}")
        return 1
    panels_total = 0
    records_total = 0
    for issue in issues:
        panels, records = check_issue(root, issue, rules, errors)
        panels_total += panels
        records_total += records
    if errors:
        for line in errors:
            print(line if line.startswith("Error:") else f"Error: {line}")
        return 1
    print(
        f"ok ({panels_total} panels, {records_total} records, 0 problems)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
