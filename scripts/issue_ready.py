#!/usr/bin/env python3
"""Tell whether one issue is ready to send to the printer.

Usage:
  python scripts/issue_ready.py --issue issue-01
  python scripts/issue_ready.py --issue issue-01 --report build/issue-01-ready.txt
  python scripts/issue_ready.py --all
  python scripts/issue_ready.py --all --report build/issues-ready.txt

This tool reads only what is in the repository. It calls the existing checkers
instead of copying their rules: issue_script_check.py, panel_spec.py --sheet,
print_check.py, lettering_check.py, canon_ref_check.py and
backup_roundtrip_check.py. Assembled page images for an issue are read from
pages/<issue>/. The pages line counts those page images against the layout
sheet page count. The canon line checks script canon names against
 docs/CANON-BASELINE.json without network access or updates.

Exit 0 when every item is ready; exit 1 when any item is not ready or unknown,
or when the request is refused. Refusals print one plain Error line and no
partial report.
"""
import contextlib
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import signal
import stat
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

import canon_ref_check  # noqa: E402
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402

MAX_ARG_CHARS = 4096
TOOL_TIMEOUT = 300.0
TOOL_TIMEOUT_ENV = "ISSUE_READY_TOOL_TIMEOUT"
BASELINE_REL = Path("docs") / "CANON-BASELINE.json"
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
ISSUE_RE = re.compile(r"^(?:issue-)?([0-9]+)$")


class Refusal(Exception):
    """One plain refusal line, with no partial report."""


class _ToolTimeout(BaseException):
    """Raised by the alarm when an in-process checker runs too long."""


_INPROCESS_RUNS = itertools.count()


class ToolResult:
    """The plain result of one existing checker run."""

    def __init__(self, status, lines=None, reason=""):
        self.status = status
        self.lines = lines or []
        self.reason = reason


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


def is_within(root, path):
    try:
        root_res = Path(root).resolve(strict=False)
        path_res = Path(path).resolve(strict=False)
    except (OSError, RuntimeError):
        return False
    return path_res == root_res or root_res in path_res.parents


def has_symlink_component(root, path):
    path = Path(path)
    if path.is_absolute():
        current = Path(path.anchor)
        for part in path.parts[1:]:
            current = current / part
            try:
                if current.is_symlink():
                    return True
            except OSError:
                return True
        return False
    current = Path(root)
    for part in path.parts:
        if part in ("", "."):
            continue
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
    return False


def is_unreadable_dir(path):
    try:
        info = Path(path).stat()
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and (
        (info.st_mode & 0o444) == 0 or (info.st_mode & 0o111) == 0
    )


