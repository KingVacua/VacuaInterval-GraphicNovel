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
per lettering field); it does not judge the words.
"""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
PAGE_LIKE_RE = re.compile(r"^##\s+Page(?![A-Za-z])")
PANEL_LIKE_RE = re.compile(r"^###\s+Panel(?![A-Za-z])")
HEADING_RE = re.compile(r"^#{1,6}\s")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")
LETTERING_TITLE_RE = re.compile(r"^#\s+Lettering:\s*issue-[0-9]+\s*$")
MAX_LETTERING_VALUE = 200
LETTERING_LABELS = {
    "balloons",
    "balloon",
    "captions",
    "caption",
    "sfx",
    "dialogue",
    "fonts",
}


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
                        "extra lettering entry; panel does not exist in script"
                    )
            continue

        script_file, text = state[1], state[2]
        errors.extend(panel_spec.validate_script_text(script_file, text))
        panels, needs = script_requirements_text(text)
        required = {key for key, labels in needs.items() if labels}
        entries = []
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
    print("OK: lettering passed all checks")


if __name__ == "__main__":
    main()
