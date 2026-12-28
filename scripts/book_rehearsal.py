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
import contextlib
import hashlib
import importlib.util
import io
import itertools
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
import zlib
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
REPO = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402
import panel_spec  # noqa: E402
from book_rehearsal_cases import (
    BAD_CANON_REF,
    BASELINE_REL,
    BREAKS,
    BREAK_ALIASES,
    CANON_ENTRY_NAME,
    CANON_ID,
    CANON_REF,
    CONTINUITY_SECOND_ISSUE,
    EMPTY_PANEL_TWO,
    FIXTURE_CAPTION,
    FIXTURE_LINE_THREE,
    FIXTURE_LINE_TWO,
    FIXTURE_SUMMARY,
    FIXTURE_TITLE,
    ISSUE,
    LETTERING_TEXT,
    MAX_LINE_CHARS,
    PAGE_ONE_FOUR,
    STEPS,
    STEP_BUDGET,
    STEP_CANON,
    STEP_CONTINUITY,
    STEP_DRIFT,
    STEP_EPUB_ACCESS,
    STEP_HANDOFF,
    STEP_LETTERING,
    STEP_LFS,
    STEP_PAGE_PLAN,
    STEP_PANEL,
    STEP_PDF,
    STEP_PRINT,
    STEP_READY,
    STEP_SCRIPT,
    STEP_TIMEOUT,
)


class RehearsalError(Exception):
    """One plain error line for bad input or a broken fixture."""


_CHILD_SEQUENCE = itertools.count()
STEP_TIMEOUT_ENV = "BOOK_REHEARSAL_STEP_TIMEOUT"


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
        "lettering check, spec drift, canon reference check, issue_ready.py,\n"
        "the EPUB access check and the PDF build and check. Print one PASS or\n"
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
        (r"^Page count:.*$", "Page count: 4"),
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
    pages = PAGE_ONE_FOUR.format(
        caption=FIXTURE_CAPTION,
        line_two=FIXTURE_LINE_TWO,
        line_three=FIXTURE_LINE_THREE,
    )
    text = text.replace("## Continuity checks", pages + "## Continuity checks", 1)
    return text


def fixture_template(generated):
    """Return the old issue template with no pages or placeholder paragraph."""
    out = []
    skip_pages = False
    for line in generated.splitlines():
        if skip_pages:
            if line.strip() == "## Continuity checks":
                skip_pages = False
                out.append(line)
            continue
        if line.startswith("## Page "):
            skip_pages = True
            continue
        if line.strip() == "One paragraph.":
            continue
        out.append(line)
    return "\n".join(out).strip() + "\n"


def configured_step_timeout(env=None):
    source = os.environ if env is None else env
    raw = source.get(STEP_TIMEOUT_ENV, "").strip()
    if not raw:
        return float(STEP_TIMEOUT)
    try:
        value = float(raw)
    except ValueError:
        raise RehearsalError(
            f"{STEP_TIMEOUT_ENV}: must be a positive number of seconds"
        ) from None
    if not (0 < value <= 3600):
        raise RehearsalError(
            f"{STEP_TIMEOUT_ENV}: must be a positive number of seconds"
        )
    return value


