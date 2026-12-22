#!/usr/bin/env python3
"""Print one weekly readiness table for every issue.

Usage:
  python scripts/ready_digest.py
  python scripts/ready_digest.py --write build/ready-digest.md

This tool calls scripts/issue_ready.py once per scripted issue and formats
its result as one Markdown table. It does not copy the readiness rules. The table has columns
for the issue id, ready yes/no/unknown, the page count as found/expected, the
canon state as ok or the missing baseline name, the first missing thing, and
the page image names under pages/<issue>/. A summary line gives the ready
count and names the issue closest to ready.

It makes no network calls and prints no token, secret or personal name.
It exits 0 when it prints the digest, even when an issue is not ready or when
pages/ or script/ is missing or empty. In that empty state it prints plain
lines such as 'No pages yet.' and 'No script yet.' plus the counts. It prints
one plain Error line and exits 1 for a real fault, such as an unreadable file,
a broken page plan, an unsupported file or a refused request.
"""
import contextlib
import importlib.util
import io
import itertools
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import traceback
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from panel_spec import (  # noqa: E402
    has_symlink_component,
    is_unreadable_dir,
    is_within,
)
from page_plan_check import PlanError, load_issue_plans  # noqa: E402
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402

MAX_ARG_CHARS = 4096
ISSUE_TIMEOUT = 900.0
ISSUE_TIMEOUT_ENV = "READY_DIGEST_TIMEOUT"
PAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}
ITEMS = (
    "script",
    "panel spec",
    "dialogue budget",
    "page images",
    "pages",
    "print rules",
    "lettering",
    "canon references",
    "canon",
    "backup",
)
ITEM_RANK = {name: index for index, name in enumerate(ITEMS)}
READY_RANK = len(ITEMS)
TABLE_HEADER = (
    "| Issue | Ready | Pages | Canon | First missing | Page images |",
    "| --- | --- | --- | --- | --- | --- |",
)
LINE_RE = re.compile(
    r"^(?P<id>\S[^:]*): (?P<state>ready|not ready|unknown)"
    r"(?:: (?P<rest>.*))?$"
)
PAGE_IMAGE_RE = re.compile(
    r"^page-0*([0-9]+)\.(?:png|jpe?g)$", re.IGNORECASE
)


class DigestError(Exception):
    """One plain refusal line, with no partial table."""


class _DigestTimeout(BaseException):
    """Raised by the alarm when the readiness helper runs too long."""


_INPROCESS_RUNS = itertools.count()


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


def short_arg(raw):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > 80:
        text = text[:80] + "..."
    return text


def argument_problem(raw):
    if len(raw) > MAX_ARG_CHARS:
        return "argument is too long"
    if any(0xD800 <= ord(char) <= 0xDFFF for char in raw):
        return "argument contains invalid UTF-8"
    if any(
        ord(char) < 32 or ord(char) == 127 or 0x80 <= ord(char) <= 0x9F
        for char in raw
    ):
        return "argument contains control characters"
    return None


def cell_text(value):
    text = plain_text(value)
    if not text:
        return "none"
    return text.replace("\\", "\\\\").replace("|", "\\|")


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True}
    write = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        problem = argument_problem(arg)
        if problem:
            raise DigestError(problem)
        if arg == "--write":
            if index + 1 >= len(argv):
                raise DigestError("--write needs a path")
            index += 1
            write = argv[index]
            problem = argument_problem(write)
            if problem:
                raise DigestError(problem)
        elif arg.startswith("--write="):
            write = arg.split("=", 1)[1]
            problem = argument_problem(write)
            if problem:
                raise DigestError(problem)
        elif arg.startswith("-"):
            raise DigestError(f"unknown option '{short_arg(arg)}'")
        else:
            raise DigestError(f"unexpected argument '{short_arg(arg)}'")
        index += 1
    if write is not None and not write.strip():
        raise DigestError("--write needs a path")
    return {"write": write}


