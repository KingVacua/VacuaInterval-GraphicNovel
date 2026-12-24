#!/usr/bin/env python3
"""Print the next step for one issue, or list every issue.

Usage:
  python3 scripts/issue_status.py --issue 1
  python3 scripts/issue_status.py --issue issue-01
  python3 scripts/issue_status.py
  python3 scripts/issue_status.py --issue 1 --json

It reads the issue folder, script.md, panels, lettering and the existing check
functions. It never writes a file. A missing or malformed issue folder prints
one plain refusal line and exits 1.
"""
import argparse
import contextlib
import io
import json
import os
import re
import shlex
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_check  # noqa: E402
import build_preview  # noqa: E402
import canon_ref_check  # noqa: E402
import issue_script_check  # noqa: E402
import lettering_check  # noqa: E402
import panel_spec  # noqa: E402
import roles_check  # noqa: E402

ISSUE_RE = re.compile(r"^(?:issue-)?(\d+)$")
EMPTY_PANEL_RE = re.compile(r"page (\d+) panel (\d+): panel is empty")
MISSING_IMAGE_RE = re.compile(r"page (\d+) panel (\d+): missing panel image")
MISSING_COLORS_RE = re.compile(r"page (\d+) panel (\d+): missing colors image")
MISSING_LETTERING_RE = re.compile(
    r"page (\d+) panel (\d+): missing lettering entry"
)


