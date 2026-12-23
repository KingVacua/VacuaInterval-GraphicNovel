#!/usr/bin/env python3
"""Run the real ship steps for one issue or every issue in one go/no-go line.

Usage:
  python scripts/publish_check.py issue-01
  python scripts/publish_check.py
  python scripts/publish_check.py --help

The check runs the real ship steps in order: issue ready, print order and
spreads, PDF build and PDF check, print handoff, EPUB build, EPUB access and
reader build. It prints one line per step with PASS or FAIL and one plain
reason on failure, then one final line:

  PUBLISH: issue-01 ready to ship (print pack, EPUB, reader)
  PUBLISH: issue-01 not ready: <first missing thing>

With no issue name it checks every issue folder that has a script.md. An
empty repo prints:

  PUBLISH: nothing to ship (0 issues, 0 folders written)

It exits 0 only when every step passes for every checked issue. It makes no
network calls and changes no workflow.
"""
import contextlib
import importlib.util
import io
import itertools
import os
import re
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_pdf  # noqa: E402
import panel_spec  # noqa: E402
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402

STEP_ISSUE_READY = "issue ready"
STEP_PRINT_SPREADS = "print order and spreads"
STEP_PDF = "PDF build and PDF check"
STEP_HANDOFF = "print handoff"
STEP_EPUB_BUILD = "EPUB build"
STEP_EPUB_ACCESS = "EPUB access"
STEP_READER = "reader build"
STEPS = (
    STEP_ISSUE_READY,
    STEP_PRINT_SPREADS,
    STEP_PDF,
    STEP_HANDOFF,
    STEP_EPUB_BUILD,
    STEP_EPUB_ACCESS,
    STEP_READER,
)
STEP_TIMEOUT = 180.0
STEP_TIMEOUT_ENV = "PUBLISH_STEP_TIMEOUT"
MAX_REASON_CHARS = 400
MAX_ARG_CHARS = 4096
_CHILD_SEQUENCE = itertools.count()


class PublishError(Exception):
    """One plain refusal line naming the problem."""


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


def configured_timeout(env=None):
    source = os.environ if env is None else env
    raw = source.get(STEP_TIMEOUT_ENV, "").strip()
    if not raw:
        return float(STEP_TIMEOUT)
    try:
        value = float(raw)
    except ValueError:
        raise PublishError(
            f"{STEP_TIMEOUT_ENV}: must be a positive number of seconds"
        ) from None
    if not (0 < value <= 3600):
        raise PublishError(
            f"{STEP_TIMEOUT_ENV}: must be a positive number of seconds"
        )
    return value


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True, "issue": None}
    issue = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise PublishError("--issue needs an issue name")
            index += 1
            value = argv[index]
        elif arg.startswith("--issue="):
            value = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            raise PublishError(f"unknown option '{short_arg(arg)}'")
        else:
            value = arg
        if issue is not None:
            raise PublishError("give an issue name only once")
        issue = value
        index += 1
    return {"help": False, "issue": issue}


def print_usage():
    print(
        "Usage: python scripts/publish_check.py [issue]\n"
        "\n"
        "Run the real ship steps for one issue, or for every issue folder\n"
        "under script/ that has a script.md. Print one line per step and a\n"
        "final PUBLISH line. An empty repo prints\n"
        "'PUBLISH: nothing to ship (0 issues, 0 folders written)'.\n"
        "  issue  issue name such as issue-01 (optional)\n"
    )


def normalize_issue(raw):
    try:
        return build_pdf.normalize_issue(raw)
    except build_pdf.PdfBuildError as exc:
        raise PublishError(str(exc)) from None