def print_usage():
    print(
        "Usage: python scripts/ready_digest.py [--write <path>]\n"
        "\n"
        "Print one Markdown table for every issue with these columns:\n"
        "issue id, ready yes/no/unknown, page count as found/expected, canon\n"
        "as ok or the missing baseline name, first missing thing and page\n"
        "image names under pages/<issue>/. A summary line gives the ready\n"
        "count and names the issue closest to ready.\n"
        "  --write <path>  also write the digest to a file inside the repo\n"
        "\n"
        "The tool calls scripts/issue_ready.py once per scripted issue and\n"
        "makes no network calls. Exit 0 when the digest prints, including when pages/ or\n"
        "script/ is missing or empty; exit 1 on a refusal.\n"
    )


def check_pages(root):
    rel = Path("pages")
    if has_symlink_component(root, rel):
        raise DigestError(
            "pages/: path is a symlink; refusing to read outside the repo"
        )
    if not is_within(root, root / rel):
        raise DigestError("pages/: path is outside the repository")
    path = root / rel
    if not path.exists():
        return False
    if not path.is_dir():
        raise DigestError("pages/: not a folder")
    if is_unreadable_dir(path):
        raise DigestError("pages/: cannot read folder: permission denied")
    return True


def scan_script_state(root):
    """Return the issue folders and which ones hold a script.md file."""
    rel = Path("script")
    if has_symlink_component(root, rel):
        raise DigestError(
            "script/: path is a symlink; refusing to read outside the repo"
        )
    if not is_within(root, root / rel):
        raise DigestError("script/: path is outside the repository")
    path = root / rel
    if not path.exists():
        return {
            "missing": True,
            "issue_folders": [],
            "scripted": [],
            "missing_scripts": [],
        }
    if not path.is_dir():
        raise DigestError("script/: not a folder")
    if is_unreadable_dir(path):
        raise DigestError("script/: cannot read folder: permission denied")
    try:
        entries = sorted(path.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise DigestError(
            f"script/: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    issue_folders = []
    scripted = []
    missing_scripts = []
    for entry in entries:
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        issue_folders.append(entry.name)
        script_path = path / entry.name / "script.md"
        if script_path.is_file():
            scripted.append(entry.name)
        else:
            missing_scripts.append(entry.name)
    return {
        "missing": False,
        "issue_folders": issue_folders,
        "scripted": scripted,
        "missing_scripts": missing_scripts,
    }


def count_page_images(root, pages_present):
    if not pages_present:
        return 0
    pages = root / "pages"
    total = 0
    try:
        for entry in sorted(pages.iterdir(), key=lambda item: item.name):
            if entry.name == ".gitkeep" or not entry.is_dir():
                continue
            for child in sorted(entry.iterdir(), key=lambda item: item.name):
                if child.name == ".gitkeep":
                    continue
                if (
                    child.is_file()
                    and child.suffix.lower() in PAGE_EXTENSIONS
                ):
                    total += 1
    except OSError as exc:
        raise DigestError(
            f"pages/: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    return total


def issue_ready_script(root):
    rel = Path("scripts") / "issue_ready.py"
    if has_symlink_component(root, rel):
        raise DigestError(
            "scripts/issue_ready.py: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not is_within(root, root / rel):
        raise DigestError("scripts/issue_ready.py: path is outside the repo")
    path = root / rel
    if not path.exists():
        raise DigestError("scripts/issue_ready.py is missing")
    if not path.is_file():
        raise DigestError("scripts/issue_ready.py is not a regular file")
    return path


def decode_output(data, label):
    try:
        return (data or b"").decode("utf-8")
    except UnicodeDecodeError:
        raise DigestError(f"scripts/issue_ready.py printed invalid UTF-8") from None


def parse_missing(rest, prefix):
    value = rest
    item = None
    if rest.startswith(prefix):
        value = rest[len(prefix):].strip()
    if ": " in value:
        head, tail = value.split(": ", 1)
        if head in ITEM_RANK:
            item = head
            value = f"{head}: {tail}"
    return item, value


def configured_issue_timeout(env=None):
    source = os.environ if env is None else env
    raw = source.get(ISSUE_TIMEOUT_ENV, "").strip()
    if not raw:
        return float(ISSUE_TIMEOUT)
    try:
        value = float(raw)
    except ValueError:
        raise DigestError(
            f"{ISSUE_TIMEOUT_ENV}: must be a positive number of seconds"
        ) from None
    if not (0 < value <= 3600):
        raise DigestError(
            f"{ISSUE_TIMEOUT_ENV}: must be a positive number of seconds"
        )
    return value


def run_issue_ready_lines(root, args, timeout=None):
    script = issue_ready_script(root)
    script_dir = (root / "scripts").resolve()
    names = {path.stem for path in script_dir.glob("*.py")}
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
        if parent != script_dir:
            del sys.modules[cached_name]
    module_key = f"_ready_digest_issue_ready_{next(_INPROCESS_RUNS)}"
    out = io.StringIO()
    err = io.StringIO()
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_dont_write = sys.dont_write_bytecode
    if timeout is None:
        timeout = configured_issue_timeout()
    message = f"scripts/issue_ready.py timed out after {timeout:g} seconds"
    limit = None
    unavailable = None
    code = 0
    try:
        os.chdir(str(root))
        sys.argv = [str(script), *args]
        if str(script_dir) not in sys.path:
            sys.path.insert(0, str(script_dir))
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
        raise DigestError(
            "scripts/issue_ready.py could not run: "
            f"{exc.strerror or 'cannot run'}"
        ) from None
    finally:
        sys.argv = old_argv
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_dont_write
        try:
            os.chdir(old_cwd)
        except OSError:
            pass
    if unavailable is not None:
        raise DigestError(
            "scripts/issue_ready.py could not enforce time limit: "
            f"{unavailable}"
        )
    if limit is not None and limit.expired:
        raise DigestError(message)
    stdout = out.getvalue()
    stderr = err.getvalue()
    combined = stdout + "\n" + stderr
    if "Traceback (most recent call last)" in combined:
        raise DigestError("scripts/issue_ready.py crashed")
    if code not in (0, 1):
        raise DigestError(f"scripts/issue_ready.py exited {code}")
    lines = [plain_text(line) for line in stdout.splitlines() if line.strip()]
    errors = [line for line in lines if line.startswith("Error: ")]
    if not errors:
        errors = [
            plain_text(line)
            for line in stderr.splitlines()
            if line.strip().startswith("Error: ")
        ]
    if errors:
        raise DigestError(errors[0][len("Error: "):])
    return lines


def read_issue_rows(root):
    lines = run_issue_ready_lines(root, ["--all"])
    if lines == ["No issues found."] or not lines:
        raise DigestError("issue list is empty: no issue folders under script/")
    rows = []
    for line in lines:
        match = LINE_RE.fullmatch(line)
        if match is None:
            raise DigestError(
                "cannot read scripts/issue_ready.py --all output"
            )
        issue_id = match.group("id").strip()
        state = match.group("state")
        rest = (match.group("rest") or "").strip()
        if state == "ready":
            item = None
            first = "none"
            status = "yes"
        elif state == "not ready":
            item, first = parse_missing(rest, "first missing is ")
            status = "no"
        else:
            item, first = parse_missing(rest, "first unknown is ")
            status = "unknown"
        if not first:
            first = "none"
        rows.append(
            {
                "id": issue_id,
                "status": status,
                "state": state,
                "item": item,
                "first": first,
            }
        )
    if not rows:
        raise DigestError("issue list is empty: no issue folders under script/")
    return rows


def parse_issue_details(lines):
    pages = "unknown"
    canon = "unknown"
    saw_pages = False
    saw_canon = False
    for line in lines:
        pages_match = re.fullmatch(
            r"pages: (ready|not ready|unknown): (.*)", line
        )
        if pages_match:
            saw_pages = True
            state, reason = pages_match.groups()
            if state == "unknown":
                pages = "unknown"
            else:
                count_match = re.match(r"([0-9]+/[0-9]+)\b", reason)
                pages = count_match.group(1) if count_match else "unknown"
            continue
        canon_match = re.fullmatch(
            r"canon: (ready|not ready|unknown): (.*)", line
        )
        if canon_match:
            saw_canon = True
            state, reason = canon_match.groups()
            if state == "ready":
                canon = "ok"
            elif state == "not ready":
                missing_match = re.search(
                    r"canon name '([^']+)' is missing", reason
                )
                canon = missing_match.group(1) if missing_match else reason
            else:
                canon = "unknown"
    if not saw_pages or not saw_canon:
        raise DigestError(
            "cannot read scripts/issue_ready.py --issue output"
        )
    return {"pages": pages, "canon": canon}


def read_issue_details(root, issue_id):
    lines = run_issue_ready_lines(root, ["--issue", issue_id])
    return parse_issue_details(lines)


def read_issue_report(root, issue_id):
    lines = run_issue_ready_lines(root, ["--issue", issue_id])
    details = parse_issue_details(lines)
    result_line = next(
        (line for line in lines if line.startswith("Result: ")), None
    )
    if result_line is None:
        raise DigestError(
            "cannot read scripts/issue_ready.py --issue output"
        )
    rest = result_line[len("Result: "):]
    if rest == "ready":
        state = "ready"
        status = "yes"
        item = None
        first = "none"
    elif rest == "not ready" or rest.startswith("not ready: "):
        payload = rest[len("not ready"):].lstrip(":").strip()
        item, first = parse_missing(payload, "first missing is ")
        state = "not ready"
        status = "no"
    elif rest == "unknown" or rest.startswith("unknown: "):
        payload = rest[len("unknown"):].lstrip(":").strip()
        item, first = parse_missing(payload, "first unknown is ")
        state = "unknown"
        status = "unknown"
    else:
        raise DigestError(
            "cannot read scripts/issue_ready.py --issue output"
        )
    if not first:
        first = "none"
    return {
        "id": issue_id,
        "status": status,
        "state": state,
        "item": item,
        "first": first,
        "pages": details["pages"],
        "canon": details["canon"],
    }


def check_issue_folders(root, pages_present=True):
    script_dir = root / "script"
    if (
        script_dir.exists()
        and not script_dir.is_symlink()
        and script_dir.is_dir()
        and not is_unreadable_dir(script_dir)
    ):
        try:
            script_entries = sorted(
                script_dir.iterdir(), key=lambda path: path.name
            )
        except OSError as exc:
            raise DigestError(
                "script/: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for entry in script_entries:
            if entry.name.startswith(".") or not entry.is_dir():
                continue
            if entry.is_symlink() or is_unreadable_dir(entry):
                continue
            rel_dir = Path("script") / entry.name
            try:
                children = sorted(
                    entry.iterdir(), key=lambda path: path.name
                )
            except OSError as exc:
                raise DigestError(
                    f"{rel_dir.as_posix()}: cannot read folder: "
                    f"{exc.strerror or 'cannot read'}"
                ) from None
            for child in children:
                if child.name == ".gitkeep":
                    continue
                if (
                    child.name == "script.md"
                    and child.is_file()
                    and not child.is_symlink()
                ):
                    continue
                rel = rel_dir / child.name
                if child.is_symlink():
                    raise DigestError(
                        f"{rel.as_posix()}: path is a symlink; "
                        "refusing to read outside the repo"
                    )
                raise DigestError(
                    f"{rel.as_posix()}: unsupported file in issue folder"
                )
    if not pages_present:
        return
    pages = root / "pages"
    try:
        page_entries = sorted(pages.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        raise DigestError(
            "pages/: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    for entry in page_entries:
        if entry.name == ".gitkeep":
            continue
        rel = Path("pages") / entry.name
        if entry.is_symlink():
            raise DigestError(
                f"{rel.as_posix()}: path is a symlink; "
                "refusing to read outside the repo"
            )
        if not entry.is_dir():
            raise DigestError(
                f"{rel.as_posix()}: unsupported file in issue folder"
            )
        try:
            children = sorted(
                entry.iterdir(), key=lambda path: path.name
            )
        except OSError as exc:
            raise DigestError(
                f"{rel.as_posix()}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for child in children:
            if child.name == ".gitkeep":
                continue
            child_rel = rel / child.name
            if child.is_symlink():
                raise DigestError(
                    f"{child_rel.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo"
                )
            if (
                not child.is_file()
                or child.suffix.lower() not in PAGE_EXTENSIONS
            ):
                raise DigestError(
                    f"{child_rel.as_posix()}: unsupported file in issue "
                    "folder"
                )


def page_image_names(root, issue_id):
    rel = Path("pages") / issue_id
    if has_symlink_component(root, rel):
        raise DigestError(
            f"{rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    path = root / rel
    if not path.exists():
        return []
    if not path.is_dir():
        raise DigestError(f"{rel.as_posix()}: not a folder")
    if is_unreadable_dir(path):
        raise DigestError(
            f"{rel.as_posix()}: cannot read folder: permission denied"
        )
    try:
        entries = sorted(path.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise DigestError(
            f"{rel.as_posix()}: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    names = []
    for entry in entries:
        if entry.name == ".gitkeep":
            continue
        child_rel = rel / entry.name
        if entry.is_symlink():
            raise DigestError(
                f"{child_rel.as_posix()}: path is a symlink; "
                "refusing to read outside the repo"
            )
        if (
            not entry.is_file()
            or entry.suffix.lower() not in PAGE_EXTENSIONS
        ):
            raise DigestError(
                f"{child_rel.as_posix()}: unsupported file in issue folder"
            )
        names.append(entry.name)
    return names


def closest_row(rows):
    best = None
    best_key = None
    for index, row in enumerate(rows):
        if row["status"] == "yes":
            rank = READY_RANK
        else:
            rank = ITEM_RANK.get(row["item"], -1)
        key = (rank, -index)
        if best_key is None or key > best_key:
            best = row
            best_key = key
    return best


def build_digest(root):
    pages_present = check_pages(root)
    script_state = scan_script_state(root)
    check_issue_folders(root, pages_present)
    plans = []
    if not script_state["missing"]:
        try:
            plans = load_issue_plans(root)
        except PlanError as exc:
            raise DigestError(str(exc)) from None
        for plan in plans:
            for failure in plan.get("failures", []):
                message = failure
                if message.startswith("FAIL: "):
                    message = message[len("FAIL: "):]
                if message.endswith("has a panel with no script id."):
                    continue
                raise DigestError(message)
    plans_by_issue = {plan["issue"]: plan for plan in plans}
    if script_state["scripted"] and not script_state["missing_scripts"]:
        def folder_key(name):
            match = re.fullmatch(r"(?:issue-)?([0-9]+)", name)
            if match:
                return (0, int(match.group(1)), name)
            return (1, 0, name)

        rows = [
            read_issue_report(root, folder)
            for folder in sorted(script_state["scripted"], key=folder_key)
        ]
    else:
        rows = read_issue_rows(root) if script_state["scripted"] else []
    state_lines = []
    if count_page_images(root, pages_present) == 0:
        state_lines.append("No pages yet.")
    if not script_state["scripted"]:
        state_lines.append("No script yet.")
    else:
        for folder in script_state["missing_scripts"]:
            state_lines.append(f"No script yet for {folder}.")
    pages_with_art = 0
    pages_without_art = 0
    panels_without_id = 0
    for row in rows:
        if "pages" in row:
            row["page_count"] = row["pages"]
        else:
            details = read_issue_details(root, row["id"])
            row["page_count"] = details["pages"]
            row["canon"] = details["canon"]
        names = page_image_names(root, row["id"])
        row["pages"] = "none" if not names else ", ".join(names)
        image_numbers = set()
        for name in names:
            match = PAGE_IMAGE_RE.match(name)
            if match:
                image_numbers.add(int(match.group(1)))
        plan = plans_by_issue.get(row["id"], {"pages": []})
        seen_pages = set()
        for page in plan["pages"]:
            number = page.get("number")
            if isinstance(number, int) and number not in seen_pages:
                seen_pages.add(number)
                if number in image_numbers:
                    pages_with_art += 1
                else:
                    pages_without_art += 1
            for panel in page.get("panels", []):
                if not panel.get("script_id"):
                    panels_without_id += 1
    lines = list(state_lines)
    if rows:
        lines.extend(TABLE_HEADER)
        for row in rows:
            lines.append(
                f"| {cell_text(row['id'])} | {row['status']} | "
                f"{cell_text(row['page_count'])} | {cell_text(row['canon'])} | "
                f"{cell_text(row['first'])} | {cell_text(row['pages'])} |"
            )
    if rows or state_lines:
        lines.append("")
    lines.append(f"Pages with art: {pages_with_art}")
    lines.append(f"Pages without art: {pages_without_art}")
    lines.append(f"Panels without a script id: {panels_without_id}")
    if rows:
        ready_count = sum(1 for row in rows if row["status"] == "yes")
        closest = closest_row(rows)
        if closest["status"] == "yes":
            detail = f"{closest['id']} (ready)"
        elif closest["status"] == "unknown":
            detail = (
                f"{closest['id']} (first unknown is "
                f"{cell_text(closest['first'])})"
            )
        else:
            detail = (
                f"{closest['id']} (first missing is "
                f"{cell_text(closest['first'])})"
            )
        summary = (
            f"Summary: {ready_count} of {len(rows)} issues ready; "
            f"closest to ready: {detail}"
        )
        lines.append("")
        lines.append(summary)
    return "\n".join(lines) + "\n"


def validate_write_path(root, raw):
    raw = str(raw)
    if not raw.strip():
        raise DigestError("--write needs a path")
    rel = Path(raw)
    if rel.is_absolute():
        try:
            rel = Path(os.path.abspath(raw)).relative_to(root)
        except ValueError:
            raise DigestError(
                f"{short_arg(raw)}: path is outside the repository"
            ) from None
    else:
        rel = Path(os.path.normpath(raw))
    if not rel.parts or rel == Path("."):
        raise DigestError("--write needs a path")
    if has_symlink_component(root, rel):
        raise DigestError(
            f"{rel.as_posix()}: path is a symlink; refusing to write outside "
            "the repo"
        )
    if not is_within(root, root / rel):
        raise DigestError(f"{short_arg(raw)}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_file():
            raise DigestError(
                f"cannot write {rel.as_posix()}: path is not a regular file"
            )
        try:
            info = path.stat()
        except OSError as exc:
            raise DigestError(
                f"cannot write {rel.as_posix()}: "
                f"{exc.strerror or 'cannot write'}"
            ) from None
        if (info.st_mode & 0o222) == 0:
            raise DigestError(
                f"cannot write {rel.as_posix()}: permission denied"
            )
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            raise DigestError(
                f"cannot write {rel.as_posix()}: parent path is not a folder"
            )
        if (parent.stat().st_mode & 0o222) == 0:
            raise DigestError(
                f"cannot write {rel.as_posix()}: folder is read-only"
            )
    return rel


def write_digest(root, rel, text):
    path = root / rel
    parent = path.parent
    temp_name = None
    try:
        if not parent.exists():
            parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(parent)
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o644)
        os.replace(temp_name, path)
        temp_name = None
    except OSError as exc:
        raise DigestError(
            f"cannot write {rel.as_posix()}: {exc.strerror or 'cannot write'}"
        ) from None
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args.get("help"):
            print_usage()
            return 0
        configured_issue_timeout()
        root = Path.cwd()
        write_rel = None
        if args.get("write") is not None:
            write_rel = validate_write_path(root, args["write"])
        text = build_digest(root)
        if write_rel is not None:
            write_digest(root, write_rel, text)
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except OSError as exc:
            reason = getattr(exc, "strerror", None) or str(exc) or "cannot write"
            print(f"Error: cannot write digest: {plain_text(reason)}")
            return 1
        return 0
    except DigestError as exc:
        print(f"Error: {plain_text(str(exc))}")
        return 1
    except OSError as exc:
        print(
            "Error: cannot finish digest: "
            f"{plain_text(exc.strerror or 'filesystem error')}"
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