def run_child(root, env, args, timeout=None):
    label = " ".join(args)
    if not args:
        return 1, "Error:  could not run: cannot run"
    root_path = Path(root)
    script = root_path / args[0]
    if not script.is_file():
        return 1, f"Error: {label} could not run: No such file or directory"
    if timeout is None:
        timeout = configured_step_timeout()
    message = f"Error: {label} timed out after {timeout:g} seconds"
    scripts_dir = (root_path / "scripts").resolve()
    if scripts_dir.is_dir():
        names = {path.stem for path in scripts_dir.glob("*.py")}
        for cached_name in list(sys.modules):
            if cached_name not in names:
                continue
            cached = sys.modules.get(cached_name)
            filename = getattr(cached, "__file__", None)
            if not filename:
                continue
            try:
                parent = Path(filename).resolve().parent
            except (OSError, RuntimeError):
                continue
            if parent != scripts_dir:
                del sys.modules[cached_name]
    module_key = f"_book_rehearsal_child_{next(_CHILD_SEQUENCE)}"
    out = io.StringIO()
    err = io.StringIO()
    old_env = os.environ.copy()
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_dont_write = sys.dont_write_bytecode
    limit = None
    unavailable = None
    code = 0
    try:
        os.environ.clear()
        os.environ.update(env)
        os.chdir(str(root_path))
        sys.argv = [str(script), *args[1:]]
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        sys.dont_write_bytecode = True
        try:
            with time_limit(timeout, message) as limit:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    try:
                        spec = importlib.util.spec_from_file_location(
                            module_key, script
                        )
                        module = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(module)
                        try:
                            value = module.main()
                        except SystemExit as exc:
                            value = exc.code
                            if value is None:
                                code = 0
                            elif isinstance(value, int):
                                code = value
                            else:
                                err.write(f"{value}\n")
                                code = 1
                        else:
                            if value is None:
                                code = 0
                            elif isinstance(value, bool):
                                code = 0 if value else 1
                            elif isinstance(value, int):
                                code = value
                            else:
                                code = 0 if value else 1
                    except SystemExit as exc:
                        value = exc.code
                        if value is None:
                            code = 0
                        elif isinstance(value, int):
                            code = value
                        else:
                            err.write(f"{value}\n")
                            code = 1
                    except Exception:
                        traceback.print_exc(file=err)
                        code = 1
        except TimeoutUnavailable as exc:
            unavailable = str(exc)
    except OSError as exc:
        reason = plain_text(exc.strerror or "cannot run")
        return 1, f"Error: {label} could not run: {reason}"
    finally:
        os.environ.clear()
        os.environ.update(old_env)
        sys.argv = old_argv
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_dont_write
        try:
            os.chdir(old_cwd)
        except OSError:
            pass
    if unavailable is not None:
        return 1, f"Error: {label} could not enforce time limit: {unavailable}"
    if limit is not None and limit.expired:
        return 124, message
    raw = out.getvalue() + ("\n" + err.getvalue() if err.getvalue() else "")
    return code, raw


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
        root, env, ["scripts/new_issue.py", ISSUE], timeout=60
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
    template_path = root / "script" / "_ISSUE_TEMPLATE.md"
    generated = template_path.read_text(encoding="utf-8")
    script_path.write_text(
        fill_fixture_script(fixture_template(generated)), encoding="utf-8"
    )
    script_text = script_path.read_text(encoding="utf-8")
    specs = panel_spec.issue_panels_text(script_text)
    shots = ("wide", "medium", "wide", "close", "wide")
    lenses = ("35mm", "50mm", "35mm", "85mm", "35mm")
    (root / "docs" / "art-review").mkdir(parents=True, exist_ok=True)
    records = []
    pose_records = []
    briefs = []
    for index, entry in enumerate(specs, start=1):
        panel_id = f"p{index:02d}"
        records.append(
            {
                "panel": panel_id,
                "page": entry["page"],
                "script_shot": "TEST FIXTURE ONLY fake shot.",
                "shot": shots[index - 1],
                "angle": "eye level",
                "lens": lenses[index - 1],
                "proportions": "pass",
                "anatomy_notes": "TEST FIXTURE ONLY true.",
                "camera_notes": "matches the declared shot.",
                "reviewer": "Buffy",
                "date": "2026-12-24",
                "result": "pass",
            }
        )
        figures = []
        if index == 1:
            figures = [
                {
                    "who": "Fixture Figure",
                    "posture": "stand",
                    "support": "both feet",
                    "joints": {"knee_side_l": 0},
                    "hands": {"right": "at side", "left": "at side"},
                    "contact": ["hands at side"],
                    "gaze": "ahead",
                }
            ]
        pose_records.append(
            {
                "panel": panel_id,
                "figures": figures,
                "action": "stand" if index == 1 else "still",
                "result": "pass",
                "note": "TEST FIXTURE ONLY reviewed.",
                "reviewer": "Buffy",
                "date": "2026-12-24",
            }
        )
        briefs.append(
            {
                "panel": panel_id,
                "essentials": "TEST FIXTURE ONLY fake essentials.",
                "essences": {
                    "emotion": "resolve",
                    "body_signal": "TEST FIXTURE ONLY steady.",
                    "sensory": "TEST FIXTURE ONLY cool.",
                },
                "vibes": {
                    "light": "one lamp",
                    "weather": "rain",
                    "palette": ["grey", "blue", "amber"],
                    "texture": "wet concrete",
                    "sound": "rain hiss",
                },
                "depths": {
                    "foreground": "fixture foreground " + panel_id,
                    "middle_ground": "fixture middle " + panel_id,
                    "background": "fixture background " + panel_id,
                },
                "continuity_carry": "TEST FIXTURE ONLY carry.",
                "uniformity": 5,
                "world_state": {
                    "condition": "Healthy",
                    "pain": 0,
                    "fatigue": 0,
                },
            }
        )
    (root / "docs" / "art-review" / f"{ISSUE}.json").write_text(
        json.dumps({"issue": ISSUE, "records": records}, indent=1) + "\n",
        encoding="utf-8",
    )
    (root / "poses").mkdir(exist_ok=True)
    (root / "poses" / f"{ISSUE}.json").write_text(
        json.dumps({"issue": ISSUE, "records": pose_records}, indent=1) + "\n",
        encoding="utf-8",
    )
    (root / "scenes").mkdir(exist_ok=True)
    (root / "scenes" / f"{ISSUE}.json").write_text(
        json.dumps({"issue": ISSUE, "briefs": briefs}, indent=1) + "\n",
        encoding="utf-8",
    )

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
    for index in (1, 2, 3, 4):
        (pages_dir / f"page-{index:02d}.png").write_bytes(page_bytes)
    panels_dir = root / "panels" / ISSUE
    panels_dir.mkdir(parents=True)
    for entry in specs:
        index = entry["index"]
        panel_bytes = png_bytes(entry["width"], entry["height"])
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
    patched = "TEST FIXTURE ONLY. TestAlpha waits. TestPilot (pilot) waits."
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


