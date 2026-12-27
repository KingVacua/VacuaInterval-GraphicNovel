#!/usr/bin/env python3
"""Write one plain shipping report for every issue.

Usage:
  python scripts/ship_status.py
  python scripts/ship_status.py issue-01
  python scripts/ship_status.py --issue issue-01
  python scripts/ship_status.py --help

It covers the whole print pack: every issue folder under script/ and every
issue page folder under pages/. For every issue this runs the existing checks:
page plan, panel spec, page images and print sizes, spreads, PDF, print
handoff and publish. A pages folder with no script.md is reported, and every
page image in it is checked. It writes build/ship-status.md with one line per
issue: "SHIP: issue-01 ready" or "SHIP: issue-01 not ready". Each blocker
line starts with the issue name, names the exact file and gives the exact
number needed. When the repository has no issues the report is one line:
"SHIP: no issues".

It writes only under build/, follows no symlinks and changes no book, gate,
script, canon or art file.
"""
import io
import os
import re
import runpy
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

import safe_write  # noqa: E402
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402

REQUIRED_SCRIPTS = (
    "panel_spec.py",
    "publish_check.py",
    "publish_pack.py",
    "print_check.py",
    "page_proof.py",
    "page_plan_check.py",
    "spread_check.py",
    "build_pdf.py",
    "pdf_check.py",
    "print_handoff.py",
    "handoff_check.py",
    "issue_ready.py",
    "build_epub.py",
    "epub_access_check.py",
    "build_reader.py",
    "layout_sheet.py",
    "lfs_check.py",
    "timeout_guard.py",
)


def _has_symlink_parent(base, path):
    try:
        if Path(base).is_symlink():
            return True
        current = Path(base)
        for part in Path(path).parts[len(Path(base).parts):]:
            current = current / part
            if current.is_symlink():
                return True
    except OSError:
        return True
    return False


def precheck_import_scripts():
    for name in REQUIRED_SCRIPTS:
        path = SCRIPT_DIR / name
        rel = f"scripts/{name}"
        if _has_symlink_parent(SCRIPT_DIR, path):
            print(
                f"Error: {rel}: path is a symlink; refusing to read outside "
                "the repo"
            )
            raise SystemExit(1)
        if not path.exists():
            print(f"Error: {rel} is not found")
            raise SystemExit(1)
        if not path.is_file():
            print(f"Error: {rel}: not a regular file")
            raise SystemExit(1)
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            print(
                f"Error: {rel}: cannot read: {exc.strerror or 'cannot read'}"
            )
            raise SystemExit(1) from None
        if (mode & 0o444) == 0:
            print(f"Error: {rel}: cannot read: permission denied")
            raise SystemExit(1)
        if (mode & 0o111) == 0:
            print(f"Error: {rel} is not executable")
            raise SystemExit(1)


precheck_import_scripts()

try:
    import page_proof  # noqa: E402
    import panel_spec  # noqa: E402
    import print_check  # noqa: E402
except ModuleNotFoundError as exc:
    missing = getattr(exc, "name", "") or "helper"
    print(f"Error: scripts/{missing}.py is not found")
    raise SystemExit(1) from None
except BaseException as exc:  # never show a traceback for a broken helper
    print(f"Error: scripts: cannot load helper: {exc.__class__.__name__}")
    raise SystemExit(1) from None

try:
    import publish_check  # noqa: E402
except BaseException:
    # A broken publish_check.py is a failed ship step, not a crash. Keep the
    # rest of the report running and let the subprocess failure become a
    # blocker line so the SHIP line cannot say ready.
    publish_check = None


class FallbackPublishError(Exception):
    """Plain issue selection error when publish_check.py cannot be loaded."""