def issue_folder_sort_key(name):
    match = re.fullmatch(r"(?:issue-)?([0-9]+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def parse_args(argv):
    if not argv:
        raise Refusal("--issue or --all is required")
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            raise Refusal(problem)
    if argv in (["-h"], ["--help"]):
        return {"help": True}
    issue = None
    all_mode = False
    report = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--all":
            all_mode = True
        elif arg == "--issue":
            if index + 1 >= len(argv):
                raise Refusal("--issue needs an issue name")
            index += 1
            issue = argv[index]
        elif arg.startswith("--issue="):
            issue = arg.split("=", 1)[1]
        elif arg == "--report":
            if index + 1 >= len(argv):
                raise Refusal("--report needs a path")
            index += 1
            report = argv[index]
        elif arg.startswith("--report="):
            report = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            raise Refusal(f"unknown option '{short_arg(arg)}'")
        else:
            raise Refusal(f"unexpected argument '{short_arg(arg)}'")
        index += 1
    if issue is not None and all_mode:
        raise Refusal("--issue and --all cannot be used together")
    if issue is None and not all_mode:
        raise Refusal("--issue or --all is required")
    if issue is not None and not issue.strip():
        raise Refusal("--issue needs an issue name")
    if report is not None and not report.strip():
        raise Refusal("--report needs a path")
    return {"issue": issue, "all": all_mode, "report": report}


def print_usage():
    print(
        "Usage: python scripts/issue_ready.py --issue <name> [--report <path>]\n"
        "       python scripts/issue_ready.py --all [--report <path>]\n"
        "\n"
        "Print one line for each print-readiness item: script, panel spec,\n"
        "dialogue budget, page images, pages, print rules, lettering, canon\n"
        "references, canon and backup. Each line says ready, not ready or\n"
        "unknown with the reason.\n"
        "Page images are read from pages/<issue>/.\n"
        "  --issue <name>   check one issue folder under script/\n"
        "  --all            print one summary line for every issue folder\n"
        "  --report <path>  also write the report to a file inside the repository\n"
        "\n"
        "Exit 0 when every item is ready; exit 1 when any item is not ready or\n"
        "unknown, or when the request is refused.\n"
    )


def check_script_dir(root):
    script_dir = Path("script")
    if has_symlink_component(root, script_dir):
        raise Refusal(
            "script: path is a symlink; refusing to read outside the repo"
        )
    path = root / script_dir
    if not path.exists():
        raise Refusal("script/: folder is missing")
    if not path.is_dir():
        raise Refusal("script/: not a folder")
    if is_unreadable_dir(path):
        raise Refusal("script/: cannot read folder: permission denied")


def resolve_issue(root, raw):
    raw = str(raw).strip()
    if (
        not raw
        or raw in (".", "..")
        or raw.startswith("-")
        or "/" in raw
        or "\\" in raw
        or Path(raw).is_absolute()
        or ".." in Path(raw).parts
    ):
        if not raw:
            raise Refusal("--issue needs an issue name")
        raise Refusal(f"{short_arg(raw)}: path is outside the repository")
    check_script_dir(root)
    match = ISSUE_RE.fullmatch(raw)
    if match:
        number = int(match.group(1))
        if number < 1:
            raise Refusal(f"issue number '{short_arg(raw)}' must be 1 or more")
        folder = f"issue-{number:02d}"
    else:
        folder = raw
    folder_rel = Path("script") / folder
    if has_symlink_component(root, folder_rel):
        raise Refusal(
            f"{folder_rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not is_within(root, root / folder_rel):
        raise Refusal(
            f"{folder_rel.as_posix()}: path is outside the repository"
        )
    folder_path = root / folder_rel
    if not folder_path.exists():
        raise Refusal(
            f"unknown issue '{short_arg(raw)}': "
            f"{folder_rel.as_posix()} is not found"
        )
    if not folder_path.is_dir():
        raise Refusal(f"{folder_rel.as_posix()} is not a folder")
    if is_unreadable_dir(folder_path):
        raise Refusal(
            f"{folder_rel.as_posix()}: cannot read folder: permission denied"
        )
    script_rel = folder_rel / "script.md"
    if has_symlink_component(root, script_rel):
        raise Refusal(
            f"{script_rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not is_within(root, root / script_rel):
        raise Refusal(f"{script_rel.as_posix()}: path is outside the repository")
    script_path = root / script_rel
    if not script_path.exists():
        raise Refusal(f"{script_rel.as_posix()} is not found")
    if not script_path.is_file():
        raise Refusal(f"{script_rel.as_posix()} is not a regular file")
    return folder, script_rel


def prepare_issue_paths(root, folder):
    """Refuse issue-related paths that are symlinks or outside the repo."""
    lettering_rel = Path("lettering") / f"{folder}.md"
    if has_symlink_component(root, lettering_rel):
        raise Refusal(
            f"{lettering_rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not is_within(root, root / lettering_rel):
        raise Refusal(
            f"{lettering_rel.as_posix()}: path is outside the repository"
        )
    pages_rel = Path("pages") / folder
    if has_symlink_component(root, pages_rel):
        raise Refusal(
            f"{pages_rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not is_within(root, root / pages_rel):
        raise Refusal(
            f"{pages_rel.as_posix()}: path is outside the repository"
        )


def list_issue_folders(root):
    check_script_dir(root)
    script_dir = root / "script"
    try:
        entries = sorted(script_dir.iterdir(), key=lambda p: p.name)
    except OSError as exc:
        raise Refusal(
            f"script/: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    folders = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            if entry.name.startswith("issue-") or ISSUE_RE.fullmatch(entry.name):
                folders.append(entry.name)
            continue
        if entry.is_dir():
            folders.append(entry.name)
    return sorted(folders, key=issue_folder_sort_key)


def issue_folder_script_state(root, folder):
    folder_rel = Path("script") / folder
    if has_symlink_component(root, folder_rel):
        return None, (
            f"{folder_rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    folder_path = root / folder_rel
    if not folder_path.is_dir():
        return None, f"{folder_rel.as_posix()} is not a folder"
    script_rel = folder_rel / "script.md"
    if has_symlink_component(root, script_rel):
        return None, (
            f"{script_rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    script_path = root / script_rel
    if not script_path.exists():
        return None, f"{script_rel.as_posix()} is missing"
    if not script_path.is_file():
        return None, f"{script_rel.as_posix()} is not a regular file"
    return script_rel, None


def validate_report_path(root, raw):
    raw = str(raw)
    if not raw.strip():
        raise Refusal("--report needs a path")
    rel = Path(raw)
    if rel.is_absolute():
        try:
            rel = Path(os.path.abspath(raw)).relative_to(root)
        except ValueError:
            raise Refusal(
                f"{short_arg(raw)}: path is outside the repository"
            ) from None
    else:
        rel = Path(os.path.normpath(raw))
    if has_symlink_component(root, rel):
        raise Refusal(
            f"{rel.as_posix()}: path is a symlink; refusing to write outside "
            "the repo"
        )
    if not is_within(root, root / rel):
        raise Refusal(f"{short_arg(raw)}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_file():
            raise Refusal(
                f"cannot write report {rel.as_posix()}: "
                "path is not a regular file"
            )
        try:
            info = path.stat()
        except OSError as exc:
            raise Refusal(
                f"cannot write report {rel.as_posix()}: "
                f"{exc.strerror or 'cannot write'}"
            ) from None
        if (info.st_mode & 0o222) == 0:
            raise Refusal(
                f"cannot write report {rel.as_posix()}: permission denied"
            )
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            raise Refusal(
                f"cannot write report {rel.as_posix()}: "
                "parent path is not a folder"
            )
        if (parent.stat().st_mode & 0o222) == 0:
            raise Refusal(
                f"cannot write report {rel.as_posix()}: folder is read-only"
            )
    return rel


def write_report(root, rel, text):
    path = root / rel
    parent = path.parent
    temp_name = None
    try:
        if path.exists():
            if not path.is_file():
                raise OSError("path is not a regular file")
            info = path.stat()
            if (info.st_mode & 0o222) == 0:
                raise PermissionError("permission denied")
            mode = stat.S_IMODE(info.st_mode)
        else:
            mode = 0o644
        if parent.exists():
            if not parent.is_dir():
                raise OSError("parent path is not a folder")
            if (parent.stat().st_mode & 0o222) == 0:
                raise PermissionError("permission denied")
        else:
            parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(parent)
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fdatasync(handle.fileno())
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
        temp_name = None
    except OSError as exc:
        reason = exc.strerror or str(exc) or "cannot write"
        raise Refusal(
            f"cannot write report {rel.as_posix()}: {plain_text(reason)}"
        ) from None
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def first_finding(lines):
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if re.fullmatch(r"\d+ problem\(s\):", line, re.I):
            continue
        if line.startswith(" - "):
            line = line[3:].strip()
        elif line.startswith("- "):
            line = line[2:].strip()
        if line.startswith("Error: "):
            line = line[7:].strip()
        elif line.startswith("Error:"):
            line = line[6:].strip()
        elif line.startswith("FAIL: "):
            line = line[6:].strip()
        if line:
            return line
    return ""


def configured_tool_timeout(env=None):
    source = os.environ if env is None else env
    raw = source.get(TOOL_TIMEOUT_ENV, "").strip()
    if not raw:
        return float(TOOL_TIMEOUT)
    try:
        value = float(raw)
    except ValueError:
        raise Refusal(
            f"{TOOL_TIMEOUT_ENV}: must be a positive number of seconds"
        ) from None
    if not (0 < value <= 3600):
        raise Refusal(
            f"{TOOL_TIMEOUT_ENV}: must be a positive number of seconds"
        )
    return value


def run_tool(root, name, args=(), cwd=None, timeout=None):
    rel = Path("scripts") / name
    if has_symlink_component(root, rel):
        return ToolResult(
            "unknown",
            reason=(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            ),
        )
    script = root / rel
    if not script.exists():
        return ToolResult("unknown", reason=f"{rel.as_posix()} is missing")
    if not script.is_file():
        return ToolResult(
            "unknown", reason=f"{rel.as_posix()} is not a regular file"
        )
    try:
        info = script.stat()
    except OSError as exc:
        return ToolResult(
            "unknown",
            reason=(
                f"{rel.as_posix()}: cannot read: "
                f"{exc.strerror or 'cannot read'}"
            ),
        )
    if info.st_size == 0:
        return ToolResult("unknown", reason=f"{rel.as_posix()} is empty")
    if info.st_size > 16 * 1024 * 1024:
        return ToolResult(
            "unknown", reason=f"{rel.as_posix()} is too large to run"
        )
    if (info.st_mode & 0o444) == 0:
        return ToolResult(
            "unknown",
            reason=f"{rel.as_posix()}: cannot read: permission denied",
        )
    try:
        text = script.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        reason = exc.strerror or "cannot read"
        return ToolResult(
            "unknown", reason=f"{rel.as_posix()}: cannot read: {reason}"
        )
    try:
        compile(text, rel.as_posix(), "exec")
    except SyntaxError as exc:
        message = (exc.msg or "invalid syntax").splitlines()[0]
        return ToolResult(
            "unknown",
            reason=(
                f"{rel.as_posix()} has invalid syntax: {message} "
                f"(line {exc.lineno})"
            ),
        )
    run_cwd = Path(cwd) if cwd is not None else root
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
    module_key = (
        f"_issue_ready_{Path(name).stem}_{next(_INPROCESS_RUNS)}"
    )
    out = io.StringIO()
    err = io.StringIO()
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_dont_write = sys.dont_write_bytecode
    if timeout is None:
        timeout = configured_tool_timeout()
    message = f"{rel.as_posix()} timed out after {timeout:g} seconds"
    limit = None
    unavailable = None
    code = 0
    try:
        os.chdir(str(run_cwd))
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
        return ToolResult(
            "unknown",
            reason=(
                f"{rel.as_posix()} could not run: "
                f"{exc.strerror or 'cannot run'}"
            ),
        )
    finally:
        sys.argv = old_argv
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_dont_write
        try:
            os.chdir(old_cwd)
        except OSError:
            pass
    if unavailable is not None:
        return ToolResult(
            "unknown",
            reason=(
                f"{rel.as_posix()} could not enforce time limit: {unavailable}"
            ),
        )
    if limit is not None and limit.expired:
        return ToolResult("unknown", reason=message)
    result = subprocess.CompletedProcess(
        [str(script), *args],
        code,
        out.getvalue().encode("utf-8", errors="replace"),
        err.getvalue().encode("utf-8", errors="replace"),
    )
    raw = result.stdout or b""
    if result.stderr:
        if raw:
            raw += b"\n"
        raw += result.stderr
    if len(raw) > 2_000_000:
        return ToolResult(
            "unknown", reason=f"{rel.as_posix()} printed too much output"
        )
    try:
        combined = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ToolResult(
            "unknown",
            reason=f"{rel.as_posix()} printed output that is not valid UTF-8",
        )
    if "Traceback (most recent call last)" in combined:
        bare = []
        for raw_line in combined.splitlines():
            line = plain_text(raw_line)
            if line:
                bare.append(line)
        crash = ""
        for line in reversed(bare):
            if line.startswith(
                ("Traceback ", "File ", "^", "During handling", "The above")
            ):
                continue
            crash = line[:240]
            break
        reason = f"{rel.as_posix()} crashed"
        if crash:
            reason += f": {crash}"
        return ToolResult("unknown", reason=reason)
    hide = []
    for path in (str(run_cwd), str(root)):
        if path and path not in hide:
            hide.append(path)
    lines = []
    for raw_line in combined.splitlines():
        line = plain_text(raw_line)
        if not line:
            continue
        for path in sorted(hide, key=len, reverse=True):
            if path and path != "/":
                line = line.replace(path, ".")
        line = plain_text(line)
        if line:
            lines.append(line)
    if result.returncode == 0:
        return ToolResult("pass", lines=lines)
    reason = first_finding(lines)
    if not reason:
        reason = f"{rel.as_posix()} exited {result.returncode}"
    return ToolResult("fail", lines=lines, reason=reason)


def read_json_safely(root, rel, noun="sheet"):
    rel = Path(rel)
    if has_symlink_component(root, rel):
        return None, (
            f"{rel.as_posix()}: path is a symlink; refusing to read outside "
            "the repo"
        )
    if not is_within(root, root / rel):
        return None, f"{rel.as_posix()}: path is outside the repository"
    path = root / rel
    if not path.exists():
        return None, f"{rel.as_posix()} is not found"
    if not path.is_file():
        return None, f"{rel.as_posix()} is not a regular file"
    try:
        info = path.stat()
        if (info.st_mode & 0o444) == 0:
            return None, f"{rel.as_posix()}: cannot read: permission denied"
        data = path.read_bytes()
    except OSError as exc:
        return None, (
            f"{rel.as_posix()}: cannot read: {exc.strerror or 'cannot read'}"
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, f"{rel.as_posix()}: not valid UTF-8"
    try:
        sheet = json.loads(text)
    except ValueError as exc:
        reason = plain_text(str(exc).splitlines()[0])
        return None, f"{rel.as_posix()}: invalid JSON: {reason}"
    if not isinstance(sheet, dict):
        return None, f"{rel.as_posix()}: {noun} must be a JSON object"
    return sheet, None


def copy_for_isolated_check(root, folder, script_rel, tmp_path, lettering=False):
    dest = tmp_path / "script" / folder / "script.md"
    dest.parent.mkdir(parents=True)
    shutil.copyfile(root / script_rel, dest)
    if lettering:
        lettering_dir = tmp_path / "lettering"
        lettering_dir.mkdir()
        source = root / "lettering" / f"{folder}.md"
        if source.exists():
            shutil.copyfile(source, lettering_dir / source.name)


def script_item(root, folder, script_rel):
    try:
        with tempfile.TemporaryDirectory(
            prefix="issue-ready-script-"
        ) as tmp:
            tmp_path = Path(tmp)
            copy_for_isolated_check(root, folder, script_rel, tmp_path)
            result = run_tool(root, "issue_script_check.py", cwd=tmp_path)
    except OSError as exc:
        return "unknown", (
            f"cannot read {script_rel.as_posix()}: "
            f"{exc.strerror or 'cannot read'}"
        )
    if result.status == "unknown":
        return "unknown", result.reason
    if result.status == "fail":
        return "not ready", result.reason
    return "ready", f"{script_rel.as_posix()} passes the issue script check"


def panel_spec_item(root, folder):
    result = run_tool(
        root, "panel_spec.py", ["--sheet", folder], cwd=root
    )
    if result.status == "unknown":
        return "unknown", result.reason, [], None, None
    if result.status == "fail":
        return "not ready", result.reason, [], None, None
    warnings = [
        line[len("Warning: ") :].strip()
        for line in result.lines
        if line.startswith("Warning: ")
    ]
    sheet_rel = Path("build") / "spec" / f"{folder}.json"
    sheet_data, sheet_error = read_json_safely(root, sheet_rel)
    if sheet_error:
        reason = "layout sheet built"
    else:
        pages = sheet_data.get("pages") if isinstance(sheet_data, dict) else None
        count = len(pages) if isinstance(pages, list) else 0
        noun = "page" if count == 1 else "pages"
        reason = f"layout sheet built for {count} {noun}"
    return "ready", reason, warnings, sheet_data, sheet_error


def dialogue_budget_item(
    panel_status, panel_reason, checker_warnings, sheet_data, sheet_error
):
    if panel_status == "unknown":
        return "unknown", f"layout sheet check could not run: {panel_reason}"
    if panel_status == "not ready":
        return "unknown", f"layout sheet is not ready: {panel_reason}"
    if sheet_error:
        return "unknown", f"cannot read layout sheet: {sheet_error}"
    warnings = []
    if isinstance(sheet_data, dict):
        raw_warnings = sheet_data.get("warnings")
        if isinstance(raw_warnings, list):
            for warning in raw_warnings:
                if isinstance(warning, str):
                    warnings.append(plain_text(warning))
                    continue
                if not isinstance(warning, dict):
                    continue
                message = warning.get("message")
                if not message:
                    continue
                label = (
                    f"Page {warning.get('page')} Panel {warning.get('panel')}"
                )
                if warning.get("id"):
                    label += f" (panel {warning.get('id')})"
                warnings.append(f"{label}: {plain_text(message)}")
    if not warnings:
        warnings = [plain_text(line) for line in checker_warnings]
    if warnings:
        return "not ready", warnings[0]
    budget = None
    if isinstance(sheet_data, dict):
        budget = sheet_data.get("words_per_panel_budget")
    if isinstance(budget, int) and not isinstance(budget, bool):
        return "ready", f"all panels are within the {budget}-word budget"
    return "ready", "no panel is over the dialogue budget"


def page_images_item(root, folder, panel_status):
    rel = Path("pages") / folder
    path = root / rel
    if not path.exists():
        return "not ready", f"{rel.as_posix()} is not found"
    if not path.is_dir():
        return "not ready", f"{rel.as_posix()} is not a folder"
    use_sheet = panel_status == "ready"
    args = []
    if use_sheet:
        args.extend(["--sheet", folder])
    args.append(rel.as_posix())
    result = run_tool(root, "print_check.py", args, cwd=root)
    if result.status == "unknown":
        return "unknown", result.reason
    if result.status == "fail":
        return "not ready", result.reason
    warnings = [
        line[len("Warning: ") :].strip()
        for line in result.lines
        if line.startswith("Warning: ")
    ]
    if warnings:
        return "not ready", warnings[0]
    if not use_sheet:
        return (
            "unknown",
            "layout sheet is not ready, so page count and safe margin were not "
            "checked",
        )
    count = None
    for line in result.lines:
        match = re.search(r"passed for (\d+) page image", line)
        if match:
            count = int(match.group(1))
            break
    if count is None:
        return "ready", "page images pass the print check"
    noun = "page image" if count == 1 else "page images"
    verb = "passes" if count == 1 else "pass"
    return "ready", f"{count} {noun} {verb} the print check"


def pages_item(root, folder, panel_status, panel_reason, sheet_data, sheet_error):
    if panel_status == "unknown":
        return "unknown", f"layout sheet check could not run: {panel_reason}"
    if panel_status == "not ready":
        return "unknown", f"layout sheet is not ready: {panel_reason}"
    if sheet_error:
        return "unknown", f"cannot read layout sheet: {sheet_error}"
    pages = sheet_data.get("pages") if isinstance(sheet_data, dict) else None
    if not isinstance(pages, list):
        return "unknown", "layout sheet pages are missing or not a list"
    expected = len(pages)
    rel = Path("pages") / folder
    if has_symlink_component(root, rel):
        return "unknown", (
            f"{rel.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not is_within(root, root / rel):
        return "unknown", f"{rel.as_posix()}: path is outside the repository"
    path = root / rel
    if not path.exists():
        return "not ready", (
            f"0/{expected} page images: {rel.as_posix()} is not found"
        )
    if not path.is_dir():
        return "not ready", (
            f"0/{expected} page images: {rel.as_posix()} is not a folder"
        )
    if is_unreadable_dir(path):
        return "unknown", (
            f"{rel.as_posix()}: cannot read folder: permission denied"
        )
    try:
        entries = sorted(path.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        return "unknown", (
            f"{rel.as_posix()}: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        )
    count = 0
    for entry in entries:
        if entry.name == ".gitkeep":
            continue
        entry_rel = rel / entry.name
        if entry.is_symlink():
            return "unknown", (
                f"{entry_rel.as_posix()}: path is a symlink; "
                "refusing to read outside the repo"
            )
        if entry.is_file() and entry.suffix.lower() in PAGE_EXTENSIONS:
            count += 1
    if count == 0:
        return "not ready", (
            f"0/{expected} page images: {rel.as_posix()} has no page images"
        )
    if count != expected:
        return "not ready", (
            f"{count}/{expected} page images: page count differs: "
            f"{count} found, {expected} expected"
        )
    return "ready", (
        f"{count}/{expected} page images match the layout sheet"
    )


def print_rules_item(root):
    spec_rel = Path("spec")
    spec_src = root / spec_rel
    if (
        spec_src.is_dir()
        and not has_symlink_component(root, spec_rel)
    ):
        try:
            with tempfile.TemporaryDirectory(
                prefix="issue-ready-rules-"
            ) as tmp:
                tmp_path = Path(tmp)
                shutil.copytree(spec_src, tmp_path / "spec")
                result = run_tool(
                    root,
                    "print_check.py",
                    ["--rules-only"],
                    cwd=tmp_path,
                )
        except OSError as exc:
            return "unknown", (
                "cannot read spec rules: "
                f"{exc.strerror or 'cannot read'}"
            )
    else:
        result = run_tool(root, "print_check.py", ["--rules-only"], cwd=root)
    if result.status == "unknown":
        return "unknown", result.reason
    if result.status == "fail":
        return "not ready", result.reason
    return (
        "ready",
        "spec/print_rules.json and spec/panel_rules.json pass the print rules "
        "check",
    )


def lettering_item(root, folder, script_rel):
    lettering_rel = Path("lettering") / f"{folder}.md"
    exists = (root / lettering_rel).exists()
    try:
        with tempfile.TemporaryDirectory(
            prefix="issue-ready-lettering-"
        ) as tmp:
            tmp_path = Path(tmp)
            copy_for_isolated_check(
                root, folder, script_rel, tmp_path, lettering=True
            )
            result = run_tool(root, "lettering_check.py", cwd=tmp_path)
    except OSError as exc:
        return "unknown", (
            f"cannot prepare lettering check: {exc.strerror or 'cannot read'}"
        )
    if result.status == "unknown":
        return "unknown", result.reason
    if result.status == "fail":
        return "not ready", result.reason
    if exists:
        return "ready", f"{lettering_rel.as_posix()} matches the script"
    return "ready", "no lettering file is needed"


def canon_item(root, folder, script_rel):
    try:
        with tempfile.TemporaryDirectory(prefix="issue-ready-canon-") as tmp:
            tmp_path = Path(tmp)
            copy_for_isolated_check(root, folder, script_rel, tmp_path)
            result = run_tool(root, "canon_ref_check.py", cwd=tmp_path)
    except OSError as exc:
        return "unknown", (
            f"cannot prepare canon check: {exc.strerror or 'cannot read'}"
        )
    if result.status == "unknown":
        return "unknown", result.reason
    if result.status == "fail":
        for line in result.lines:
            if line.startswith("Error: canon source cannot be reached"):
                return "unknown", line[len("Error: ") :].strip()
        return "not ready", result.reason
    return "ready", "all canon references match KingVacua/VacuaInterval-Canon"


def baseline_entry_name(key):
    text = str(key).replace("\\", "/")
    prefix = "KingVacua/VacuaInterval-Canon/"
    if text.startswith(prefix):
        text = text[len(prefix):]
    parts = text.split("/")
    if len(parts) != 2 or parts[0] not in ("characters", "factions"):
        return None
    filename = parts[1]
    if not filename.endswith(".md"):
        return None
    name = filename[:-3]
    if not name or name.startswith("_") or name.casefold() == "readme":
        return None
    return name


def canon_baseline_item(root, folder, script_rel):
    script_refs = []
    try:
        with tempfile.TemporaryDirectory(
            prefix="issue-ready-canon-baseline-"
        ) as tmp:
            tmp_path = Path(tmp)
            copy_for_isolated_check(root, folder, script_rel, tmp_path)
            errors = []
            refs = canon_ref_check.collect_script_references(tmp_path, errors)
            if errors:
                return "unknown", (
                    f"cannot read canon references: {errors[0]}"
                )
            script_refs = [
                (issue, token)
                for _script_file, issue, token in refs
                if issue == folder
            ]
    except OSError as exc:
        return "unknown", (
            f"cannot prepare canon baseline check: "
            f"{exc.strerror or 'cannot read'}"
        )
    baseline, error = read_json_safely(root, BASELINE_REL, noun="baseline")
    if error:
        return "unknown", error
    names = set()
    for key in baseline:
        name = baseline_entry_name(key)
        if name:
            names.add(name)
    for _issue, token in script_refs:
        if token not in names:
            return "not ready", (
                f"canon name '{plain_text(token)}' is missing from "
                f"{BASELINE_REL.as_posix()}"
            )
    return "ready", "all canon names have a baseline entry"


def backup_item(root):
    result = run_tool(root, "backup_roundtrip_check.py", cwd=root)
    if result.status == "unknown":
        return "unknown", result.reason
    if result.status == "fail":
        reason = result.reason
        if "could not run" in reason or "timed out" in reason:
            return "unknown", reason
        return "not ready", reason
    return "ready", "backup round trip is identical"


def build_report(root, folder, script_rel, backup_result=None):
    items = []

    def add(name, status, reason):
        items.append((name, status, plain_text(reason) or status))

    status, reason = script_item(root, folder, script_rel)
    add("script", status, reason)

    panel_status, panel_reason, panel_warnings, sheet_data, sheet_error = (
        panel_spec_item(root, folder)
    )
    add("panel spec", panel_status, panel_reason)

    status, reason = dialogue_budget_item(
        panel_status, panel_reason, panel_warnings, sheet_data, sheet_error
    )
    add("dialogue budget", status, reason)

    status, reason = page_images_item(root, folder, panel_status)
    add("page images", status, reason)

    status, reason = pages_item(
        root, folder, panel_status, panel_reason, sheet_data, sheet_error
    )
    add("pages", status, reason)

    status, reason = print_rules_item(root)
    add("print rules", status, reason)

    status, reason = lettering_item(root, folder, script_rel)
    add("lettering", status, reason)

    status, reason = canon_item(root, folder, script_rel)
    add("canon references", status, reason)

    status, reason = canon_baseline_item(root, folder, script_rel)
    add("canon", status, reason)

    if backup_result is None:
        backup_result = backup_item(root)
    add("backup", backup_result[0], backup_result[1])
    return items


def first_problem(items):
    for name, status, reason in items:
        if status != "ready":
            return name, status, reason
    return None


def report_text(folder, items):
    lines = [f"Issue {folder} readiness"]
    for name, status, reason in items:
        lines.append(f"{name}: {status}: {reason}")
    problem = first_problem(items)
    if problem is None:
        lines.append("Result: ready")
    else:
        name, status, reason = problem
        if status == "not ready":
            lines.append(
                f"Result: not ready: first missing is {name}: {reason}"
            )
        else:
            lines.append(f"Result: unknown: first unknown is {name}: {reason}")
    return "\n".join(lines) + "\n"


def summary_line(folder, items):
    problem = first_problem(items)
    if problem is None:
        return f"{folder}: ready"
    name, status, reason = problem
    if status == "not ready":
        return f"{folder}: not ready: first missing is {name}: {reason}"
    return f"{folder}: unknown: first unknown is {name}: {reason}"


def emit_report(report_rel, root, text):
    if report_rel is not None:
        write_report(root, report_rel, text)
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except OSError as exc:
        reason = getattr(exc, "strerror", None) or str(exc) or "cannot write"
        print(f"Error: cannot write report: {plain_text(reason)}")
        return 1
    return 0


def run_one_issue(root, raw_issue, report_rel):
    folder, script_rel = resolve_issue(root, raw_issue)
    prepare_issue_paths(root, folder)
    items = build_report(root, folder, script_rel)
    text = report_text(folder, items)
    code = 0 if first_problem(items) is None else 1
    emitted = emit_report(report_rel, root, text)
    return 1 if emitted else code


def run_all_issues(root, report_rel):
    folders = list_issue_folders(root)
    if not folders:
        text = "No issues found.\n"
        emitted = emit_report(report_rel, root, text)
        return 1 if emitted else 0
    lines = []
    any_bad = False
    backup_cache = None
    for folder in folders:
        script_rel, script_bad = issue_folder_script_state(root, folder)
        if script_bad is not None:
            lines.append(
                f"{folder}: not ready: first missing is script: {script_bad}"
            )
            any_bad = True
            continue
        try:
            prepare_issue_paths(root, folder)
        except Refusal as exc:
            lines.append(f"{folder}: not ready: {plain_text(str(exc))}")
            any_bad = True
            continue
        if backup_cache is None:
            backup_cache = backup_item(root)
        items = build_report(
            root, folder, script_rel, backup_result=backup_cache
        )
        lines.append(summary_line(folder, items))
        if first_problem(items) is not None:
            any_bad = True
    text = "\n".join(lines) + "\n"
    emitted = emit_report(report_rel, root, text)
    if emitted:
        return 1
    return 1 if any_bad else 0


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args.get("help"):
            print_usage()
            return 0
        configured_tool_timeout()
        root = Path.cwd()
        report_rel = None
        if args.get("report") is not None:
            report_rel = validate_report_path(root, args["report"])
        if args.get("all"):
            return run_all_issues(root, report_rel)
        return run_one_issue(root, args["issue"], report_rel)
    except Refusal as exc:
        print(f"Error: {plain_text(str(exc))}")
        return 1
    except OSError as exc:
        print(
            "Error: cannot finish report: "
            f"{plain_text(exc.strerror or 'filesystem error')}"
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