def break_proof_sheet(root, env, canon_archive):
    break_page_proof(root, env, canon_archive)


def break_body(root, _env, _canon_archive):
    path = root / "poses" / f"{ISSUE}.json"
    data = read_json_file(path)
    records = data.get("records", [])
    if not records or not records[0].get("figures"):
        raise RehearsalError(
            "cannot break the fixture body: p01 figure record is missing"
        )
    records[0]["figures"][0].setdefault("joints", {})["knee_side_l"] = 30
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


def break_cinematic(root, _env, _canon_archive):
    path = root / "docs" / "art-review" / f"{ISSUE}.json"
    data = read_json_file(path)
    records = [
        record
        for record in data.get("records", [])
        if record.get("panel") != "p01"
    ]
    data["records"] = records
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


def break_scene(root, _env, _canon_archive):
    path = root / "scenes" / f"{ISSUE}.json"
    data = read_json_file(path)
    briefs = data.get("briefs", [])
    if not briefs:
        raise RehearsalError(
            "cannot break the fixture scene: p01 brief is missing"
        )
    briefs[0].setdefault("depths", {})["foreground"] = ""
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


def break_spreads(root, _env, _canon_archive):
    path = root / "script" / ISSUE / "script.md"
    text = path.read_text(encoding="utf-8")
    start = text.find("## Page 4\n")
    end = text.find("## Continuity checks")
    if start < 0 or end < 0 or end <= start:
        raise RehearsalError(
            "cannot break the fixture spreads: Page 4 block is missing"
        )
    path.write_text(text[:start] + text[end:], encoding="utf-8")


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


def _drop_last_pdf_page(data):
    pages_marker = data.find(b"/Type /Pages")
    if pages_marker < 0:
        raise RehearsalError("cannot break the fixture PDF: page tree is missing")
    end = data.find(b"endobj", pages_marker)
    if end < 0:
        raise RehearsalError("cannot break the fixture PDF: page tree is not closed")
    segment = data[pages_marker:end]
    kids_match = re.search(rb"/Kids\s*\[([^\]]*)\]", segment, re.S)
    if not kids_match:
        raise RehearsalError("cannot break the fixture PDF: page kids are missing")
    kids_body = kids_match.group(1)
    refs = list(re.finditer(rb"\d+\s+0\s+R", kids_body))
    if not refs:
        raise RehearsalError("cannot break the fixture PDF: page kids are empty")
    last = refs[-1]
    new_kids = (
        kids_body[: last.start()]
        + b" " * (last.end() - last.start())
        + kids_body[last.end() :]
    )
    segment = (
        segment[: kids_match.start(1)]
        + new_kids
        + segment[kids_match.end(1) :]
    )
    count_match = re.search(rb"/Count\s+(\d+)", segment)
    if not count_match:
        raise RehearsalError("cannot break the fixture PDF: page count is missing")
    old_count = count_match.group(1)
    new_count = str(max(0, int(old_count) - 1)).encode("ascii")
    if len(new_count) < len(old_count):
        new_count = new_count.rjust(len(old_count), b"0")
    if len(new_count) != len(old_count):
        raise RehearsalError("cannot break the fixture PDF: page count width")
    segment = (
        segment[: count_match.start(1)]
        + new_count
        + segment[count_match.end(1) :]
    )
    return data[:pages_marker] + segment + data[end:]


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
    "spreads": break_spreads,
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
    if code == 0 and page_plan_counts(lines) is not None:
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


