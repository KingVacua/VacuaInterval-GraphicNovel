#!/usr/bin/env python3
"""Build one throwaway issue and run the whole book chain on it.

Usage:
  python scripts/book_rehearsal.py
  python scripts/book_rehearsal.py --break <step>
  python scripts/book_rehearsal.py --help

The rehearsal copies the repo's own scripts, rule files, issue template,
README, and baseline into a temp folder. It creates one fake issue there with
fake text only, a layout sheet, lettering that fits, two page images at the
print rules size and ppi, fake panel images, a local canon archive and a
matching local baseline entry. It builds a fake EPUB from that issue and then
runs the real chain in order: continuity check, page plan, script check,
panel spec, dialogue budget, LFS check, print check, lettering check, spec
drift, canon reference check, issue_ready.py and the EPUB access check. It prints one PASS or FAIL line per step and removes
the temp folder. It makes no network calls.

Without --break it exits 0 only when every step passes, and 1 when any step
fails. With --break it breaks one realistic thing and expects the matching step
to refuse it with the existing wording. The empty-repo break empties the fake
book's pages and script folders and proves the digest and the page plan check
both report the plain empty state instead of an error. It prints the step that
caught the break and exits 0 only when that is the matching step. It exits 1
when the break is not caught by the matching step or when the arguments are
bad.
"""
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
REPO = SCRIPT_DIR.parent
ISSUE = "issue-01"
CANON_ID = "CHR-901"
CANON_ENTRY_NAME = "fixture"
CANON_REF = CANON_ENTRY_NAME
BAD_CANON_REF = "CHR-999"
BASELINE_REL = Path("docs") / "CANON-BASELINE.json"
STEP_TIMEOUT = 180.0
FIXTURE_TITLE = "TEST FIXTURE ONLY - NOT STORY TEXT"
FIXTURE_SUMMARY = (
    "TEST FIXTURE ONLY. This is fake test text, not story text and not canon."
)
FIXTURE_CAPTION = "TEST FIXTURE ONLY fake caption."
FIXTURE_LINE_TWO = "TEST FIXTURE ONLY fake line two."
FIXTURE_LINE_THREE = "TEST FIXTURE ONLY fake line three."
MAX_LINE_CHARS = 300

STEP_CONTINUITY = "continuity check"
STEP_PAGE_PLAN = "page plan"
STEP_SCRIPT = "script check"
STEP_PANEL = "panel spec"
STEP_BUDGET = "dialogue budget"
STEP_LFS = "lfs check"
STEP_PRINT = "print check"
STEP_LETTERING = "lettering check"
STEP_DRIFT = "spec drift"
STEP_CANON = "canon reference check"
STEP_READY = "issue ready"
STEP_EPUB_ACCESS = "epub access"
STEPS = (
    STEP_CONTINUITY,
    STEP_PAGE_PLAN,
    STEP_SCRIPT,
    STEP_PANEL,
    STEP_BUDGET,
    STEP_LFS,
    STEP_PRINT,
    STEP_LETTERING,
    STEP_DRIFT,
    STEP_CANON,
    STEP_READY,
    STEP_EPUB_ACCESS,
)