def issue_sort_key(name):
    if publish_check is not None:
        return publish_check.issue_sort_key(name)
    match = re.fullmatch(r"issue-(\d+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def fallback_normalize_issue(raw):
    text = str(raw)
    if len(text) > 4096:
        raise FallbackPublishError("argument is too long")
    if not text.strip():
        raise FallbackPublishError("--issue needs an issue name")
    if (
        text.startswith("-")
        or "/" in text
        or "\\" in text
        or ".." in text
        or Path(text).is_absolute()
    ):
        shown = Path(text).name if Path(text).is_absolute() else text
        raise FallbackPublishError(
            f"{shown}: path is outside the repository"
        )
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise FallbackPublishError("argument contains control characters")
    match = re.fullmatch(r"(?:issue-)?([0-9]+)", text)
    if match:
        number = int(match.group(1))
        if number < 1:
            raise FallbackPublishError(
                f"issue number '{text}' must be 1 or more"
            )
        return f"issue-{number:02d}"
    return text


def select_issues(root, raw_issue):
    if publish_check is not None:
        try:
            return publish_check.select_issues(root, raw_issue)
        except publish_check.PublishError as exc:
            raise Refusal(plain_text(exc)) from None
    try:
        issue = fallback_normalize_issue(raw_issue)
    except FallbackPublishError as exc:
        raise Refusal(plain_text(exc)) from None
    script_rel = Path("script") / issue / "script.md"
    if panel_spec.has_symlink_component(root, Path("script")):
        raise Refusal(
            "script: path is a symlink; refusing to read outside the repo"
        )
    if panel_spec.has_symlink_component(root, Path("script") / issue):
        raise Refusal(
            f"script/{issue}: path is a symlink; refusing to read outside "
            "the repo"
        )
    if panel_spec.has_symlink_component(root, script_rel):
        raise Refusal(
            f"{script_rel.as_posix()}: path is a symlink; refusing to read "
            "outside the repo"
        )
    if not (root / script_rel).is_file():
        raise Refusal(
            f"unknown issue '{issue}': {script_rel.as_posix()} is not found"
        )
    return [issue]


def validate_build_guard(root):
    if publish_check is not None:
        try:
            publish_check.validate_build_guard(root)
        except publish_check.PublishError as exc:
            raise Refusal(plain_text(exc)) from None
        return
    rel = Path("build")
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            "cannot write build/: path is a symlink; refusing to write "
            "through it"
        )
    path = root / rel
    if path.exists():
        if not path.is_dir():
            raise Refusal("cannot write build/: parent path is not a folder")
        if (path.stat().st_mode & 0o222) == 0:
            raise Refusal("cannot write build/: folder is read-only")
        return
    try:
        mode = root.stat().st_mode
    except OSError:
        mode = 0
    if (mode & 0o222) == 0:
        raise Refusal("cannot write build/: folder is read-only")

ITEM_RE = re.compile(
    r"^(?:script|panel spec|dialogue budget|page images|pages|print rules|"
    r"lettering|canon references|canon|backup): (?:not ready|unknown): (.*)$"
)
PAGE_RE = re.compile(r"^pages/(?P<issue>issue-[0-9]+)/(?P<name>[^/:]+): (?P<rest>.*)$")
NO_BLEED_RE = re.compile(
    r"^no bleed area: image is ([0-9]+) x ([0-9]+) pixels, needs at least "
    r"([0-9]+) x ([0-9]+) pixels for ([0-9.]+) in bleed on each side at "
    r"([0-9.]+) ppi$"
)
PIXEL_RE = re.compile(
    r"^pixel size does not reach the required ([0-9.]+) pixels per inch "
    r"\(ppi\) at the page size: image is ([0-9]+) x ([0-9]+) pixels, needs "
    r"at least ([0-9]+) x ([0-9]+) pixels for ([0-9.]+) x ([0-9.]+) in$"
)
SHAPE_RE = re.compile(
    r"^sides do not match the page shape: image is ([0-9]+) x ([0-9]+) "
    r"pixels, page shape is ([0-9.]+) x ([0-9.]+) in$"
)


class Refusal(Exception):
    """One plain refusal line."""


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


def parse_args(argv):
    raw_issue = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--help":
            print("Usage: python scripts/ship_status.py [issue]")
            print("Options:")
            print("  --issue ISSUE  write the report for one issue")
            print("  --help         show this help")
            raise SystemExit(0)
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise Refusal("--issue needs an issue name")
            if raw_issue is not None:
                raise Refusal("give an issue name only once")
            raw_issue = argv[index + 1]
            index += 2
            continue
        if arg.startswith("--issue="):
            if raw_issue is not None:
                raise Refusal("give an issue name only once")
            raw_issue = arg.split("=", 1)[1]
            index += 1
            continue
        if arg.startswith("-"):
            raise Refusal(f"unknown option '{arg}'")
        if raw_issue is not None:
            raise Refusal("give an issue name only once")
        raw_issue = arg
        index += 1
    return raw_issue