def run_step_pdf(root, env):
    code, text = run_child(root, env, ["scripts/build_pdf.py"])
    lines = clean_lines(text, root)
    ok_lines = [
        line
        for line in lines
        if line.startswith("ok (") and line.endswith("pages written)")
    ]
    if code != 0 or not ok_lines:
        return False, finding_lines(text, root)
    code, text = run_child(root, env, ["scripts/pdf_check.py"])
    lines = clean_lines(text, root)
    pdf_lines = [
        line
        for line in lines
        if line.startswith("ok (") and line.endswith("0 problems)")
    ]
    if code == 0 and pdf_lines:
        return True, pdf_lines[:1]
    return False, finding_lines(text, root)


def run_step_handoff(root, env):
    code, text = run_child(root, env, ["scripts/print_handoff.py"])
    lines = clean_lines(text, root)
    ok_lines = [
        line
        for line in lines
        if line.startswith("ok (") and line.endswith("folders written)")
    ]
    if code != 0 or not ok_lines:
        return False, finding_lines(text, root)
    code, text = run_child(root, env, ["scripts/handoff_check.py"])
    lines = clean_lines(text, root)
    check_lines = [
        line
        for line in lines
        if line.startswith("ok (")
        and line.endswith("note lines, 0 problems)")
    ]
    if code == 0 and check_lines:
        return True, check_lines[:1]
    return False, finding_lines(text, root)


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
    STEP_PDF: run_step_pdf,
    STEP_HANDOFF: run_step_handoff,
}


def run_chain(root, env, stop_on_fail=False):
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
        if stop_on_fail and not ok:
            break
    return results


def first_failure(results):
    for step, ok in results:
        if not ok:
            return step
    return None


PAGE_PLAN_MARKER_RE = re.compile(
    r"^PAGE_PLAN pages=([0-9]+) panels=([0-9]+)$"
)