class IssueError(Exception):
    """A missing or malformed issue folder."""


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain error line for bad arguments."""

    def error(self, message):
        raise IssueError(message)


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def part(count, singular):
    word = singular if count == 1 else singular + "s"
    return f"{count} {word}"


def issue_label(folder):
    match = re.fullmatch(r"issue-(\d+)", folder)
    if match:
        number = int(match.group(1))
        if folder == f"issue-{number:02d}":
            return str(number)
    return folder


def resolve_issue(raw):
    raw = raw.strip()
    if (
        not raw
        or raw == "."
        or raw.startswith("-")
        or "/" in raw
        or "\\" in raw
        or ".." in raw
    ):
        fail(f"invalid issue '{raw}': use an issue number or folder name")
    match = ISSUE_RE.fullmatch(raw)
    if match and int(match.group(1)) < 1:
        fail(f"issue number '{raw}' must be 1 or more")
    script_dir = Path("script")
    exact = script_dir / raw
    if exact.exists():
        folder = raw
        issue_dir = exact
    elif match:
        folder = f"issue-{int(match.group(1)):02d}"
        issue_dir = script_dir / folder
    else:
        folder = raw
        issue_dir = exact
    if not issue_dir.exists():
        fail(f"script/{folder} is not found")
    if not issue_dir.is_dir():
        fail(f"script/{folder} is not a folder")
    script_file = issue_dir / "script.md"
    if script_file.exists() and not script_file.is_file():
        fail(f"script/{folder}/script.md is not a file")
    return folder


def folder_sort_key(name):
    match = re.fullmatch(r"(?:issue-)?(\d+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def list_issue_folders():
    script_dir = Path("script")
    if not script_dir.is_dir():
        raise IssueError("script/: folder is missing")
    folders = []
    entries = sorted(
        script_dir.iterdir(), key=lambda path: folder_sort_key(path.name)
    )
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.name.startswith("issue-") and not entry.is_dir():
            raise IssueError(f"script/{entry.name} is not a folder")
        if entry.is_dir():
            folders.append(entry.name)
    return folders


def read_script(script_file):
    try:
        return script_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise IssueError(f"cannot read {script_file.as_posix()}: {exc}")


def collect_art(root, folder, script_file, script_text, panels):
    panels_dir = root / "panels" / folder
    images = art_check.art_files(panels_dir)
    panel_map = {index: pair for index, pair in enumerate(panels, start=1)}
    specs = {}
    if script_file.is_file():
        specs = {
            entry["index"]: entry
            for entry in panel_spec.issue_panels(script_file)
        }
    final = art_check.STATUS_FINAL_RE.search(script_text) is not None
    stage_panels = {
        "pencils": set(),
        "inks": set(),
        "colors": set(),
        "flats": set(),
    }
    image_panels = set()
    errors = []

    for path in images:
        match = art_check.PANEL_FILE_RE.match(path.name)
        if not match or f"issue-{match.group(1)}" != folder:
            errors.append(
                f"{path}: {folder}: image name must look like "
                f"{folder}_p01_inks.png"
            )
            continue
        index = int(match.group(2))
        if index not in panel_map:
            errors.append(
                f"{path}: {folder}: extra panel image for panel p{index:02d}; "
                f"no scripted page/panel matches it "
                f"(script has {len(panels)} panel(s))"
            )
            continue
        stage = match.group(3)
        page, panel = panel_map[index]
        label = f"{folder} page {page} panel {panel}"
        valid = True
        if path.suffix.lower() not in art_check.IMAGE_EXT:
            errors.append(
                f"{path}: {label}: image must be a valid PNG or JPEG file, "
                f"not '{path.suffix}'"
            )
            valid = False
        else:
            size = art_check.image_size(path)
            if size is None:
                errors.append(
                    f"{path}: {label}: image is not a valid PNG or JPEG"
                )
                valid = False
            else:
                width, height = size
                spec = specs.get(index)
                if spec is not None and (
                    width != spec["width"] or height != spec["height"]
                ):
                    errors.append(
                        f"{path}: {label}: image is {width} x {height} pixels, "
                        f"needs {spec['width']} x {spec['height']} pixels "
                        f"(panel p{index:02d})"
                    )
                    valid = False
                if (
                    width < panel_spec.MIN_WIDTH_PX
                    or height < panel_spec.MIN_HEIGHT_PX
                ):
                    errors.append(
                        f"{path}: {label}: image is {width} x {height} pixels, "
                        f"below minimum {panel_spec.MIN_WIDTH_PX} x "
                        f"{panel_spec.MIN_HEIGHT_PX} pixels"
                    )
                    valid = False
        if valid:
            image_panels.add(index)
            stage_panels[stage].add(index)

    for index in sorted(panel_map):
        page, panel = panel_map[index]
        if index not in image_panels:
            errors.append(
                f"panels/{folder}: {folder} page {page} panel {panel}: "
                f"missing panel image for panel p{index:02d} "
                f"(expected like {folder}_p{index:02d}_inks.png)"
            )
        if final and index not in stage_panels["colors"]:
            errors.append(
                f"panels/{folder}: {folder} page {page} panel {panel}: "
                f"missing colors image for final issue (panel p{index:02d})"
            )

    return {
        "pencil": len(stage_panels["pencils"]),
        "ink": len(stage_panels["inks"]),
        "color": len(stage_panels["colors"] | stage_panels["flats"]),
        "problems": errors,
    }


def collect_lettering(root, folder, script_file, panels):
    panels_by_page, needs = lettering_check.script_requirements(script_file)
    lettering_file = root / "lettering" / f"{folder}.md"
    entries = (
        lettering_check.lettering_entries(lettering_file)
        if lettering_file.is_file()
        else []
    )
    entry_keys = set(entries)
    required = {key for key, labels in needs.items() if labels}
    count = sum(1 for key in panels if key in entry_keys)
    errors = []
    for page, panel in sorted(required):
        if (page, panel) not in entry_keys:
            labels = ", ".join(sorted(needs[(page, panel)]))
            errors.append(
                f"{lettering_file}: {folder} page {page} panel {panel}: "
                f"missing lettering entry (script has {labels})"
            )
    ordered = sorted(
        entry_keys,
        key=lambda key: (-1 if key[0] is None else key[0], key[1]),
    )
    for page, panel in ordered:
        if page is None or panel not in panels_by_page.get(page, set()):
            errors.append(
                f"{lettering_file}: {folder} page "
                f"{lettering_check.page_text(page)} panel {panel}: "
                "extra lettering entry; panel does not exist in script"
            )
        elif (page, panel) not in required:
            errors.append(
                f"{lettering_file}: {folder} page {page} panel {panel}: "
                "extra lettering entry; script has no speech, caption or SFX "
                "for this panel"
            )
    return {"panels": count, "problems": errors}


def read_canon_references(root):
    try:
        return canon_ref_check.script_references(root)
    except OSError as exc:
        raise IssueError(f"cannot read script folder: {exc}")


def collect_canon(root, folder, references=None):
    if references is None:
        references = read_canon_references(root)
    refs = [
        ref
        for _script, issue, ref in references
        if issue == folder
    ]
    refs = list(dict.fromkeys(refs))
    result = {
        "found": len(refs),
        "matched": [],
        "missing": [],
        "unreachable": False,
        "reason": "",
    }
    if not refs:
        return result
    url = os.environ.get("CANON_ARCHIVE_URL", "").strip()
    if not url:
        url = canon_ref_check.DEFAULT_ARCHIVE_URL
    capture = io.StringIO()
    try:
        with contextlib.redirect_stdout(capture):
            archive_bytes = canon_ref_check.fetch_archive(url)
            known = canon_ref_check.read_canon_entries(archive_bytes, True)
    except SystemExit:
        result["unreachable"] = True
        text = capture.getvalue().strip()
        if text.startswith("Error: canon source cannot be reached: "):
            result["reason"] = text.split(": ", 2)[-1]
        else:
            result["reason"] = text or "cannot be reached"
        return result
    for ref in refs:
        if ref in known:
            result["matched"].append(ref)
        else:
            result["missing"].append(ref)
    return result


def collect_preview(root, folder, script_file):
    if not script_file.is_file():
        return {
            "ok": False,
            "error": f"script/{folder}/script.md is not found",
        }
    build_path = root / "build"
    if build_path.exists() and not build_path.is_dir():
        return {"ok": False, "error": "cannot create build/ folder"}
    capture = io.StringIO()
    try:
        with contextlib.redirect_stdout(capture):
            build_preview.render_issue(
                root, folder, build_path / f"{folder}.html"
            )
    except SystemExit:
        text = capture.getvalue().strip()
        if text.startswith("Error: "):
            text = text[7:]
        return {"ok": False, "error": text or "preview build failed"}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "error": ""}


def next_step(status):
    folder = status["issue"]
    script_rel = f"script/{folder}/script.md"
    if not status["script"]["exists"]:
        return f"add {script_rel} (see docs/FIRST-ISSUE.md)."
    if status["script"]["problems"]:
        first = status["script"]["problems"][0]
        return f"fix {script_rel}: {first} (see docs/FIRST-ISSUE.md)."
    if status["roles"]["problems"]:
        return f"fix roles.json: {status['roles']['problems'][0]}."
    if status["pages"] == 0 or status["panels"] == 0:
        return (
            f"add pages and panels to {script_rel} "
            "(see docs/FIRST-ISSUE.md)."
        )
    canon = status["canon"]
    if canon["unreachable"]:
        selector = shlex.quote(folder)
        return (
            f"fix access to {canon_ref_check.CANON_REPO} and run "
            f"python3 scripts/issue_status.py --issue {selector} again."
        )
    if canon["missing"]:
        ref = canon["missing"][0]
        return (
            f"fix the canon reference in {script_rel}: {ref} does not exist "
            f"in {canon_ref_check.CANON_REPO}."
        )
    if status["art"]["problems"]:
        error = status["art"]["problems"][0]
        match = MISSING_IMAGE_RE.search(error)
        if match:
            return (
                f"add pencil art for page {match.group(1)} "
                f"panel {match.group(2)} under panels/{folder}/."
            )
        match = MISSING_COLORS_RE.search(error)
        if match:
            return (
                f"add color art for page {match.group(1)} "
                f"panel {match.group(2)} under panels/{folder}/."
            )
        return f"fix the art in panels/{folder}/: {error}."
    if status["lettering"]["problems"]:
        error = status["lettering"]["problems"][0]
        match = MISSING_LETTERING_RE.search(error)
        if match:
            return (
                f"add lettering for page {match.group(1)} "
                f"panel {match.group(2)} in lettering/{folder}.md."
            )
        return f"fix lettering/{folder}.md: {error}."
    if not status["preview"]["ok"]:
        return f"fix the preview build: {status['preview']['error']}."
    return "run python3 scripts/check_all.py to confirm every check passes."


def collect_status(root, folder, canon_references=None):
    issue_dir = root / "script" / folder
    script_file = issue_dir / "script.md"
    script_exists = script_file.is_file()
    script_text = read_script(script_file) if script_exists else ""
    script_problems = []
    pages = 0
    panels = []
    if script_exists:
        script_problems = issue_script_check.check_script(folder, script_file)
        parsed_pages = panel_spec.parse_script_text(script_text)
        pages = len(parsed_pages)
        panels = [
            (page["number"], panel)
            for page in parsed_pages
            for panel in page["panels"]
        ]
    empty_panels = set()
    for error in script_problems:
        match = EMPTY_PANEL_RE.search(error)
        if match:
            empty_panels.add((int(match.group(1)), int(match.group(2))))
    panels_with_script = sum(
        1 for key in panels if key not in empty_panels
    )

    roles_data, roles_problems = roles_check.load_roles(root / "roles.json")

    if script_exists:
        art = collect_art(root, folder, script_file, script_text, panels)
        lettering = collect_lettering(root, folder, script_file, panels)
        canon = collect_canon(root, folder, canon_references)
    else:
        art = {"pencil": 0, "ink": 0, "color": 0, "problems": []}
        lettering = {"panels": 0, "problems": []}
        canon = {
            "found": 0,
            "matched": [],
            "missing": [],
            "unreachable": False,
            "reason": "",
        }
    preview = collect_preview(root, folder, script_file)

    status = {
        "issue": folder,
        "label": issue_label(folder),
        "script": {
            "exists": script_exists,
            "ok": script_exists and not script_problems,
            "problems": script_problems,
        },
        "roles": {
            "ok": roles_data is not None and not roles_problems,
            "problems": roles_problems,
        },
        "pages": pages,
        "panels": len(panels),
        "panels_with_script": panels_with_script,
        "art": art,
        "lettering": lettering,
        "canon": canon,
        "preview": preview,
    }
    status["next"] = next_step(status)
    return status


def print_status(status):
    print(f"Issue {status['issue']}")
    if not status["script"]["exists"]:
        print(f"Script: script/{status['issue']}/script.md is missing.")
    elif status["script"]["problems"]:
        count = len(status["script"]["problems"])
        print(
            f"Script: {part(count, 'problem')}: "
            f"{status['script']['problems'][0]}"
        )
    else:
        print("Script: OK.")
    if status["roles"]["problems"]:
        count = len(status["roles"]["problems"])
        print(
            f"Roles: {part(count, 'problem')}: "
            f"{status['roles']['problems'][0]}"
        )
    else:
        print("Roles: roles.json is valid.")
    print(f"Pages: {status['pages']}")
    print(f"Panels: {status['panels']}")
    print(f"Panels with script: {status['panels_with_script']}")
    print(f"Panels with pencil art: {status['art']['pencil']}")
    print(f"Panels with ink art: {status['art']['ink']}")
    print(f"Panels with color art: {status['art']['color']}")
    print(f"Panels with lettering: {status['lettering']['panels']}")
    canon = status["canon"]
    if canon["found"] == 0:
        print("Canon references: none found.")
    elif canon["unreachable"]:
        print(
            f"Canon references: {canon['found']} found; "
            "canon source cannot be reached."
        )
    elif canon["missing"]:
        print(
            f"Canon references: {canon['found']} found; "
            f"{len(canon['missing'])} does not match canon: "
            f"{', '.join(canon['missing'])}."
        )
    else:
        print(
            f"Canon references: {canon['found']} found; all match canon."
        )
    if status["preview"]["ok"]:
        print("Preview: would build now.")
    else:
        print(
            f"Preview: would not build now: {status['preview']['error']}."
        )
    print(f"Next: {status['next']}")


def print_listing(statuses):
    if not statuses:
        print("No issues found.")
        print("Next: run python3 scripts/new_issue.py issue-01 to start issue 1.")
        return
    print(f"Issues: {len(statuses)}")
    for status in statuses:
        print(
            f"{status['issue']}: {part(status['pages'], 'page')}, "
            f"{part(status['panels'], 'panel')}, "
            f"{part(status['panels_with_script'], 'panel')} with script, "
            f"{part(status['art']['pencil'], 'panel')} with pencil art, "
            f"{part(status['art']['ink'], 'panel')} with ink art, "
            f"{part(status['art']['color'], 'panel')} with color art, "
            f"{part(status['lettering']['panels'], 'panel')} with lettering. "
            f"Next: {status['next']}"
        )


def main():
    parser = PlainArgumentParser(description=__doc__)
    parser.add_argument(
        "--issue",
        help="issue number (for example 1) or issue folder name",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the facts as JSON",
    )

    root = Path(".")
    try:
        args = parser.parse_args()
        if args.issue is not None:
            folder = resolve_issue(args.issue)
            status = collect_status(root, folder)
            if args.json:
                print(json.dumps(status, indent=2))
            else:
                print_status(status)
            return 0
        folders = list_issue_folders()
        canon_references = read_canon_references(root) if folders else []
        statuses = [
            collect_status(root, folder, canon_references)
            for folder in folders
        ]
    except IssueError as exc:
        print(f"Error: {exc}")
        return 1
    if args.json:
        print(json.dumps(statuses, indent=2))
    else:
        print_listing(statuses)
    return 0


if __name__ == "__main__":
    sys.exit(main())