# Break name -> {step that must catch it, wording substring, short description}.
BREAKS = {
    "page-plan": {
        "step": STEP_PAGE_PLAN,
        "needle": "page 1 is repeated.",
        "text": "page 1 is numbered twice in the fake script",
    },
    "script": {
        "step": STEP_SCRIPT,
        "needle": "issue-01 page 1 panel 2: panel is empty",
        "text": "Page 1 Panel 2 has no filled panel field",
    },
    "panel-spec": {
        "step": STEP_PANEL,
        "needle": (
            "Page 1 Panel 2: shape 'quarter width' is not in "
            "spec/panel_rules.json"
        ),
        "text": "Page 1 Panel 2 has a shape that is not in the rules",
    },
    "page-proof": {
        "step": "page proof",
        "needle": (
            "Error: script/issue-01/script.md: Page 1 Panel 2 has no "
            "size: shape 'no size' is not in spec/panel_rules.json."
        ),
        "text": "Page 1 Panel 2 has no size in the page proof",
    },
    "dialogue-budget": {
        "step": STEP_BUDGET,
        "needle": "dialogue has 31 words, 1 over the 30-word budget",
        "text": "Page 1 Panel 2 dialogue is over the word budget",
    },
    "lfs": {
        "step": STEP_LFS,
        "needle": (
            "pages/issue-01/page-01.png is an LFS pointer, not a picture. "
            "Run git lfs pull."
        ),
        "text": "a page image is an unresolved Git LFS pointer",
    },
    "continuity": {
        "step": STEP_CONTINUITY,
        "needle": (
            "Error: TestAlpha also appears as Test-Alpha in "
            "script/issue-02/script.md:9. Pick one spelling."
        ),
        "text": "one name has two spellings and another has no role in issue 2",
    },
    "print-check": {
        "step": STEP_PRINT,
        "needle": "pixel size does not reach the required 300 pixels per inch",
        "text": "a page image is under the ppi floor",
    },
    "bleed": {
        "step": STEP_PRINT,
        "needle": "no bleed area",
        "text": "a page image has no bleed area",
    },
    "lettering": {
        "step": STEP_LETTERING,
        "needle": (
            "issue-01 page 1 panel 2: Balloons text needs 9 lines; "
            "the box holds 8 lines at 22 characters per line"
        ),
        "text": "a balloon needs one line more than the box holds",
    },
    "panel-id": {
        "step": STEP_LETTERING,
        "needle": (
            "issue-01 page 2 panel 9: extra lettering entry; "
            "panel does not exist in script"
        ),
        "text": "a lettering entry names a panel id not in the script",
    },
    "margin": {
        "step": STEP_LETTERING,
        "needle": "panel box lands inside the 2 rem safe margin",
        "text": "a panel box lands inside the safe margin",
    },
    "spec-drift": {
        "step": STEP_DRIFT,
        "needle": (
            "spec/panel_rules.json version 2 does not match "
            "spec/print_rules.json version 1"
        ),
        "text": "the two rule files disagree on a shared number",
    },
    "canon": {
        "step": STEP_CANON,
        "needle": (
            "canon reference 'CHR-999' does not exist in "
            "KingVacua/VacuaInterval-Canon"
        ),
        "text": "a canon name that no canon source holds",
    },
    "issue-ready": {
        "step": STEP_READY,
        "needle": (
            "page images: not ready: page count differs: "
            "1 page image(s); sheet issue-01 says 2 page(s)"
        ),
        "text": "a page image is missing so the ready report disagrees",
    },
    "missing-page": {
        "step": STEP_READY,
        "needle": (
            "pages: not ready: 1/2 page images: page count differs: "
            "1 found, 2 expected"
        ),
        "text": "a page image is missing so the pages count disagrees",
    },
    "unknown-canon-name": {
        "step": STEP_READY,
        "needle": (
            "canon: not ready: canon name 'fixture' is missing from "
            "docs/CANON-BASELINE.json"
        ),
        "text": "a canon name has no entry in the baseline",
    },
    "epub-access": {
        "step": STEP_EPUB_ACCESS,
        "needle": "OEBPS/images/panel-001.png has no alt text.",
        "text": "one image in the fake EPUB has its alt text removed",
    },
    "page-art": {
        "step": STEP_EPUB_ACCESS,
        "needle": "page 1 has no art in the EPUB.",
        "text": "one page in the fake EPUB has its art removed",
    },
    "empty-repo": {
        "step": "empty state",
        "needle": "No pages yet.",
        "text": "the fake book has no pages and no script",
    },
}

BREAK_ALIASES = {
    "page-plan-check": "page-plan",
    "pageplan": "page-plan",
    "script-check": "script",
    "issue-script": "script",
    "panel": "panel-spec",
    "spec": "panel-spec",
    "panel-spec-check": "panel-spec",
    "budget": "dialogue-budget",
    "dialogue": "dialogue-budget",
    "print": "print-check",
    "ppi": "print-check",
    "no-bleed": "bleed",
    "print-check-bleed": "bleed",
    "lettering-check": "lettering",
    "extra-panel": "panel-id",
    "panel-not-in-script": "panel-id",
    "safe-margin": "margin",
    "spec-drift-check": "spec-drift",
    "drift": "spec-drift",
    "canon-references": "canon",
    "canon-reference-check": "canon",
    "canon-ref": "canon",
    "ready": "issue-ready",
    "issue-ready-check": "issue-ready",
    "missing-pages": "missing-page",
    "pages": "missing-page",
    "canon-baseline": "unknown-canon-name",
    "baseline": "unknown-canon-name",
    "unknown-canon": "unknown-canon-name",
}

PAGE_ONE_TWO = """## Page 1
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: {caption}
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shape: half width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): {line_two}
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 2
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action three.
- Caption:
- Dialogue (CHARACTER): {line_three}
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

"""

EMPTY_PANEL_TWO = """### Panel 2
- Shape:
- Shot / framing:
- Action:
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

"""

CONTINUITY_SECOND_ISSUE = """# Issue 02: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 0
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. Test-Alpha waits with TestPilot.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

LETTERING_TEXT = """# Lettering: issue-01

## Page 1
### Panel 1
- Captions: {caption}

### Panel 2
- Balloons: {line_two}