def issue_sort_key(name):
    match = re.fullmatch(r"issue-(\d+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def _check_script_dir(root):
    rel = Path("script")
    if panel_spec.has_symlink_component(root, rel):
        raise PublishError(
            "script: path is a symlink; refusing to read outside the repo"
        )
    path = root / rel
    if not path.exists():
        return None
    if not path.is_dir():
        raise PublishError("script/: not a folder")
    return path


def _unknown_issue(issue):
    return PublishError(
        f"unknown issue '{issue}': script/{issue}/script.md is not found"
    )


def discover_issue_names(root):
    script_dir = _check_script_dir(root)
    if script_dir is None:
        return []
    try:
        entries = sorted(script_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise PublishError(
            f"script/: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    issues = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            raise PublishError(
                f"script/{entry.name}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not entry.is_dir():
            if entry.name.startswith("issue-"):
                raise PublishError(f"script/{entry.name}: not a folder")
            continue
        script_rel = Path("script") / entry.name / "script.md"
        if panel_spec.has_symlink_component(root, script_rel):
            raise PublishError(
                f"{script_rel.as_posix()}: path is a symlink; refusing to "
                "read outside the repo"
            )
        if (root / script_rel).is_file():
            issues.append(entry.name)
    return sorted(issues, key=issue_sort_key)


def select_issues(root, raw_issue):
    """Return issue names to check, or refuse one bad input plainly."""
    if raw_issue is None:
        return discover_issue_names(root)
    issue = normalize_issue(raw_issue)
    script_dir = _check_script_dir(root)
    if script_dir is None:
        raise _unknown_issue(issue)
    issue_rel = Path("script") / issue
    if panel_spec.has_symlink_component(root, issue_rel):
        raise PublishError(
            f"{issue_rel.as_posix()}: path is a symlink; refusing to read "
            "outside the repo"
        )
    issue_path = root / issue_rel
    if not issue_path.exists():
        raise _unknown_issue(issue)
    if not issue_path.is_dir():
        raise PublishError(f"{issue_rel.as_posix()}: not a folder")
    script_rel = issue_rel / "script.md"
    if panel_spec.has_symlink_component(root, script_rel):
        raise PublishError(
            f"{script_rel.as_posix()}: path is a symlink; refusing to read "
            "outside the repo"
        )
    if not (root / script_rel).is_file():
        raise _unknown_issue(issue)
    return [issue]


def validate_input_guards(root, issue):
    rels = (
        Path("script"),
        Path("script") / issue,
        Path("script") / issue / "script.md",
        Path("pages"),
        Path("pages") / issue,
    )
    for rel in rels:
        if panel_spec.has_symlink_component(root, rel):
            raise PublishError(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )


def validate_build_guard(root):
    rel = Path("build")
    if panel_spec.has_symlink_component(root, rel):
        raise PublishError(
            "cannot write build/: path is a symlink; refusing to write "
            "through it"
        )
    path = root / rel
    if path.exists():
        if not path.is_dir():
            raise PublishError("cannot write build/: parent path is not a folder")
        if (path.stat().st_mode & 0o222) == 0:
            raise PublishError("cannot write build/: folder is read-only")
        return
    try:
        mode = root.stat().st_mode
    except OSError:
        mode = 0
    if (mode & 0o222) == 0:
        raise PublishError("cannot write build/: folder is read-only")


PACK_DIR_REL = Path("build") / "publish"


def _check_output_folder(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise PublishError(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise PublishError(f"cannot write {shown}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_dir():
            raise PublishError(f"cannot write {shown}: path is not a folder")
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise PublishError(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise PublishError(f"cannot write {shown}: folder is read-only")
        return
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            raise PublishError(
                f"cannot write {shown}: parent path is not a folder"
            )
        try:
            mode = parent.stat().st_mode
        except OSError as exc:
            raise PublishError(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise PublishError(f"cannot write {shown}: folder is read-only")


def _check_output_file(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise PublishError(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise PublishError(f"cannot write {shown}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_file():
            raise PublishError(
                f"cannot write {shown}: path is not a regular file"
            )
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise PublishError(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise PublishError(f"cannot write {shown}: file is read-only")
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            raise PublishError(
                f"cannot write {shown}: parent path is not a folder"
            )
        try:
            mode = parent.stat().st_mode
        except OSError as exc:
            raise PublishError(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise PublishError(f"cannot write {shown}: folder is read-only")


def validate_step_output_guards(root, issue):
    """Refuse symlinked, read-only or wrong output paths before any step."""
    folders = (
        Path("build") / "spec",
        Path("build") / "pdf",
        Path("build") / "handoff",
        Path("build") / "handoff" / issue,
    )
    files = (
        Path("build") / "spec" / f"{issue}.md",
        Path("build") / "spec" / f"{issue}.json",
        Path("build") / "pdf" / f"{issue}.pdf",
        Path("build") / "unacceptable.epub",
        Path("build") / "reader.html",
    )
    for rel in folders:
        _check_output_folder(root, rel)
    for rel in files:
        _check_output_file(root, rel)
    handoff_rel = Path("build") / "handoff" / issue
    handoff_path = root / handoff_rel
    if handoff_path.exists() and handoff_path.is_dir():
        if panel_spec.is_unreadable_dir(handoff_path):
            raise PublishError(
                f"cannot write {handoff_rel.as_posix()}: cannot read "
                "folder: permission denied"
            )
        try:
            children = sorted(handoff_path.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise PublishError(
                f"cannot write {handoff_rel.as_posix()}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for child in children:
            child_rel = handoff_rel / child.name
            child_shown = child_rel.as_posix()
            if child.is_symlink() or panel_spec.has_symlink_component(
                root, child_rel
            ):
                raise PublishError(
                    f"cannot write {child_shown}: path is a symlink; "
                    "refusing to write through it"
                )
            if child.is_dir():
                if (child.stat().st_mode & 0o222) == 0:
                    raise PublishError(
                        f"cannot write {child_shown}: folder is read-only"
                    )
                raise PublishError(
                    f"cannot write {child_shown}: not a regular file"
                )
            if not child.is_file():
                raise PublishError(
                    f"cannot write {child_shown}: not a regular file"
                )
            if (child.stat().st_mode & 0o222) == 0:
                raise PublishError(
                    f"cannot write {child_shown}: file is read-only"
                )
    target_rel = PACK_DIR_REL / issue
    shown = target_rel.as_posix()
    if panel_spec.has_symlink_component(root, PACK_DIR_REL):
        raise PublishError(
            f"cannot write {shown}: build/publish: path is a symlink; "
            "refusing to write through it"
        )
    pub_path = root / PACK_DIR_REL
    if pub_path.exists():
        if not pub_path.is_dir():
            raise PublishError(
                f"cannot write {shown}: parent path is not a folder"
            )
        if (pub_path.stat().st_mode & 0o222) == 0:
            raise PublishError(f"cannot write {shown}: folder is read-only")
        if panel_spec.is_unreadable_dir(pub_path):
            raise PublishError(
                f"cannot write {shown}: cannot read folder: permission denied"
            )
    if panel_spec.has_symlink_component(root, target_rel):
        raise PublishError(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    target = root / target_rel
    if target.exists():
        if not target.is_dir():
            raise PublishError(f"cannot write {shown}: path is not a folder")
        if (target.stat().st_mode & 0o222) == 0:
            raise PublishError(f"cannot write {shown}: folder is read-only")
        if panel_spec.is_unreadable_dir(target):
            raise PublishError(
                f"cannot write {shown}: cannot read folder: permission denied"
            )
        try:
            children = sorted(target.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise PublishError(
                f"cannot write {shown}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for child in children:
            child_rel = target_rel / child.name
            child_shown = child_rel.as_posix()
            if child.is_symlink() or panel_spec.has_symlink_component(
                root, child_rel
            ):
                raise PublishError(
                    f"cannot write {child_shown}: path is a symlink; "
                    "refusing to write through it"
                )
            if child.is_dir():
                if (child.stat().st_mode & 0o222) == 0:
                    raise PublishError(
                        f"cannot write {child_shown}: folder is read-only"
                    )
            elif child.is_file():
                if (child.stat().st_mode & 0o222) == 0:
                    raise PublishError(
                        f"cannot write {child_shown}: file is read-only"
                    )
            else:
                raise PublishError(
                    f"cannot write {child_shown}: not a regular file"
                )


def cleanup_stale_publish_temps(root, issues):
    """Remove temp folders left in build/publish by an earlier run."""
    if not issues or panel_spec.has_symlink_component(root, PACK_DIR_REL):
        return
    parent = root / PACK_DIR_REL
    if not parent.exists() or not parent.is_dir():
        return
    if panel_spec.is_unreadable_dir(parent):
        raise PublishError(
            "cannot clean stale temp build/publish: cannot read folder: "
            "permission denied"
        )
    try:
        entries = sorted(parent.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise PublishError(
            "cannot clean stale temp build/publish: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    for path in entries:
        name = path.name
        if not name.endswith(".tmp"):
            continue
        if not any(name.startswith(f".{issue}.") for issue in issues):
            continue
        rel = PACK_DIR_REL / name
        try:
            if path.is_symlink() or not path.is_dir():
                path.unlink()
            else:
                shutil.rmtree(path)
        except OSError as exc:
            raise PublishError(
                f"cannot clean stale temp {rel.as_posix()}: "
                f"{exc.strerror or 'cannot remove'}"
            ) from None
        if path.exists() or path.is_symlink():
            raise PublishError(
                f"cannot clean stale temp {rel.as_posix()}: still present"
            )


def _purge_other_script_modules(root):
    scripts_dir = (root / "scripts").resolve()
    if not scripts_dir.is_dir():
        return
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


def run_script(root, script_rel, args=(), timeout=None):
    """Run one real ship script in-process under a real time limit."""
    label = Path(script_rel).as_posix()
    script = root / Path(script_rel)
    if not script.is_file():
        return 1, f"Error: {label} is missing\n"
    if timeout is None:
        timeout = configured_timeout()
    message = f"Error: {label} timed out after {timeout:g} seconds"
    _purge_other_script_modules(root)
    module_key = f"_publish_check_child_{next(_CHILD_SEQUENCE)}"
    out = io.StringIO()
    err = io.StringIO()
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_dont_write = sys.dont_write_bytecode
    scripts_dir = (root / "scripts").resolve()
    limit = None
    unavailable = None
    code = 0
    try:
        os.chdir(str(root))
        sys.argv = [str(script), *args]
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
                    except Exception as exc:
                        err.write(
                            f"Error: {label} failed: {exc.__class__.__name__}\n"
                        )
                        code = 1
        except TimeoutUnavailable as exc:
            unavailable = str(exc)
    except OSError as exc:
        reason = plain_text(exc.strerror or "cannot run")
        return 1, f"Error: {label} could not run: {reason}\n"
    finally:
        sys.argv = old_argv
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_dont_write
        try:
            os.chdir(old_cwd)
        except OSError:
            pass
    if unavailable is not None:
        return 1, f"Error: {label} could not enforce time limit: {unavailable}\n"
    if limit is not None and limit.expired:
        return 124, message + "\n"
    raw = out.getvalue() + ("\n" + err.getvalue() if err.getvalue() else "")
    return code, raw


def clean_lines(text, root):
    cleaned = str(text)
    try:
        absolute = str(Path(root).resolve())
        if absolute != ".":
            cleaned = cleaned.replace(absolute, ".")
    except OSError:
        pass
    lines = []
    for raw in cleaned.splitlines():
        line = plain_text(raw)
        if not line:
            continue
        if len(line) > 1000:
            line = line[:1000] + " ..."
        lines.append(line)
    return lines


def step_reason(lines):
    for line in lines:
        if line.startswith("Error:"):
            reason = line[len("Error:") :].strip()
            return reason or "step failed"
    for line in lines:
        if line.startswith("FAIL:"):
            reason = line[len("FAIL:") :].strip()
            return reason or "step failed"
    for line in lines:
        if line.startswith("FAIL "):
            return line.strip()
    for line in lines:
        if not line.startswith("ok (") and not line.startswith("Built "):
            return line
    return "step failed"


def issue_ready_reasons(lines):
    blockers = []
    for line in lines:
        if line.startswith("Result:"):
            continue
        if ": not ready:" in line or ": unknown:" in line:
            if line not in blockers:
                blockers.append(line)
    if blockers:
        return blockers
    for line in lines:
        if line.startswith("Result:"):
            return [line]
    return [step_reason(lines)]


def _truncate_reason(reason):
    text = plain_text(reason) or "step failed"
    if len(text) > MAX_REASON_CHARS:
        text = text[:MAX_REASON_CHARS] + " ..."
    return text


def _ok_line(lines, ending, contains=None):
    for line in lines:
        if line.startswith("ok (") and line.endswith(ending):
            if contains is None or contains in line:
                return True
    return False


def step_issue_ready(root, issue, timeout):
    code, text = run_script(
        root, "scripts/issue_ready.py", ["--issue", issue], timeout
    )
    lines = clean_lines(text, root)
    if code == 0 and "Result: ready" in lines:
        return True, ""
    return False, issue_ready_reasons(lines)


def step_print_spreads(root, issue, timeout):
    code, text = run_script(root, "scripts/page_plan_check.py", [], timeout)
    lines = clean_lines(text, root)
    if code != 0 or not _ok_line(lines, "panels checked)"):
        return False, step_reason(lines)
    code, text = run_script(root, "scripts/spread_check.py", [], timeout)
    lines = clean_lines(text, root)
    if code != 0 or not _ok_line(lines, "filler pages)"):
        return False, step_reason(lines)
    return True, ""


def step_pdf(root, issue, timeout):
    code, text = run_script(
        root, "scripts/build_pdf.py", ["--issue", issue], timeout
    )
    lines = clean_lines(text, root)
    if code != 0 or not _ok_line(lines, "pages written)"):
        return False, step_reason(lines)
    code, text = run_script(
        root, "scripts/pdf_check.py", ["--issue", issue], timeout
    )
    lines = clean_lines(text, root)
    if code != 0 or not _ok_line(lines, "0 problems)"):
        return False, step_reason(lines)
    return True, ""


def step_handoff(root, issue, timeout):
    code, text = run_script(
        root, "scripts/print_handoff.py", ["--issue", issue], timeout
    )
    lines = clean_lines(text, root)
    if code != 0 or not _ok_line(lines, "folders written)"):
        return False, step_reason(lines)
    code, text = run_script(
        root, "scripts/handoff_check.py", ["--issue", issue], timeout
    )
    lines = clean_lines(text, root)
    if code != 0 or not _ok_line(lines, "0 problems)"):
        return False, step_reason(lines)
    return True, ""


def step_epub_build(root, issue, timeout):
    code, text = run_script(root, "scripts/build_epub.py", [], timeout)
    lines = clean_lines(text, root)
    epub_path = root / "build" / "unacceptable.epub"
    built = any(line.startswith("Built build/unacceptable.epub:") for line in lines)
    if code != 0 or not built or not epub_path.is_file():
        return False, step_reason(lines)
    return True, ""


def step_epub_access(root, issue, timeout):
    code, text = run_script(
        root,
        "scripts/epub_access_check.py",
        ["build/unacceptable.epub"],
        timeout,
    )
    lines = clean_lines(text, root)
    if code != 0 or not _ok_line(lines, "chapters checked)"):
        return False, step_reason(lines)
    return True, ""


def step_reader(root, issue, timeout):
    code, text = run_script(root, "scripts/build_reader.py", [], timeout)
    lines = clean_lines(text, root)
    reader_path = root / "build" / "reader.html"
    built = any(line.startswith("Built build/reader.html:") for line in lines)
    if code != 0 or not built or not reader_path.is_file():
        return False, step_reason(lines)
    return True, ""


STEP_RUNNERS = {
    STEP_ISSUE_READY: step_issue_ready,
    STEP_PRINT_SPREADS: step_print_spreads,
    STEP_PDF: step_pdf,
    STEP_HANDOFF: step_handoff,
    STEP_EPUB_BUILD: step_epub_build,
    STEP_EPUB_ACCESS: step_epub_access,
    STEP_READER: step_reader,
}


def check_issue(root, issue, timeout=None):
    """Run every ship step and collect every blocker; return results."""
    if timeout is None:
        timeout = configured_timeout()
    results = []
    first_reason = ""
    for step in STEPS:
        try:
            ok, value = STEP_RUNNERS[step](root, issue, timeout)
        except PublishError as exc:
            ok, value = False, [str(exc)]
        except Exception as exc:  # never show a traceback
            ok, value = False, [f"{step} failed: {exc.__class__.__name__}"]
        if ok:
            results.append((step, True, []))
            continue
        raw_reasons = value if isinstance(value, list) else [value]
        clean_reasons = []
        for reason in raw_reasons:
            text = _truncate_reason(reason) if str(reason).strip() else ""
            if text and text not in clean_reasons:
                clean_reasons.append(text)
        if not clean_reasons:
            clean_reasons = ["step failed"]
        results.append((step, False, clean_reasons))
        if not first_reason:
            first_reason = clean_reasons[0]
    return results, not first_reason, first_reason


def print_results(issue, results, multi=False):
    prefix = f"{issue} " if multi else ""
    for step, ok, reasons in results:
        if ok:
            print(f"{prefix}{step}: PASS")
        else:
            if isinstance(reasons, str):
                reasons = [reasons]
            for reason in reasons:
                print(f"{prefix}{step}: FAIL: {reason}")


def final_line(issue, ok, reason=""):
    if ok:
        return f"PUBLISH: {issue} ready to ship (print pack, EPUB, reader)"
    return f"PUBLISH: {issue} not ready: {reason}"


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args["help"]:
            print_usage()
            return 0
        root = Path(".")
        issues = select_issues(root, args["issue"])
        if not issues:
            print("PUBLISH: nothing to ship (0 issues, 0 folders written)")
            return 0
        timeout = configured_timeout()
        for issue in issues:
            validate_input_guards(root, issue)
        validate_build_guard(root)
        for issue in issues:
            validate_step_output_guards(root, issue)
        cleanup_stale_publish_temps(root, issues)
        multi = len(issues) > 1
        any_failed = False
        for issue in issues:
            results, ok, reason = check_issue(root, issue, timeout)
            print_results(issue, results, multi)
            print(final_line(issue, ok, reason))
            if not ok:
                any_failed = True
        return 1 if any_failed else 0
    except PublishError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except OSError as exc:
        print(
            "Error: "
            + plain_text(exc.strerror or str(exc) or "publish check failed")
        )
        return 1
    except Exception as exc:
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