def check_folder(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise Refusal(f"cannot write {shown}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_dir():
            raise Refusal(f"cannot write {shown}: path is not a folder")
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise Refusal(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise Refusal(f"cannot write {shown}: folder is read-only")
        return
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            raise Refusal(
                f"cannot write {shown}: parent path is not a folder"
            )
        try:
            mode = parent.stat().st_mode
        except OSError as exc:
            raise Refusal(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise Refusal(f"cannot write {shown}: folder is read-only")
        return
    try:
        mode = root.stat().st_mode
    except OSError:
        mode = 0
    if (mode & 0o222) == 0:
        raise Refusal(f"cannot write {shown}: folder is read-only")


def check_file(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise Refusal(f"cannot write {shown}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_file():
            raise Refusal(f"cannot write {shown}: path is not a regular file")
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise Refusal(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise Refusal(f"cannot write {shown}: file is read-only")
    check_folder(root, rel.parent)


def write_text_atomic(root, rel, text):
    check_file(root, rel)
    path = root / rel
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        safe_write.write_text(
            root, rel, text, mode=0o644, preserve_mode=False
        )
    except OSError as exc:
        raise Refusal(
            f"cannot write {rel.as_posix()}: {safe_write.reason_of(exc)}"
        ) from None


def check_script_file(root, script_name):
    rel = Path("scripts") / script_name
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, root / rel):
        raise Refusal(f"{shown}: path is outside the repository")
    path = root / rel
    if not path.exists():
        raise Refusal(f"{shown} is not found")
    if not path.is_file():
        raise Refusal(f"{shown}: not a regular file")
    try:
        mode = path.stat().st_mode
    except OSError as exc:
        raise Refusal(
            f"{shown}: cannot read: {exc.strerror or 'cannot read'}"
        ) from None
    if (mode & 0o444) == 0:
        raise Refusal(f"{shown}: cannot read: permission denied")
    if (mode & 0o111) == 0:
        raise Refusal(f"{shown} is not executable")


def _refuse_read_symlinks(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    path = root / rel
    if not path.exists() or not path.is_dir():
        return
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            current_rel = current.relative_to(root).as_posix()
            raise Refusal(
                f"{current_rel}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for child in entries:
            child_rel = child.relative_to(root)
            child_shown = child_rel.as_posix()
            if child.is_symlink() or panel_spec.has_symlink_component(
                root, child_rel
            ):
                raise Refusal(
                    f"{child_shown}: path is a symlink; refusing to read "
                    "outside the repo"
                )
            if child.is_dir():
                stack.append(child)


def guard_input_paths(root, issues):
    for top in (Path("script"), Path("pages"), Path("panels"), Path("lettering")):
        if panel_spec.has_symlink_component(root, top):
            raise Refusal(
                f"{top.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
    for issue in issues:
        for rel in (
            Path("script") / issue,
            Path("pages") / issue,
            Path("panels") / issue,
            Path("lettering") / f"{issue}.md",
        ):
            _refuse_read_symlinks(root, rel)


def _refuse_write_symlinks(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    path = root / rel
    if not path.exists() or not path.is_dir():
        return
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            current_rel = current.relative_to(root).as_posix()
            raise Refusal(
                f"cannot write {current_rel}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for child in entries:
            child_rel = child.relative_to(root)
            child_shown = child_rel.as_posix()
            if child.is_symlink() or panel_spec.has_symlink_component(
                root, child_rel
            ):
                raise Refusal(
                    f"cannot write {child_shown}: path is a symlink; "
                    "refusing to write through it"
                )
            if child.is_dir():
                stack.append(child)


def guard_pack_output_paths(root):
    _refuse_write_symlinks(root, Path("build"))


def preflight_rules(root):
    try:
        print_check.load_print_rules(root, include_values=True)
        page_proof.load_panel_rules(root, include_values=True)
    except print_check.PrintError as exc:
        raise Refusal(plain_text(exc)) from None
    except page_proof.ProofError as exc:
        raise Refusal(plain_text(exc)) from None


def remove_stale_report(root, rel):
    try:
        if panel_spec.has_symlink_component(root, rel):
            return
        path = root / rel
        if path.is_symlink() or not path.is_file():
            return
        path.unlink()
    except OSError:
        pass


def clean_stale_temps(root, rel):
    parent_rel = rel.parent
    if panel_spec.has_symlink_component(root, parent_rel):
        return
    parent = root / parent_rel
    if not parent.exists() or not parent.is_dir():
        return
    prefix = f".{rel.name}."
    try:
        children = sorted(parent.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise Refusal(
            f"cannot clean stale temp in {parent_rel.as_posix()}: "
            f"{exc.strerror or 'cannot read folder'}"
        ) from None
    for child in children:
        if not (child.name.startswith(prefix) and child.name.endswith(".tmp")):
            continue
        shown = (parent_rel / child.name).as_posix()
        if child.is_symlink() or not child.is_file():
            raise Refusal(
                f"cannot clean stale temp {shown}: not a regular file"
            )
        try:
            child.unlink()
        except OSError as exc:
            raise Refusal(
                f"cannot clean stale temp {shown}: "
                f"{exc.strerror or 'cannot remove'}"
            ) from None


def _scan_issue_root(root, rel, kind):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, root / rel):
        raise Refusal(f"{shown}: path is outside the repository")
    folder = root / rel
    if not folder.exists():
        return []
    if not folder.is_dir():
        raise Refusal(f"{shown}/: not a folder")
    if panel_spec.is_unreadable_dir(folder):
        raise Refusal(
            f"{shown}/: cannot read folder: permission denied"
        )
    try:
        entries = sorted(folder.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise Refusal(
            f"{shown}/: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    issues = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        rel_entry = rel / entry.name
        if entry.is_symlink():
            raise Refusal(
                f"{rel_entry.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not entry.is_dir():
            continue
        if kind == "script":
            script_rel = rel_entry / "script.md"
            if panel_spec.has_symlink_component(root, script_rel):
                raise Refusal(
                    f"{script_rel.as_posix()}: path is a symlink; refusing to "
                    "read outside the repo"
                )
            has_content = (root / script_rel).is_file()
        else:
            has_content = False
        if not has_content:
            try:
                children = sorted(
                    entry.iterdir(), key=lambda item: item.name
                )
            except OSError as exc:
                raise Refusal(
                    f"{rel_entry.as_posix()}: cannot read folder: "
                    f"{exc.strerror or 'cannot read'}"
                ) from None
            has_content = any(
                not child.name.startswith(".")
                and child.name != ".gitkeep"
                for child in children
            )
        if has_content:
            issues.append(entry.name)
    return issues


def discover_issue_names(root):
    names = set(_scan_issue_root(root, Path("script"), "script"))
    names.update(_scan_issue_root(root, Path("pages"), "pages"))
    return sorted(names, key=issue_sort_key)


class _ToolResult:
    def __init__(self, returncode, stdout, stderr):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class _ToolTimeout(Exception):
    pass


def _purge_other_script_modules(script_dir):
    names = {path.stem for path in script_dir.glob("*.py")}
    for name in list(sys.modules):
        if name not in names:
            continue
        module = sys.modules.get(name)
        filename = getattr(module, "__file__", None)
        if not filename:
            continue
        try:
            path = Path(filename).resolve()
        except (OSError, RuntimeError):
            continue
        if path.parent != script_dir:
            sys.modules.pop(name, None)


def _run_tool_in_process(root, script_rel, args, timeout):
    if threading.current_thread() is not threading.main_thread():
        raise TimeoutUnavailable("time limit needs the main thread")
    script = Path(root) / "scripts" / script_rel
    script_dir = script.resolve().parent
    _purge_other_script_modules(script_dir)
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_stdout, old_stderr = sys.stdout, sys.stderr
    old_env = os.environ.copy()
    out_file = tempfile.TemporaryFile()
    err_file = tempfile.TemporaryFile()
    saved_out_fd = os.dup(1)
    saved_err_fd = os.dup(2)
    out = io.TextIOWrapper(
        io.FileIO(1, "w", closefd=False),
        encoding="utf-8",
        errors="replace",
        write_through=True,
    )
    err = io.TextIOWrapper(
        io.FileIO(2, "w", closefd=False),
        encoding="utf-8",
        errors="replace",
        write_through=True,
    )
    code = 0
    limit = None
    unavailable = None
    try:
        os.chdir(str(root))
        sys.argv = [f"scripts/{script_rel}", *args]
        sys.path.insert(0, str(script_dir))
        sys.dont_write_bytecode = True
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            try:
                old_stdout.flush()
                old_stderr.flush()
            except (OSError, ValueError):
                pass
            os.dup2(out_file.fileno(), 1)
            os.dup2(err_file.fileno(), 2)
            sys.stdout, sys.stderr = out, err
            with time_limit(timeout, f"scripts/{script_rel} timed out") as limit:
                try:
                    runpy.run_path(str(script), run_name="__main__")
                except SystemExit as exc:
                    value = exc.code
                    if value is None:
                        code = 0
                    elif isinstance(value, int):
                        code = value
                    else:
                        print(value, file=err)
                        code = 1
                except BaseException as exc:
                    if getattr(exc, "guard", None) is limit:
                        raise
                    traceback.print_exc(file=err)
                    code = 1
        except TimeoutUnavailable as exc:
            unavailable = str(exc)
        finally:
            try:
                out.flush()
                err.flush()
            except (OSError, ValueError):
                pass
            sys.stdout, sys.stderr = old_stdout, old_stderr
            try:
                os.dup2(saved_out_fd, 1)
                os.dup2(saved_err_fd, 2)
            except OSError:
                pass
            try:
                out.detach().close()
                err.detach().close()
            except (OSError, ValueError):
                pass
        out_file.seek(0)
        err_file.seek(0)
        raw_out = out_file.read()
        raw_err = err_file.read()
    finally:
        os.chdir(old_cwd)
        sys.argv = old_argv
        sys.path[:] = old_path
        os.environ.clear()
        os.environ.update(old_env)
        for fd in (saved_out_fd, saved_err_fd):
            try:
                os.close(fd)
            except OSError:
                pass
        out_file.close()
        err_file.close()
    if unavailable is not None:
        raise TimeoutUnavailable(unavailable)
    if limit is not None and limit.expired:
        raise _ToolTimeout()
    return _ToolResult(
        code,
        raw_out.decode("utf-8", errors="replace"),
        raw_err.decode("utf-8", errors="replace"),
    )


def run_tool(root, script, args, timeout=180):
    check_script_file(root, script)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, str(root / "scripts" / script), *args]
    try:
        return _run_tool_in_process(root, script, args, timeout)
    except _ToolTimeout:
        return None
    except TimeoutUnavailable:
        pass
    try:
        return subprocess.run(
            command,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError as exc:
        raise Refusal(
            f"scripts/{script}: cannot run: {exc.strerror or 'run failed'}"
        ) from None


def output_lines(result, prefixes):
    if result is None:
        return []
    lines = []
    for raw in result.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(line.startswith(prefix) for prefix in prefixes):
            lines.append(line)
    return lines


def belongs_to_issue(issue, line):
    found = re.findall(r"issue-[0-9]+", line)
    return not found or issue in found


def blocker_from_raw(issue, raw):
    line = plain_text(raw)
    if not line:
        return None
    changed = True
    while changed:
        changed = False
        for prefix in ("Error: ", "Warning: ", "FAIL: "):
            if line.startswith(prefix):
                line = line[len(prefix):].strip()
                changed = True
    if ": FAIL: " in line:
        line = line.split(": FAIL: ", 1)[1].strip()
    match = ITEM_RE.match(line)
    if match:
        line = match.group(1).strip()
    if not line:
        return None
    if line.startswith("Result:"):
        return None
    page = PAGE_RE.match(line)
    if page:
        page_issue = page.group("issue")
        name = page.group("name")
        rest = page.group("rest").strip()
        bleed = NO_BLEED_RE.match(rest)
        if bleed:
            width, height, need_w, need_h, bleed_in, ppi = bleed.groups()
            return (
                f"{page_issue}: {name} is {width} x {height} pixels; needs at "
                f"least {need_w} x {need_h} pixels for {bleed_in} in bleed at "
                f"{ppi} ppi"
            )
        pixel = PIXEL_RE.match(rest)
        if pixel:
            ppi, width, height, need_w, need_h, trim_w, trim_h = (
                pixel.groups()
            )
            return (
                f"{page_issue}: {name} is {width} x {height} pixels; needs at "
                f"least {need_w} x {need_h} pixels for {trim_w} x {trim_h} in "
                f"at {ppi} ppi"
            )
        shape = SHAPE_RE.match(rest)
        if shape:
            width, height, trim_w, trim_h = shape.groups()
            return (
                f"{page_issue}: {name} is {width} x {height} pixels; page "
                f"shape is {trim_w} x {trim_h} in"
            )
        return f"{page_issue}: {name}: {plain_text(rest)}"
    if line.startswith(f"{issue}:"):
        return line
    return f"{issue}: {line}"


def is_missing_pages_line(issue, line):
    if f"pages/{issue}" not in line:
        return False
    return "is not found" in line or "folder is missing" in line


def collect_blockers(issue, raws):
    blockers = []
    seen = set()
    for raw in raws:
        line = blocker_from_raw(issue, raw)
        if not line:
            continue
        if line in seen:
            continue
        seen.add(line)
        blockers.append(line)
    missing = [
        line for line in blockers if is_missing_pages_line(issue, line)
    ]
    if len(missing) > 1:
        best = next(
            (
                line
                for line in missing
                if re.search(r"[0-9]+/[0-9]+ page images", line)
            ),
            missing[0],
        )
        result = []
        placed = False
        for line in blockers:
            if is_missing_pages_line(issue, line):
                if not placed:
                    result.append(best)
                    placed = True
                continue
            result.append(line)
        blockers = result
    return blockers


def run_unscripted_issue(root, issue, global_raw):
    raws = []
    for line in global_raw:
        if not belongs_to_issue(issue, line):
            continue
        if "script.md" in line and (
            "missing" in line or "not found" in line
        ):
            continue
        raws.append(line)
    raws.append(f"Error: script/{issue}/script.md is not found")
    pages_rel = Path("pages") / issue
    pages_path = root / pages_rel
    if pages_path.is_dir() and not panel_spec.has_symlink_component(
        root, pages_rel
    ):
        result = run_tool(root, "print_check.py", [pages_rel.as_posix()])
        if result is None:
            raws.append("Error: scripts/print_check.py did not finish")
        else:
            prefix = pages_rel.as_posix() + "/"
            for line in output_lines(result, ("Error:", "Warning:")):
                if prefix in line or line.startswith(f"Error: {pages_rel.as_posix()}:"):
                    raws.append(line)
    return collect_blockers(issue, raws)


PACK_STEP_SCRIPTS = (
    ("EPUB build", "build_epub.py"),
    ("EPUB access", "epub_access_check.py"),
    ("reader build", "build_reader.py"),
)
PUBLISH_STEP_RE = re.compile(
    r"^(?:issue-[0-9]+ )?(?P<label>issue ready|print order and spreads|"
    r"PDF build and PDF check|print handoff|EPUB build|EPUB access|"
    r"reader build): (?P<state>PASS|FAIL: (?P<reason>.*))$"
)


def publish_step_blockers(issue, result, cause_script):
    lines = [
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip()
    ]
    raws = []
    seen = {}
    for line in lines:
        match = PUBLISH_STEP_RE.match(line)
        if not match:
            continue
        label = match.group("label")
        if label not in dict(PACK_STEP_SCRIPTS):
            continue
        if match.group("state") == "PASS":
            seen[label] = True
            continue
        seen[label] = False
        script = dict(PACK_STEP_SCRIPTS)[label]
        reason = plain_text(match.group("reason") or "step failed")
        raws.append(f"Error: scripts/{script} failed: {reason}")
    for line in lines:
        if line.startswith("Error:"):
            raws.append(line)
        elif ": FAIL: " in line and not PUBLISH_STEP_RE.match(line):
            raws.append(f"Error: {line}")
        elif line.startswith("FAIL:"):
            raws.append(f"Error: {line}")
    failed_seen = any(value is False for value in seen.values())
    failed_script = next(
        (
            script
            for label, script in PACK_STEP_SCRIPTS
            if seen.get(label) is False
        ),
        cause_script,
    )
    for label, script in PACK_STEP_SCRIPTS:
        if label not in seen:
            raws.append(
                f"Error: scripts/{script} was skipped because "
                f"scripts/{failed_script} failed"
            )
    return raws, seen, failed_seen


def run_issue_checks(root, issue, global_raw):
    script_rel = Path("script") / issue / "script.md"
    if not (root / script_rel).is_file():
        return run_unscripted_issue(root, issue, global_raw)
    raws = [line for line in global_raw if belongs_to_issue(issue, line)]
    panel_result = run_tool(root, "panel_spec.py", ["--sheet", issue])
    panel_ok = panel_result is not None and panel_result.returncode == 0
    if panel_result is None:
        raws.append("Error: scripts/panel_spec.py did not finish")
    else:
        panel_errors = output_lines(panel_result, ("Error:", "FAIL:"))
        raws.extend(panel_errors)
        if panel_result.returncode != 0 and not panel_errors:
            raws.append(
                f"Error: scripts/panel_spec.py exited {panel_result.returncode}"
            )
        elif panel_errors:
            panel_ok = False
    print_args = ["--sheet", issue] if panel_ok else []
    print_args.append(f"pages/{issue}")
    print_result = run_tool(root, "print_check.py", print_args)
    if print_result is None:
        raws.append("Error: scripts/print_check.py did not finish")
    else:
        print_errors = output_lines(print_result, ("Error:", "FAIL:"))
        raws.extend(print_errors)
        page_errors = [
            line
            for line in print_errors
            if f"pages/{issue}/" in line or f"spec/" in line
        ]
        if print_result.returncode != 0 and not page_errors:
            fallback = output_lines(print_result, ("Error:",))
            if fallback:
                raws.extend(fallback)
            else:
                raws.append(
                    f"Error: scripts/print_check.py exited "
                    f"{print_result.returncode}"
                )
        for line in output_lines(print_result, ("Warning:",)):
            if f"pages/{issue}/" in line and print_result.returncode != 0:
                raws.append(line)
    if not (root / "pages" / issue).is_dir():
        for skipped in (
            "build_pdf.py",
            "pdf_check.py",
            "print_handoff.py",
            "handoff_check.py",
            "publish_check.py",
            "publish_pack.py",
        ):
            raws.append(
                f"Error: scripts/{skipped} was skipped because "
                f"pages/{issue} is missing"
            )
        for label, script in PACK_STEP_SCRIPTS:
            raws.append(
                f"Error: scripts/{script} was skipped because "
                f"pages/{issue} is missing"
            )
        return collect_blockers(issue, raws)
    pdf_result = run_tool(root, "build_pdf.py", ["--issue", issue])
    pdf_ok = pdf_result is not None and pdf_result.returncode == 0
    if pdf_result is None:
        raws.append("Error: scripts/build_pdf.py did not finish")
        pdf_ok = False
    else:
        pdf_errors = output_lines(pdf_result, ("Error:", "FAIL:"))
        raws.extend(pdf_errors)
        if pdf_result.returncode != 0 and not pdf_errors:
            raws.append(
                f"Error: scripts/build_pdf.py exited {pdf_result.returncode}"
            )
        elif pdf_errors:
            pdf_ok = False
    if pdf_ok:
        pdf_check = run_tool(root, "pdf_check.py", ["--issue", issue])
        if pdf_check is None:
            raws.append("Error: scripts/pdf_check.py did not finish")
        else:
            check_errors = output_lines(pdf_check, ("Error:", "FAIL:"))
            raws.extend(check_errors)
            if pdf_check.returncode != 0 and not check_errors:
                raws.append(
                    f"Error: scripts/pdf_check.py exited "
                    f"{pdf_check.returncode}"
                )
    else:
        raws.append(
            "Error: scripts/pdf_check.py was skipped because "
            "scripts/build_pdf.py failed"
        )
    handoff_result = run_tool(root, "print_handoff.py", ["--issue", issue])
    handoff_ok = handoff_result is not None and handoff_result.returncode == 0
    if handoff_result is None:
        raws.append("Error: scripts/print_handoff.py did not finish")
        handoff_ok = False
    else:
        handoff_errors = output_lines(handoff_result, ("Error:", "FAIL:"))
        raws.extend(handoff_errors)
        if handoff_result.returncode != 0 and not handoff_errors:
            raws.append(
                f"Error: scripts/print_handoff.py exited "
                f"{handoff_result.returncode}"
            )
        elif handoff_errors:
            handoff_ok = False
    if handoff_ok:
        handoff_check = run_tool(root, "handoff_check.py", ["--issue", issue])
        if handoff_check is None:
            raws.append("Error: scripts/handoff_check.py did not finish")
        else:
            check_errors = output_lines(handoff_check, ("Error:", "FAIL:"))
            raws.extend(check_errors)
            if handoff_check.returncode != 0 and not check_errors:
                raws.append(
                    f"Error: scripts/handoff_check.py exited "
                    f"{handoff_check.returncode}"
                )
    else:
        raws.append(
            "Error: scripts/handoff_check.py was skipped because "
            "scripts/print_handoff.py failed"
        )
    core_failed = bool(collect_blockers(issue, raws))
    ready_line = f"PUBLISH: {issue} ready to ship (print pack, EPUB, reader)"
    if core_failed:
        publish_result = run_tool(root, "publish_check.py", [issue])
        if publish_result is None:
            raws.append("Error: scripts/publish_check.py did not finish")
            for label, script in PACK_STEP_SCRIPTS:
                raws.append(
                    f"Error: scripts/{script} was skipped because "
                    "scripts/publish_check.py failed"
                )
        else:
            publish_lines = publish_result.stdout.splitlines()
            publish_errors = [
                line.strip()
                for line in publish_lines
                if line.strip()
                and (
                    ": FAIL: " in line
                    or line.strip().startswith("Error:")
                    or line.strip().startswith("FAIL:")
                    or (
                        line.strip().startswith("PUBLISH:")
                        and "not ready" in line
                    )
                )
            ]
            raws.extend(publish_errors)
            step_raws, _seen, failed_seen = publish_step_blockers(
                issue, publish_result, "publish_check.py"
            )
            raws.extend(step_raws)
            if publish_result.returncode != 0:
                if not publish_errors and not failed_seen:
                    raws.append(
                        f"Error: scripts/publish_check.py exited "
                        f"{publish_result.returncode}"
                    )
            elif not any(
                line.strip() == ready_line for line in publish_lines
            ):
                raws.append(
                    "Error: scripts/publish_check.py did not report ready"
                )
        raws.append(
            "Error: scripts/publish_pack.py was skipped because "
            "scripts/publish_check.py failed"
        )
        return collect_blockers(issue, raws)
    pack_result = run_tool(root, "publish_pack.py", [issue])
    if pack_result is None:
        raws.append("Error: scripts/publish_pack.py did not finish")
        for label, script in PACK_STEP_SCRIPTS:
            raws.append(
                f"Error: scripts/{script} was skipped because "
                "scripts/publish_pack.py failed"
            )
    else:
        pack_lines = pack_result.stdout.splitlines()
        pack_errors = [
            line.strip()
            for line in pack_lines
            if line.strip()
            and (
                ": FAIL: " in line
                or line.strip().startswith("Error:")
                or line.strip().startswith("FAIL:")
                or (
                    line.strip().startswith("PUBLISH:")
                    and "not ready" in line
                )
            )
        ]
        raws.extend(pack_errors)
        pack_step_raws, _pack_seen, pack_failed = publish_step_blockers(
            issue, pack_result, "publish_pack.py"
        )
        raws.extend(pack_step_raws)
        pack_marker = f"PACK: build/publish/{issue} written "
        marker_ok = any(
            line.strip().startswith(pack_marker) for line in pack_lines
        )
        pack_dir = root / "build" / "publish" / issue
        note = pack_dir / "ship-note.txt"
        if pack_result.returncode != 0:
            if not pack_errors and not pack_failed:
                raws.append(
                    f"Error: scripts/publish_pack.py exited "
                    f"{pack_result.returncode}"
                )
        elif not marker_ok or not pack_dir.is_dir():
            raws.append(
                f"Error: scripts/publish_pack.py did not write "
                f"build/publish/{issue}"
            )
        elif note.is_symlink() or not note.is_file():
            raws.append(
                f"Error: scripts/publish_pack.py did not write "
                f"build/publish/{issue}/ship-note.txt"
            )
        elif not any(line.strip() == ready_line for line in pack_lines):
            raws.append(
                "Error: scripts/publish_pack.py did not report ready"
            )
    return collect_blockers(issue, raws)


def build_report(root, issues):
    if not issues:
        return "SHIP: no issues\n"
    global_raw = []
    plan_result = run_tool(root, "page_plan_check.py", [])
    if plan_result is None:
        global_raw.append("Error: scripts/page_plan_check.py did not finish")
    else:
        global_raw.extend(
            output_lines(plan_result, ("FAIL:", "Error:"))
        )
        if plan_result.returncode != 0 and not output_lines(
            plan_result, ("FAIL:", "Error:")
        ):
            global_raw.append(
                f"Error: scripts/page_plan_check.py exited "
                f"{plan_result.returncode}"
            )
    spread_result = run_tool(root, "spread_check.py", [])
    if spread_result is None:
        global_raw.append("Error: scripts/spread_check.py did not finish")
    else:
        global_raw.extend(
            output_lines(spread_result, ("FAIL:", "Error:"))
        )
        if spread_result.returncode != 0 and not output_lines(
            spread_result, ("FAIL:", "Error:")
        ):
            global_raw.append(
                f"Error: scripts/spread_check.py exited "
                f"{spread_result.returncode}"
            )
    lines = []
    for issue in issues:
        blockers = run_issue_checks(root, issue, global_raw)
        if blockers:
            lines.append(f"SHIP: {issue} not ready")
            lines.extend(blockers)
        else:
            lines.append(f"SHIP: {issue} ready")
    return "\n".join(lines) + "\n"


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        raw_issue = parse_args(args)
        root = Path.cwd()
        if raw_issue is None:
            issues = discover_issue_names(root)
        else:
            issues = select_issues(root, raw_issue)
        validate_build_guard(root)
        rel = Path("build") / "ship-status.md"
        check_file(root, rel)
        clean_stale_temps(root, rel)
        try:
            preflight_rules(root)
            guard_input_paths(root, issues)
            guard_pack_output_paths(root)
            report = build_report(root, issues)
        except Refusal:
            remove_stale_report(root, rel)
            raise
        write_text_atomic(root, rel, report)
        print("Wrote build/ship-status.md")
        return 0
    except Refusal as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except SystemExit:
        raise
    except Exception as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