## Page 2
### Panel 1
- Balloons: {line_three}
"""


class RehearsalError(Exception):
    """One plain error line for bad input or a broken fixture."""


def short_arg(raw, limit=80):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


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


def canonical_break(raw):
    text = plain_text(raw).lower().replace("_", "-")
    text = re.sub(r"[\s-]+", "-", text).strip("-")
    if text in BREAKS:
        return text
    if text in BREAK_ALIASES:
        return BREAK_ALIASES[text]
    return None


def break_list_text():
    return ", ".join(BREAKS)


def print_usage():
    print(
        "Usage: python scripts/book_rehearsal.py [--break <step>]\n"
        "\n"
        "Build one throwaway issue from script/_ISSUE_TEMPLATE.md in a temp\n"
        "folder and run the real chain: continuity check, page plan, script\n"
        "check, panel spec, dialogue budget, LFS check, print check,\n"
        "lettering check, spec drift, canon reference check, issue_ready.py\n"
        "and the EPUB access check. Print one PASS or\n"
        "FAIL line per step and remove the temp folder. It uses a local canon\n"
        "fixture and makes no network calls.\n"
        "\n"
        "  --break <step>  break one thing and expect the matching step to\n"
        "                  refuse it, or use empty-repo for the plain empty\n"
        "                  state check. Exits 0 only when that step catches it\n"
        "                  or the empty state is reported.\n"
        "\n"
        "Break names:\n"
        f"  {break_list_text()}\n"
        "\n"
        "Normal run: exit 0 when every step passes, 1 when any step fails.\n"
    )


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True, "break": None}
    break_name = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--break":
            if index + 1 >= len(argv):
                raise RehearsalError("--break needs a step name")
            index += 1
            value = argv[index]
        elif arg.startswith("--break="):
            value = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            raise RehearsalError(f"unknown option '{short_arg(arg)}'")
        else:
            raise RehearsalError(f"unexpected argument '{short_arg(arg)}'")
        if break_name is not None:
            raise RehearsalError("give --break only once")
        if not str(value).strip():
            raise RehearsalError("--break needs a step name")
        name = canonical_break(value)
        if name is None:
            raise RehearsalError(
                f"unknown break '{short_arg(value)}'; expected one of: "
                f"{break_list_text()}"
            )
        break_name = name
        index += 1
    return {"help": False, "break": break_name}


def png_bytes(width, height, value=128):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    row = b"\x00" + bytes([value]) * (width * 3)
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


def read_json_file(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise RehearsalError(
            f"{path.name}: cannot read JSON rules: {plain_text(exc)}"
        ) from None


def required_pixels(inches, ppi):
    return int(math.ceil(float(inches) * float(ppi) - 1e-9))


def page_size_pixels(print_rules):
    ppi = float(print_rules["required_ppi"])
    width_in = float(print_rules["page_size"]["width"]["in"])
    height_in = float(print_rules["page_size"]["height"]["in"])
    return required_pixels(width_in, ppi), required_pixels(height_in, ppi)


def trim_size_pixels(print_rules):
    ppi = float(print_rules["required_ppi"])
    width_in = float(print_rules["trim"]["width"]["in"])
    height_in = float(print_rules["trim"]["height"]["in"])
    return required_pixels(width_in, ppi), required_pixels(height_in, ppi)


def base_env(root, canon_archive):
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["CANON_ARCHIVE_URL"] = canon_archive.resolve().as_uri()
    env.pop("CHECK_ALL_RULE_TIMEOUT", None)
    env.pop("DOC_TRUTH_COMMAND_TIMEOUT", None)
    return env


def copy_repo_parts(root):
    scripts_src = REPO / "scripts"
    spec_src = REPO / "spec"
    template_src = REPO / "script" / "_ISSUE_TEMPLATE.md"
    roles_src = REPO / "roles.json"
    baseline_src = REPO / BASELINE_REL
    readme_src = REPO / "README.md"
    attributes_src = REPO / ".gitattributes"
    if not scripts_src.is_dir():
        raise RehearsalError("scripts/: folder is missing")
    if not spec_src.is_dir():
        raise RehearsalError("spec/: folder is missing")
    if not template_src.is_file():
        raise RehearsalError("script/_ISSUE_TEMPLATE.md is missing")
    if not roles_src.is_file():
        raise RehearsalError("roles.json is missing")
    if not baseline_src.is_file():
        raise RehearsalError("docs/CANON-BASELINE.json is missing")
    if not readme_src.is_file():
        raise RehearsalError("README.md is missing")
    if not attributes_src.is_file():
        raise RehearsalError(".gitattributes is missing")
    shutil.copytree(
        scripts_src,
        root / "scripts",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(spec_src, root / "spec")
    shutil.copy2(roles_src, root / "roles.json")
    (root / "docs").mkdir()
    shutil.copy2(baseline_src, root / BASELINE_REL)
    shutil.copy2(readme_src, root / "README.md")
    shutil.copy2(attributes_src, root / ".gitattributes")
    (root / "script").mkdir()
    shutil.copy2(template_src, root / "script" / "_ISSUE_TEMPLATE.md")
    (root / "panels").mkdir()
    (root / "lettering").mkdir()
    (root / "story-bible").mkdir()


def add_baseline_entry(root, name, text):
    path = root / BASELINE_REL
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise RehearsalError(
            f"docs/CANON-BASELINE.json: cannot read JSON: {plain_text(exc)}"
        ) from None
    if not isinstance(data, dict):
        raise RehearsalError(
            "docs/CANON-BASELINE.json: baseline must be a JSON object"
        )
    key = f"KingVacua/VacuaInterval-Canon/characters/{name}.md"
    data[key] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def write_canon_archive(root):
    archive = root / ".rehearsal-canon.zip"
    entry = (
        "# Fixture\n\n"
        f"Canon ID: {CANON_ID}\n"
    )
    with zipfile.ZipFile(archive, "w") as zip_file:
        zip_file.writestr(
            "VacuaInterval-Canon-main/README.md", "# Fixture canon\n"
        )
        zip_file.writestr(
            f"VacuaInterval-Canon-main/characters/{CANON_ENTRY_NAME}.md", entry
        )
    add_baseline_entry(root, CANON_ENTRY_NAME, entry)
    return archive


def fill_fixture_script(generated):
    text = generated
    replacements = (
        (r"^# Issue .*$", f"# Issue 01: {FIXTURE_TITLE}"),
        (r"^Status:.*$", "Status: script"),
        (r"^Page count:.*$", "Page count: 2"),
        (
            r"^Canon references.*$",
            f"Canon references (character and faction IDs): {CANON_REF}",
        ),
        (
            r"^Game tie-in.*$",
            "Game tie-in (class, ability, level), if any:",
        ),
    )
    for pattern, value in replacements:
        text, count = re.subn(pattern, value, text, count=1, flags=re.M)
        if count != 1:
            raise RehearsalError(
                "script/_ISSUE_TEMPLATE.md: expected top field is missing"
            )
    if "## Summary" not in text:
        raise RehearsalError(
            "script/_ISSUE_TEMPLATE.md: '## Summary' section is missing"
        )
    text = text.replace(
        "## Summary\n", f"## Summary\n{FIXTURE_SUMMARY}\n", 1
    )
    if "## Continuity checks" not in text:
        raise RehearsalError(
            "script/_ISSUE_TEMPLATE.md: '## Continuity checks' section is "
            "missing"
        )
    pages = PAGE_ONE_TWO.format(
        caption=FIXTURE_CAPTION,
        line_two=FIXTURE_LINE_TWO,
        line_three=FIXTURE_LINE_THREE,
    )
    text = text.replace("## Continuity checks", pages + "## Continuity checks", 1)
    return text


def run_child(root, env, args, timeout=STEP_TIMEOUT):
    try:
        result = subprocess.run(
            [sys.executable, *args],
            cwd=root,
            env=env,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 124, f"Error: {' '.join(args)} timed out after {timeout:g} seconds"
    except OSError as exc:
        reason = plain_text(exc.strerror or "cannot run")
        return 1, f"Error: {' '.join(args)} could not run: {reason}"
    raw = (result.stdout or b"") + (b"\n" + result.stderr if result.stderr else b"")
    text = raw.decode("utf-8", errors="replace")
    return result.returncode, text


def clean_lines(text, root):
    cleaned = text.replace(str(root), ".")
    lines = []
    for raw in cleaned.splitlines():
        line = plain_text(raw)
        if not line:
            continue
        if len(line) > MAX_LINE_CHARS:
            line = line[:MAX_LINE_CHARS] + " ..."
        lines.append(line)
    return lines


def finding_lines(text, root):
    lines = clean_lines(text, root)
    bullets = [line for line in lines if line.startswith("- ")]
    if bullets:
        return bullets[:3]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return errors[:3]
    return lines[-1:]


def build_fixture(root, env):
    copy_repo_parts(root)
    canon_archive = write_canon_archive(root)
    print_rules_path = root / "spec" / "print_rules.json"
    if not print_rules_path.is_file():
        raise RehearsalError("spec/print_rules.json is missing")
    print_rules = read_json_file(print_rules_path)

    code, output = run_child(
        root, env, ["scripts/new_issue.py", "1"], timeout=60
    )
    if code != 0:
        raise RehearsalError(
            "cannot create the fixture issue from the template: "
            + (finding_lines(output, root) or ["new_issue.py failed"])[0]
        )
    script_path = root / "script" / ISSUE / "script.md"
    if not script_path.is_file():
        raise RehearsalError(
            "script/issue-01/script.md was not created from the template"
        )
    generated = script_path.read_text(encoding="utf-8")
    script_path.write_text(fill_fixture_script(generated), encoding="utf-8")

    lettering_path = root / "lettering" / f"{ISSUE}.md"
    lettering_path.write_text(
        LETTERING_TEXT.format(
            caption=FIXTURE_CAPTION,
            line_two=FIXTURE_LINE_TWO,
            line_three=FIXTURE_LINE_THREE,
        ),
        encoding="utf-8",
    )

    width, height = page_size_pixels(print_rules)
    page_bytes = png_bytes(width, height)
    pages_dir = root / "pages" / ISSUE
    pages_dir.mkdir(parents=True)
    (pages_dir / "page-01.png").write_bytes(page_bytes)
    (pages_dir / "page-02.png").write_bytes(page_bytes)
    panels_dir = root / "panels" / ISSUE
    panels_dir.mkdir(parents=True)
    panel_bytes = png_bytes(64, 64)
    for index in (1, 2, 3):
        (panels_dir / f"{ISSUE}_p{index:02d}_inks.png").write_bytes(panel_bytes)
    code, output = run_child(
        root, env, ["scripts/build_epub.py"], timeout=60
    )
    if code != 0:
        raise RehearsalError(
            "cannot build the fixture EPUB: "
            + (finding_lines(output, root) or ["build_epub.py failed"])[0]
        )
    return canon_archive


def break_page_plan(root, _env, _canon_archive):
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    wanted = "## Page 1\n"
    if text.count(wanted) != 1:
        raise RehearsalError(
            "cannot break the fixture page plan: '## Page 1' is missing"
        )
    path.write_text(
        text.replace(wanted, wanted + "\n" + wanted, 1),
        encoding="utf-8",
    )


def break_script(root, _env, _canon_archive):
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    start = text.index("### Panel 2")
    end = text.index("## Page 2")
    path.write_text(
        text[:start] + EMPTY_PANEL_TWO + text[end:], encoding="utf-8"
    )


def break_panel_spec(root, _env, _canon_archive):
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("- Shape: half width", "- Shape: quarter width", 1),
        encoding="utf-8",
    )


def break_dialogue_budget(root, _env, _canon_archive):
    words = " ".join(["a"] * 31)
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            f"- Dialogue (CHARACTER): {FIXTURE_LINE_TWO}",
            f"- Dialogue (CHARACTER): {words}",
            1,
        ),
        encoding="utf-8",
    )


def _replace_first_page_image(root, width, height):
    path = root / "pages" / ISSUE / "page-01.png"
    path.write_bytes(png_bytes(width, height))


def break_ppi(root, _env, _canon_archive):
    print_rules = read_json_file(root / "spec" / "print_rules.json")
    ppi = float(print_rules["required_ppi"])
    trim_w = float(print_rules["trim"]["width"]["in"])
    trim_h = float(print_rules["trim"]["height"]["in"])
    full_w = required_pixels(trim_w, ppi)
    width = max(1, full_w - 1)
    height = max(1, int(round(width * trim_h / trim_w)))
    _replace_first_page_image(root, width, height)


def break_bleed(root, _env, _canon_archive):
    print_rules = read_json_file(root / "spec" / "print_rules.json")
    width, height = trim_size_pixels(print_rules)
    _replace_first_page_image(root, width, height)


def break_lfs(root, _env, _canon_archive):
    path = root / "pages" / ISSUE / "page-01.png"
    if not path.is_file():
        raise RehearsalError(
            "cannot break the fixture for LFS: "
            f"pages/{ISSUE}/page-01.png is missing"
        )
    path.write_bytes(
        b"version https://git-lfs.github.com/spec/v1\n"
        b"oid sha256:" + b"0" * 64 + b"\n"
        b"size 12345\n"
    )


def break_continuity(root, _env, _canon_archive):
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    if FIXTURE_SUMMARY not in text:
        raise RehearsalError(
            "cannot break the fixture continuity: summary is missing"
        )
    patched = FIXTURE_SUMMARY + " TestAlpha waits. TestPilot (pilot) waits."
    path.write_text(text.replace(FIXTURE_SUMMARY, patched, 1), encoding="utf-8")
    second = root / "script" / "issue-02"
    if second.exists():
        raise RehearsalError(
            "cannot break the fixture continuity: script/issue-02 exists"
        )
    second.mkdir()
    (second / "script.md").write_text(
        CONTINUITY_SECOND_ISSUE, encoding="utf-8"
    )


def break_page_proof(root, _env, _canon_archive):
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    wanted = "- Shape: half width"
    if text.count(wanted) != 1:
        raise RehearsalError(
            "cannot break the fixture page proof: "
            "'- Shape: half width' is missing"
        )
    path.write_text(
        text.replace(wanted, "- Shape: no size", 1), encoding="utf-8"
    )


def break_lettering(root, _env, _canon_archive):
    path = root / "lettering" / f"{ISSUE}.md"
    text = path.read_text(encoding="utf-8")
    words = " ".join(["aaaaaaaaaa"] * 17)
    path.write_text(
        text.replace(FIXTURE_LINE_TWO, words, 1), encoding="utf-8"
    )


def break_panel_id(root, _env, _canon_archive):
    path = root / "lettering" / f"{ISSUE}.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text
        + "\n### Panel 9\n- Balloons: TEST FIXTURE ONLY fake extra.\n",
        encoding="utf-8",
    )


def break_margin(root, _env, _canon_archive):
    path = root / "spec" / "panel_rules.json"
    data = read_json_file(path)
    data["safe_margin"]["value"] = 2
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def break_spec_drift(root, _env, _canon_archive):
    path = root / "spec" / "panel_rules.json"
    data = read_json_file(path)
    data["version"] = 2
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def break_canon(root, _env, _canon_archive):
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(CANON_REF, BAD_CANON_REF, 1), encoding="utf-8")


def break_issue_ready(root, _env, _canon_archive):
    (root / "pages" / ISSUE / "page-02.png").unlink()


def break_missing_page(root, _env, _canon_archive):
    path = root / "pages" / ISSUE / "page-01.png"
    path.unlink()


def break_unknown_canon_name(root, _env, _canon_archive):
    path = root / BASELINE_REL
    data = read_json_file(path)
    key = f"KingVacua/VacuaInterval-Canon/characters/{CANON_ENTRY_NAME}.md"
    data.pop(key, None)
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def break_epub_access(root, _env, _canon_archive):
    path = root / "build" / "unacceptable.epub"
    if not path.is_file():
        raise RehearsalError("cannot break the fixture EPUB: file is missing")
    with zipfile.ZipFile(path, "r") as archive:
        items = [(info, archive.read(info)) for info in archive.infolist()]
    changed = False
    patched = []
    for info, data in items:
        if (
            not changed
            and info.filename.startswith("OEBPS/page-")
            and info.filename.endswith(".xhtml")
        ):
            text = data.decode("utf-8")
            new_text, count = re.subn(
                r'(<img\b[^>]*?)\s+alt="[^"]*"', r'\1', text, count=1
            )
            if count:
                data = new_text.encode("utf-8")
                changed = True
        patched.append((info, data))
    if not changed:
        raise RehearsalError("cannot remove alt text from the fixture EPUB")
    temp = path.with_name("unacceptable.tmp")
    with zipfile.ZipFile(temp, "w") as archive:
        for info, data in patched:
            archive.writestr(info, data)
    temp.replace(path)


def break_empty_repo(root, _env, _canon_archive):
    pages = root / "pages"
    if pages.exists():
        if pages.is_dir() and not pages.is_symlink():
            shutil.rmtree(pages)
        else:
            pages.unlink()
    script = root / "script"
    if script.is_dir():
        for child in script.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()


def break_page_art(root, _env, _canon_archive):
    path = root / "build" / "unacceptable.epub"
    if not path.is_file():
        raise RehearsalError("cannot break the fixture EPUB: file is missing")
    with zipfile.ZipFile(path, "r") as archive:
        items = [(info, archive.read(info)) for info in archive.infolist()]
    changed = False
    patched = []
    for info, data in items:
        if (
            not changed
            and info.filename.startswith("OEBPS/page-")
            and info.filename.endswith(".xhtml")
        ):
            text = data.decode("utf-8")
            new_text, count = re.subn(r"<img\b[^>]*>", "", text)
            if count:
                data = new_text.encode("utf-8")
                changed = True
        patched.append((info, data))
    if not changed:
        raise RehearsalError("cannot remove page art from the fixture EPUB")
    temp = path.with_name("unacceptable.tmp")
    with zipfile.ZipFile(temp, "w") as archive:
        for info, data in patched:
            archive.writestr(info, data)
    temp.replace(path)


BREAK_ACTIONS = {
    "page-plan": break_page_plan,
    "script": break_script,
    "panel-spec": break_panel_spec,
    "dialogue-budget": break_dialogue_budget,
    "lfs": break_lfs,
    "continuity": break_continuity,
    "print-check": break_ppi,
    "bleed": break_bleed,
    "lettering": break_lettering,
    "panel-id": break_panel_id,
    "margin": break_margin,
    "spec-drift": break_spec_drift,
    "canon": break_canon,
    "issue-ready": break_issue_ready,
    "missing-page": break_missing_page,
    "unknown-canon-name": break_unknown_canon_name,
    "epub-access": break_epub_access,
    "page-art": break_page_art,
}


def run_step_continuity(root, env):
    code, text = run_child(root, env, ["scripts/continuity_check.py"])
    lines = clean_lines(text, root)
    ok = code == 0 and any(
        line.startswith("ok (")
        and "names checked" in line
        and line.endswith("role gaps)")
        for line in lines
    )
    if ok:
        return True, []
    details = [
        line
        for line in lines
        if line.startswith("Error:") or line.startswith("Warning:")
    ]
    if details:
        return False, details[:4]
    return False, finding_lines(text, root)


def run_step_page_plan(root, env):
    code, text = run_child(root, env, ["scripts/page_plan_check.py"])
    lines = clean_lines(text, root)
    ok_lines = [
        line
        for line in lines
        if line.startswith("ok (") and line.endswith("panels checked)")
    ]
    if code == 0 and ok_lines:
        return True, []
    fails = [line for line in lines if line.startswith("FAIL:")]
    if fails:
        return False, fails[:3]
    errors = [line for line in lines if line.startswith("Error:")]
    return False, (errors or lines[-1:])[:3]


def run_step_script(root, env):
    code, text = run_child(root, env, ["scripts/issue_script_check.py"])
    ok = code == 0 and "OK: issue scripts passed all checks" in text
    return ok, [] if ok else finding_lines(text, root)


def run_step_panel(root, env):
    code, text = run_child(
        root, env, ["scripts/panel_spec.py", "--sheet", ISSUE]
    )
    expected = (
        f"Wrote build/spec/{ISSUE}.md and build/spec/{ISSUE}.json"
    )
    ok = code == 0 and expected in text
    return ok, [] if ok else finding_lines(text, root)


def run_step_budget(root, env):
    sheet_path = root / "build" / "spec" / f"{ISSUE}.json"
    if not sheet_path.is_file():
        return False, [
            f"build/spec/{ISSUE}.json is missing: the panel spec step did not "
            "write the layout sheet"
        ]
    try:
        data = json.loads(sheet_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return False, [f"build/spec/{ISSUE}.json: cannot read: {plain_text(exc)}"]
    warnings = data.get("warnings") if isinstance(data, dict) else None
    details = []
    if isinstance(warnings, list):
        for warning in warnings:
            if not isinstance(warning, dict) or not warning.get("message"):
                continue
            details.append(
                f"Warning: Page {warning.get('page')} Panel "
                f"{warning.get('panel')} (panel {warning.get('id')}): "
                "dialogue may be too long for this panel: "
                f"{warning.get('message')}."
            )
    return not details, details[:3]


def run_step_lfs(root, env):
    code, text = run_child(root, env, ["scripts/lfs_check.py"])
    lines = clean_lines(text, root)
    ok = code == 0 and any(
        line.startswith("ok (") and "files checked" in line for line in lines
    )
    return ok, [] if ok else finding_lines(text, root)


def run_step_print(root, env):
    code, text = run_child(
        root,
        env,
        ["scripts/print_check.py", "--sheet", ISSUE, f"pages/{ISSUE}"],
    )
    ok = code == 0 and "OK: print check passed" in text
    return ok, [] if ok else finding_lines(text, root)


def run_step_lettering(root, env):
    code, text = run_child(root, env, ["scripts/lettering_check.py"])
    ok = code == 0 and "OK: lettering passed all checks" in text
    return ok, [] if ok else finding_lines(text, root)


def run_step_spec_drift(root, env):
    code, text = run_child(root, env, ["scripts/spec_drift_check.py"])
    ok = code == 0 and "OK: spec drift check passed" in text
    if ok:
        return True, []
    lines = clean_lines(text, root)
    fails = [line for line in lines if line.startswith("FAIL:")]
    if fails:
        return False, fails[:3]
    errors = [line for line in lines if line.startswith("Error:")]
    return False, (errors or lines[-1:])[:3]


def run_step_canon(root, env):
    code, text = run_child(root, env, ["scripts/canon_ref_check.py"])
    ok = code == 0 and "OK: canon references passed all checks" in text
    return ok, [] if ok else finding_lines(text, root)


def run_step_ready(root, env):
    code, text = run_child(
        root, env, ["scripts/issue_ready.py", "--issue", ISSUE]
    )
    ok = code == 0 and "Result: ready" in text
    if ok:
        return True, []
    lines = clean_lines(text, root)
    bad = [
        line
        for line in lines
        if ": not ready:" in line or ": unknown:" in line
    ]
    details = bad[:2]
    if not details:
        details = [
            line
            for line in lines
            if line.startswith("Result:") or line.startswith("Error:")
        ][:2]
    return False, details or lines[-1:]


def run_step_epub_access(root, env):
    code, text = run_child(
        root, env, ["scripts/epub_access_check.py", "build/unacceptable.epub"]
    )
    lines = clean_lines(text, root)
    ok_lines = [
        line
        for line in lines
        if line.startswith("ok (") and line.endswith("chapters checked)")
    ]
    if code == 0 and ok_lines:
        return True, ok_lines[:1]
    fails = [line for line in lines if line.startswith("FAIL:")]
    if fails:
        return False, fails[:3]
    errors = [line for line in lines if line.startswith("Error:")]
    return False, (errors or lines[-1:])[:3]


STEP_RUNNERS = {
    STEP_CONTINUITY: run_step_continuity,
    STEP_PAGE_PLAN: run_step_page_plan,
    STEP_SCRIPT: run_step_script,
    STEP_PANEL: run_step_panel,
    STEP_BUDGET: run_step_budget,
    STEP_LFS: run_step_lfs,
    STEP_PRINT: run_step_print,
    STEP_LETTERING: run_step_lettering,
    STEP_DRIFT: run_step_spec_drift,
    STEP_CANON: run_step_canon,
    STEP_READY: run_step_ready,
    STEP_EPUB_ACCESS: run_step_epub_access,
}


def run_chain(root, env):
    results = []
    for step in STEPS:
        ok, details = STEP_RUNNERS[step](root, env)
        print(f"{'PASS' if ok else 'FAIL'} {step}")
        if ok:
            for line in details:
                print(line)
        else:
            for line in details:
                print(f"  {line}")
        sys.stdout.flush()
        results.append((step, ok))
    return results


def first_failure(results):
    for step, ok in results:
        if not ok:
            return step
    return None


def run_empty_repo_break(root, env):
    break_empty_repo(root, env, root / ".rehearsal-canon.zip")
    plan_code, plan_text = run_child(
        root, env, ["scripts/page_plan_check.py"]
    )
    digest_code, digest_text = run_child(
        root, env, ["scripts/ready_digest.py"]
    )
    plan_lines = clean_lines(plan_text, root)
    digest_lines = clean_lines(digest_text, root)
    plan_line = next(
        (line for line in plan_lines if line.startswith("ok (")), ""
    )
    plan_ok = (
        plan_code == 0
        and plan_line == "ok (0 pages, 0 panels checked)"
        and not any(line.startswith("Error:") for line in plan_lines)
    )
    digest_ok = (
        digest_code == 0
        and "No pages yet." in digest_lines
        and "No script yet." in digest_lines
        and "Pages with art: 0" in digest_lines
        and "Pages without art: 0" in digest_lines
        and "Panels without a script id: 0" in digest_lines
        and not any(line.startswith("Error:") for line in digest_lines)
    )
    print(f"{'PASS' if plan_ok else 'FAIL'} empty state page plan")
    if plan_ok:
        print(plan_line)
    else:
        for line in plan_lines[:3]:
            print(f"  {line}")
    print(f"{'PASS' if digest_ok else 'FAIL'} empty state digest")
    if digest_ok:
        for line in digest_lines:
            print(line)
    else:
        for line in digest_lines[:3]:
            print(f"  {line}")
    if plan_ok and digest_ok:
        print(
            "OK: break 'empty-repo' reported the empty state in digest "
            "and page plan"
        )
        return 0
    print(
        "Error: break 'empty-repo' did not report the empty state in "
        "digest and page plan"
    )
    return 1


def run_page_proof_break(root, env):
    break_page_proof(root, env, root / ".rehearsal-canon.zip")
    code, text = run_child(root, env, ["scripts/page_proof.py"])
    lines = clean_lines(text, root)
    expected = BREAKS["page-proof"]["needle"]
    if code != 0 and any(line == expected for line in lines):
        print("FAIL page proof")
        for line in lines:
            if line.startswith("Error:"):
                print(f"  {line}")
                break
        print("CAUGHT: break 'page-proof' refused by page proof")
        return 0
    if code == 0:
        print("PASS page proof")
        print(
            "Error: break 'page-proof' was not caught by page proof"
        )
        return 1
    print("FAIL page proof")
    for line in lines[:4]:
        print(f"  {line}")
    print(
        "Error: break 'page-proof' printed the wrong refusal for page proof"
    )
    return 1


def run_rehearsal(break_name):
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="book-rehearsal-") as tmp:
        root = Path(tmp)
        env = base_env(root, root / ".rehearsal-canon.zip")
        canon_archive = build_fixture(root, env)
        env = base_env(root, canon_archive)
        if break_name == "empty-repo":
            return run_empty_repo_break(root, env)
        if break_name == "page-proof":
            return run_page_proof_break(root, env)
        if break_name is not None:
            BREAK_ACTIONS[break_name](root, env, canon_archive)
        results = run_chain(root, env)
    elapsed = time.perf_counter() - started
    caught = first_failure(results)

    if break_name is None:
        if caught is None:
            print(
                "OK: book rehearsal passed all "
                f"{len(STEPS)} steps in "
                f"{elapsed:.1f} seconds"
            )
            return 0
        print(f"FAILED: first failure caught by {caught}")
        return 1

    expected = BREAKS[break_name]["step"]
    if caught == expected:
        print(
            f"CAUGHT: break '{break_name}' refused by {expected}"
        )
        return 0
    if caught is None:
        print(
            f"Error: break '{break_name}' was not caught by {expected}"
        )
        return 1
    print(
        f"Error: break '{break_name}' was caught by {caught}, not by "
        f"{expected}"
    )
    return 1


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args["help"]:
            print_usage()
            return 0
        return run_rehearsal(args["break"])
    except RehearsalError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except OSError as exc:
        print(f"Error: {plain_text(exc.strerror or 'filesystem error')}")
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