def page_plan_counts(lines):
    """Return the (pages, panels) counts from the planner marker, or None."""
    found = []
    for line in lines:
        match = PAGE_PLAN_MARKER_RE.match(line)
        if match:
            found.append((int(match.group(1)), int(match.group(2))))
    if len(found) != 1:
        return None
    return found[0]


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
    plan_counts = page_plan_counts(plan_lines)
    plan_ok = (
        plan_code == 0
        and plan_counts == (0, 0)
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
        for line in plan_lines:
            if line.startswith("ok ("):
                print(line)
                break
        print(f"PAGE_PLAN pages={plan_counts[0]} panels={plan_counts[1]}")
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


def run_proof_sheet_break(root, env):
    break_proof_sheet(root, env, root / ".rehearsal-canon.zip")
    code, text = run_child(root, env, ["scripts/proof_sheet.py"])
    lines = clean_lines(text, root)
    expected = BREAKS["proof-sheet"]["needle"]
    if code != 0 and any(line == expected for line in lines):
        print("FAIL proof sheet")
        for line in lines:
            if line.startswith("Error:"):
                print(f"  {line}")
                break
        print("CAUGHT: break 'proof-sheet' refused by proof sheet")
        return 0
    if code == 0:
        print("PASS proof sheet")
        print(
            "Error: break 'proof-sheet' was not caught by proof sheet"
        )
        return 1
    print("FAIL proof sheet")
    for line in lines[:4]:
        print(f"  {line}")
    print(
        "Error: break 'proof-sheet' printed the wrong refusal for proof "
        "sheet"
    )
    return 1


def run_single_check_break(root, env, script_name, step_label, break_name):
    code, text = run_child(root, env, [f"scripts/{script_name}"])
    lines = clean_lines(text, root)
    expected = BREAKS[break_name]["needle"]
    if code != 0 and any(line == expected for line in lines):
        print(f"FAIL {step_label}")
        print(f"  {expected}")
        print(f"CAUGHT: break '{break_name}' refused by {step_label}")
        return 0
    if code == 0:
        print(f"PASS {step_label}")
        print(f"Error: break '{break_name}' was not caught by {step_label}")
        return 1
    print(f"FAIL {step_label}")
    for line in lines[:4]:
        print(f"  {line}")
    print(
        f"Error: break '{break_name}' printed the wrong refusal for "
        f"{step_label}"
    )
    return 1


def run_spreads_break(root, env):
    break_spreads(root, env, root / ".rehearsal-canon.zip")
    code, text = run_child(root, env, ["scripts/spread_check.py"])
    lines = clean_lines(text, root)
    expected = BREAKS["spreads"]["needle"]
    if code != 0 and any(line == expected for line in lines):
        print("FAIL spread check")
        print(f"  {expected}")
        print("CAUGHT: break 'spreads' refused by spread check")
        return 0
    if code == 0:
        print("PASS spread check")
        print("Error: break 'spreads' was not caught by spread check")
        return 1
    print("FAIL spread check")
    for line in lines[:4]:
        print(f"  {line}")
    print("Error: break 'spreads' printed the wrong refusal for spread check")
    return 1


def run_pdf_break(root, env):
    code, text = run_child(root, env, ["scripts/build_pdf.py"])
    if code != 0:
        print("FAIL pdf")
        for line in finding_lines(text, root)[:3]:
            print(f"  {line}")
        print("Error: break 'pdf' could not build the fixture PDF")
        return 1
    pdf_path = root / "build" / "pdf" / f"{ISSUE}.pdf"
    if not pdf_path.is_file():
        print("FAIL pdf")
        print("Error: break 'pdf' could not find the built fixture PDF")
        return 1
    try:
        pdf_path.write_bytes(_drop_last_pdf_page(pdf_path.read_bytes()))
    except (OSError, RehearsalError) as exc:
        print("FAIL pdf")
        print(f"Error: {plain_text(str(exc))}")
        return 1
    code, text = run_child(root, env, ["scripts/pdf_check.py"])
    lines = clean_lines(text, root)
    expected = BREAKS["pdf"]["needle"]
    if code != 0 and any(line == expected for line in lines):
        print("FAIL pdf")
        print(f"  {expected}")
        print("CAUGHT: break 'pdf' refused by pdf")
        return 0
    if code == 0:
        print("PASS pdf")
        print("Error: break 'pdf' was not caught by pdf")
        return 1
    print("FAIL pdf")
    for line in lines[:4]:
        print(f"  {line}")
    print("Error: break 'pdf' printed the wrong refusal for pdf")
    return 1


def run_publish_break(root, env):
    break_bleed(root, env, root / ".rehearsal-canon.zip")
    code, text = run_child(
        root, env, ["scripts/publish_check.py", ISSUE]
    )
    lines = clean_lines(text, root)
    expected = BREAKS["publish"]["needle"]
    step_lines = [
        line
        for line in lines
        if line.startswith("issue ready: FAIL:")
        and "no bleed area" in line
    ]
    final_lines = [
        line
        for line in lines
        if line.startswith(expected)
    ]
    if code != 0 and step_lines and final_lines:
        print("FAIL publish check")
        print(f"  {step_lines[0]}")
        print(f"  {final_lines[-1]}")
        print(
            "CAUGHT: break 'publish' refused by publish check at step "
            "issue ready"
        )
        return 0
    if code == 0:
        print("PASS publish check")
        print("Error: break 'publish' was not caught by publish check")
        return 1
    print("FAIL publish check")
    for line in lines[:4]:
        print(f"  {line}")
    print(
        "Error: break 'publish' printed the wrong refusal for publish "
        "check"
    )
    return 1


def run_publish_symlink_break(root, env):
    build = root / "build"
    if not build.is_dir() or build.is_symlink():
        print("FAIL publish check")
        print(
            "Error: break 'publish-symlink' could not find the fixture "
            "build folder"
        )
        return 1
    outside = root.parent / f"{root.name}-outside-publish"
    pub = build / "publish"
    try:
        if outside.exists():
            shutil.rmtree(outside)
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n", encoding="utf-8")
        if pub.exists() or pub.is_symlink():
            if pub.is_symlink() or pub.is_file():
                pub.unlink()
            else:
                shutil.rmtree(pub)
        pub.symlink_to(outside, target_is_directory=True)
        code, text = run_child(
            root, env, ["scripts/publish_check.py", ISSUE]
        )
        lines = clean_lines(text, root)
        expected = BREAKS["publish-symlink"]["needle"]
        if code != 0 and lines == [expected]:
            print("FAIL publish check")
            print(f"  {expected}")
            print(
                "CAUGHT: break 'publish-symlink' refused by publish check "
                "at step build guard"
            )
            return 0
        if code == 0:
            print("PASS publish check")
            print(
                "Error: break 'publish-symlink' was not caught by publish "
                "check"
            )
            return 1
        print("FAIL publish check")
        for line in lines[:4]:
            print(f"  {line}")
        print(
            "Error: break 'publish-symlink' printed the wrong refusal for "
            "publish check"
        )
        return 1
    except OSError as exc:
        print("FAIL publish check")
        print(f"Error: {plain_text(exc.strerror or 'cannot set up symlink')}")
        return 1
    finally:
        try:
            if pub.is_symlink():
                pub.unlink()
        except OSError:
            pass
        shutil.rmtree(outside, ignore_errors=True)


def run_handoff_break(root, env):
    code, text = run_child(root, env, ["scripts/print_handoff.py"])
    if code != 0:
        print("FAIL handoff")
        for line in finding_lines(text, root)[:3]:
            print(f"  {line}")
        print("Error: break 'handoff' could not build the fixture handoff")
        return 1
    handoff_dir = root / "build" / "handoff" / ISSUE
    checklist = handoff_dir / "checklist.txt"
    if not checklist.is_file():
        print("FAIL handoff")
        print(
            "Error: break 'handoff' could not find the fixture handoff "
            "checklist"
        )
        return 1
    try:
        checklist.unlink()
    except OSError as exc:
        print("FAIL handoff")
        print(f"Error: {plain_text(str(exc))}")
        return 1
    code, text = run_child(root, env, ["scripts/handoff_check.py"])
    lines = clean_lines(text, root)
    expected = BREAKS["handoff"]["needle"]
    errors = [line for line in lines if line.startswith("Error:")]
    if code != 0 and errors == [expected]:
        print("FAIL handoff")
        print(f"  {expected}")
        print("CAUGHT: break 'handoff' refused by handoff")
        return 0
    if code == 0:
        print("PASS handoff")
        print("Error: break 'handoff' was not caught by handoff")
        return 1
    print("FAIL handoff")
    for line in lines[:4]:
        print(f"  {line}")
    print("Error: break 'handoff' printed the wrong refusal for handoff")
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
        if break_name == "proof-sheet":
            return run_proof_sheet_break(root, env)
        if break_name == "body":
            break_body(root, env, canon_archive)
            return run_single_check_break(
                root, env, "body_check.py", "body check", "body"
            )
        if break_name == "cinematic":
            break_cinematic(root, env, canon_archive)
            return run_single_check_break(
                root, env, "cinematic_check.py", "cinematic check", "cinematic"
            )
        if break_name == "scene":
            break_scene(root, env, canon_archive)
            return run_single_check_break(
                root, env, "scene_engine.py", "scene engine", "scene"
            )
        if break_name == "spreads":
            return run_spreads_break(root, env)
        if break_name == "pdf":
            return run_pdf_break(root, env)
        if break_name == "handoff":
            return run_handoff_break(root, env)
        if break_name == "publish":
            return run_publish_break(root, env)
        if break_name == "publish-symlink":
            return run_publish_symlink_break(root, env)
        if break_name is not None:
            BREAK_ACTIONS[break_name](root, env, canon_archive)
        results = run_chain(root, env, stop_on_fail=break_name is not None)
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
        configured_step_timeout()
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
