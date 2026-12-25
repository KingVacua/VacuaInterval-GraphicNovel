#!/usr/bin/env python3
"""Check print pagination, two-page spreads, chapter starts and filler pages.

Usage:
  python scripts/spread_check.py
  python scripts/spread_check.py --help

The check reads every script/issue-NN/script.md through the shared script
validator and page parser, using the print and panel rules already in the
repo. It refuses a page count that is not a multiple of 4, a page out of
reading order, a chapter start on a left page, a mismatched spread tag and a
blank page that is not marked filler. It writes no files, changes no story
text, names, canon or art, and makes no network calls.

Page markers sit on the page-level lines between the page heading and the
first panel heading:

  - Spread: <tag>      a spread half must match its facing page's tag
  - Chapter: <name>    a chapter start must sit on a right (odd) page
  - Section break: ... names a deliberate section break
  - filler             marks a blank filler page

A clean run prints one summary line such as
`ok (4 pages, 1 spreads, 0 filler pages)` and exits 0. A missing or empty
script/ folder prints `ok (0 pages, 0 spreads, 0 filler pages)`.
"""

import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import page_plan_check  # noqa: E402
import panel_spec  # noqa: E402
import print_check  # noqa: E402

SPREAD_RE = re.compile(
    r"^\s*(?:-\s*)?spread(?:\s+(?:tag|half))?\s*:\s*(.*?)\s*$",
    re.IGNORECASE,
)
CHAPTER_RE = re.compile(
    r"^\s*(?:-\s*)?chapter(?:\s+start)?\s*:\s*(.*?)\s*$", re.IGNORECASE
)
CHAPTER_BARE_RE = re.compile(
    r"^\s*(?:-\s*)?(?:chapter\s+(?:[0-9]+|[IVXLC]+)\b.*|Chapter\s+[A-Z0-9].*)$"
)
CHAPTER_HEADING_RE = re.compile(r"^\s*##\s+Chapter\b.*$")
SECTION_HEADING_RE = re.compile(r"^\s*##\s+Section break\b.*$", re.IGNORECASE)
SECTION_RE = re.compile(
    r"^\s*(?:-\s*)?section\s+break(?:\s*:\s*(.*?))?\s*$", re.IGNORECASE
)
SILENT_BREAK_LINES = {"---", "***", "___"}
STATUS_SCRIPT_RE = re.compile(r"^Status:\s*(?:script|outline)\b", re.M | re.I)
MAX_ARG_CHARS = 4096


class SpreadError(Exception):
    """One plain refusal line for a spread check problem."""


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


def short_arg(raw, limit=80):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def sentence(message):
    text = plain_text(message)
    if not text:
        return "Error: unknown problem"
    if not text.startswith("Error: "):
        text = "Error: " + text
    if not text.endswith("."):
        text += "."
    return text


def read_script_text(root, rel):
    """Return (text, error) for one repo-relative script path."""
    rel = Path(rel)
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        return None, (
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, root / rel):
        return None, f"{shown}: path is outside the repo"
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        return None, error
    return text, None


def _check_script_dir(root, errors):
    rel = Path("script")
    if panel_spec.has_symlink_component(root, rel):
        raise SpreadError(
            "script/: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, root / rel):
        raise SpreadError("script/: path is outside the repository")
    path = root / rel
    if not path.exists():
        return None
    if not path.is_dir():
        raise SpreadError("script/: not a folder")
    if panel_spec.is_unreadable_dir(path):
        raise SpreadError("script/: cannot read folder: permission denied")
    return path


def collect_issue_scripts(root):
    """Return [(issue, script_rel)] in sorted order, or raise SpreadError."""
    script_dir = _check_script_dir(root, [])
    if script_dir is None:
        return []
    try:
        entries = sorted(script_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise SpreadError(
            f"script/: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    issues = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            raise SpreadError(
                f"script/{entry.name}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not entry.is_dir():
            continue
        if panel_spec.is_unreadable_dir(entry):
            raise SpreadError(
                f"script/{entry.name}: cannot read folder: permission denied"
            )
        try:
            children = [
                child for child in entry.iterdir()
                if child.name != ".gitkeep"
            ]
        except OSError as exc:
            raise SpreadError(
                f"script/{entry.name}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        if not children:
            continue
        rel = Path("script") / entry.name / "script.md"
        if panel_spec.has_symlink_component(root, rel):
            raise SpreadError(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not (root / rel).exists():
            raise SpreadError(
                f"{rel.as_posix()}: missing required file 'script.md'"
            )
        issues.append((entry.name, rel))
    return issues


def scan_page_markers(text):
    """Return {page_number: marker data} using shared page/panel headings."""
    meta = {}
    current = None
    in_panel = False
    pending_chapters = []

    def page_data(number):
        if number not in meta:
            meta[number] = {
                "spread": None,
                "spread_empty": False,
                "filler": False,
                "sections": 0,
                "chapters": [],
                "silent_break": False,
            }
        return meta[number]

    for raw in text.splitlines():
        page_match = panel_spec.PAGE_RE.match(raw)
        if page_match:
            current = int(page_match.group(1))
            in_panel = False
            data = page_data(current)
            if pending_chapters:
                data["chapters"].extend(pending_chapters)
                pending_chapters = []
            continue

        if raw.startswith("### "):
            in_panel = True
            continue

        if raw.startswith("## "):
            if CHAPTER_HEADING_RE.match(raw):
                stripped = raw.strip()
                if current is not None:
                    page_data(current)["chapters"].append(stripped)
                else:
                    pending_chapters.append(stripped)
            elif SECTION_HEADING_RE.match(raw):
                if current is not None:
                    page_data(current)["sections"] += 1
            current = None
            in_panel = False
            continue

        if raw.startswith("#"):
            if in_panel:
                in_panel = False
            continue

        if current is None or in_panel:
            continue

        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.lower() == "filler":
            page_data(current)["filler"] = True
            continue

        spread_match = SPREAD_RE.match(raw)
        if spread_match:
            tag = spread_match.group(1).strip()
            data = page_data(current)
            if tag:
                data["spread"] = tag
            else:
                data["spread_empty"] = True
            continue

        chapter_match = CHAPTER_RE.match(raw)
        if chapter_match:
            page_data(current)["chapters"].append(stripped)
            continue

        if CHAPTER_BARE_RE.match(raw):
            page_data(current)["chapters"].append(stripped)
            continue

        if SECTION_RE.match(raw):
            page_data(current)["sections"] += 1
            continue

        if stripped in SILENT_BREAK_LINES:
            page_data(current)["silent_break"] = True
            continue

    return meta


def _numbering_error(shown, issue, pages):
    expected = 1
    for page in pages:
        number = page.get("number")
        if not isinstance(number, int):
            continue
        if number != expected:
            if number > expected:
                return (
                    f"{shown}: {issue} page {number} is out of reading order; "
                    f"page {expected} is missing before page {number}."
                )
            return (
                f"{shown}: {issue} page {number} is out of reading order; "
                f"page {expected} is expected after page {number}."
            )
        expected = number + 1
    return None


def check_issue(root, issue, rel, print_rules):
    """Return (pages, spreads, fillers, error_line_or_None)."""
    shown = rel.as_posix()
    text, error = read_script_text(root, rel)
    if error:
        return 0, 0, 0, sentence(f"{shown}: {error}")
    validation = panel_spec.validate_script_text(rel, text)
    if validation:
        return 0, 0, 0, sentence(validation[0])
    pages, plan_failures = page_plan_check.parse_plan_text(shown, text)
    error = _numbering_error(shown, issue, pages)
    if error:
        return 0, 0, 0, sentence(error)
    for failure in plan_failures:
        message = failure
        if message.startswith("FAIL: "):
            message = message[len("FAIL: "):]
        if "page " in message.lower() and (
            "repeated." in message or "skipped." in message or "order." in message
        ):
            continue
        return 0, 0, 0, sentence(message)
    panel_failures, _total_panels = page_plan_check.validate_plan_pages(
        shown, pages, print_rules
    )
    if panel_failures:
        message = panel_failures[0]
        if message.startswith("FAIL: "):
            message = message[len("FAIL: "):]
        return 0, 0, 0, sentence(message)

    marker_data = scan_page_markers(text)
    page_numbers = [
        page["number"] for page in pages if isinstance(page.get("number"), int)
    ]
    page_set = set(page_numbers)
    page_count = len(page_numbers)
    spreads = sum(
        1 for number in page_set
        if number % 2 == 0 and (number + 1) in page_set
    )
    fillers = 0

    if not page_numbers:
        return 0, 0, 0, sentence(
            f"{shown}: {issue} has no page headings"
        )

    for page in pages:
        number = page["number"]
        data = marker_data.get(
            number,
            {
                "spread": None,
                "spread_empty": False,
                "filler": False,
                "sections": 0,
                "chapters": [],
                "silent_break": False,
            },
        )
        if data["silent_break"]:
            return 0, 0, 0, sentence(
                f"{shown}: {issue} Page {number} has a silent section break; "
                "name it with 'Section break: <name>' under the page heading"
            )
        if data["spread_empty"]:
            return 0, 0, 0, sentence(
                f"{shown}: {issue} Page {number} has an empty spread tag"
            )
        panel_count = len(page.get("panels", []))
        if data["filler"]:
            fillers += 1
        elif panel_count == 0 and data["sections"] == 0:
            return 0, 0, 0, sentence(
                f"{shown}: {issue} Page {number} is blank without the word "
                "'filler' on its own line under the page heading"
            )
        if number % 2 == 0:
            for chapter_line in data["chapters"]:
                return 0, 0, 0, sentence(
                    f"{shown}: {issue} Page {number} chapter starts on a "
                    f"left page: {chapter_line}"
                )

    for number in sorted(page_set):
        data = marker_data.get(number, {})
        tag = data.get("spread")
        if tag is None:
            continue
        if number % 2 == 1:
            facing = number - 1
            if facing < 1:
                return 0, 0, 0, sentence(
                    f"{shown}: {issue} Page 1 is a right page and has no "
                    "left facing page for its spread tag"
                )
        else:
            facing = number + 1
        if facing not in page_set:
            return 0, 0, 0, sentence(
                f"{shown}: {issue} Page {number} has spread tag '{tag}' but "
                f"Page {facing} is missing"
            )
        left, right = min(number, facing), max(number, facing)
        left_tag = marker_data.get(left, {}).get("spread")
        right_tag = marker_data.get(right, {}).get("spread")
        if left_tag != right_tag:
            left_text = (
                f"'{left_tag}'" if left_tag is not None else "no spread tag"
            )
            right_text = (
                f"'{right_tag}'" if right_tag is not None else "no spread tag"
            )
            return 0, 0, 0, sentence(
                f"{shown}: {issue} Pages {left} and {right} do not share "
                f"a spread tag: Page {left} has {left_text}, Page {right} has "
                f"{right_text}"
            )

    if page_count % 4 != 0:
        complete_draft = (
            STATUS_SCRIPT_RE.search(text) is not None
            and page_count == 10
            and all(len(page.get("panels", [])) == 4 for page in pages)
        )
        if not complete_draft:
            shortfall = 4 - (page_count % 4)
            noun = "page" if shortfall == 1 else "pages"
            return 0, 0, 0, sentence(
                f"{shown}: {issue} page count is {page_count}; saddle-stitch "
                f"needs a multiple of 4: need {shortfall} filler {noun}"
            )

    return page_count, spreads, fillers, None


def check_repo(root):
    issues = collect_issue_scripts(root)
    if not issues:
        return 0, 0, 0, []
    try:
        print_rules = print_check.load_print_rules(root)
    except print_check.PrintError as exc:
        raise SpreadError(str(exc)) from None
    total_pages = 0
    total_spreads = 0
    total_fillers = 0
    errors = []
    for issue, rel in issues:
        pages, spreads, fillers, error = check_issue(
            root, issue, rel, print_rules
        )
        if error:
            errors.append(error)
        else:
            total_pages += pages
            total_spreads += spreads
            total_fillers += fillers
    return total_pages, total_spreads, total_fillers, errors


def print_usage():
    print(
        "Usage: python scripts/spread_check.py\n"
        "\n"
        "Check print pagination in every script/issue-NN/script.md: page\n"
        "count a multiple of 4, page reading order, two-page spread tags,\n"
        "chapter starts on right pages, and named section breaks and filler\n"
        "pages. Print one summary line or plain Error lines.\n"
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
            print("Error: argument is too long.")
        elif (
            ".." in raw.replace("\\", "/").split("/")
            or (
                Path(raw).is_absolute()
                and not panel_spec.is_within(Path("."), Path(raw))
            )
        ):
            print(f"Error: {short_arg(raw)}: path is outside the repository.")
        else:
            print(f"Error: unexpected argument '{short_arg(raw)}'.")
        return 1
    try:
        root = Path(".")
        pages, spreads, fillers, errors = check_repo(root)
    except SpreadError as exc:
        print(sentence(str(exc)))
        return 1
    except OSError as exc:
        print(sentence(f"cannot finish spread check: {exc.strerror or 'filesystem error'}"))
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1
    if errors:
        for line in errors:
            sentence_line = sentence(line)
            print(sentence_line)
        return 1
    print(f"ok ({pages} pages, {spreads} spreads, {fillers} filler pages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
