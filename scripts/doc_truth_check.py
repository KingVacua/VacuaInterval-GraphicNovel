#!/usr/bin/env python3
"""Check that the repo's docs and workflow comments match the repo.

It reads the repo's Markdown docs and workflow comment lines, then checks each
claim it can verify:

- a named script or file exists;
- a named command runs with --help and exits 0;
- a stated test count matches tests/ within TEST_COUNT_TOLERANCE (2 tests);
- a stated check count matches the check list the repo runs;
- a stated workflow file exists in .github/workflows/;
- the check table in docs/CROSS-CHECK.md matches scripts/check_all.py.

Every failure names the doc, the line and what is true now.
Exit 1 if any claim is false.
"""
import argparse
import ast
import importlib.util
import io
import itertools
import os
import re
import shlex
import signal
import stat
import sys
import threading
import traceback
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from panel_spec import (  # noqa: E402
    MAX_ARG_CHARS,
    has_symlink_component,
    is_unreadable_dir,
    safe_read_text,
)
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402

TEST_COUNT_TOLERANCE = 2
MAX_LINE_LENGTH = 2000
COMMAND_TIMEOUT = 30
MAX_COMMAND_OUTPUT = 1_000_000
CHECKS_DOC_REL = "docs/CROSS-CHECK.md"

FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])"
    r"((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\."
    r"(?:py|md|json|ya?ml|sh|txt))"
    r"(?![A-Za-z0-9_/-])",
    re.I,
)
INLINE_CODE_RE = re.compile(r"`([^`]+)`")
TEST_COUNT_RES = (
    re.compile(r"\b(\d+)\s+tests?\b", re.I),
    re.compile(r"\btests?\s*[:=]\s*(\d+)\b", re.I),
)
CHECK_COUNT_RE = re.compile(r"\b(?:all\s+)?(\d+)\s+checks?\b", re.I)
PYTHON_COMMAND_RE = re.compile(r"^python3?\s+")
EXAMPLE_PREFIXES = (
    "script/issue-",
    "panels/issue-",
    "lettering/issue-",
    "issues/issue-",
    "art/issue-",
    "build/",
    "characters/<",
    "factions/<",
)
PLACEHOLDER_RE = re.compile(
    r"(?:<|>|\*|\.\.\.|\{|\}|\$|NN|XX|YYYY|CHR-NNN|run_id)"
)


def _has_control(value):
    return any(
        ord(char) < 32
        or ord(char) == 127
        or 0x80 <= ord(char) <= 0x9F
        or 0xD800 <= ord(char) <= 0xDFFF
        for char in value
    )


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


def short_arg(raw):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > 80:
        text = text[:80] + "..."
    return text


def shown_arg(raw):
    raw = str(raw)
    text = short_arg(raw)
    if text.startswith("-"):
        if "=" in text:
            flag, value = text.split("=", 1)
            if "/" in value or "\\" in value:
                return flag + "=<path>"
        return text
    if "/" in raw or "\\" in raw:
        name = Path(text).name
        return short_arg(name) if name else "<path>"
    return text


def shown_root(raw):
    raw = str(raw)
    text = short_arg(raw)
    try:
        path = Path(raw)
        if path.is_absolute() or ".." in path.parts:
            name = path.name
            return short_arg(name) if name else "<path>"
    except (ValueError, OSError):
        return text
    return text


def text_input_problem(rel, text):
    for line_no, raw_line in enumerate(text.split("\n"), start=1):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        if any(
            (ord(char) < 32 and char != "\t")
            or ord(char) == 127
            or 0x80 <= ord(char) <= 0x9F
            or 0xD800 <= ord(char) <= 0xDFFF
            for char in line
        ):
            return f"{rel}: line {line_no}: contains control characters"
        if len(line) > MAX_LINE_LENGTH:
            return (
                f"{rel}: line {line_no}: line is too long "
                f"({len(line)} characters; max {MAX_LINE_LENGTH})"
            )
    return None


def token_leaves_repo(token):
    normalized = token.replace("\\", "/")
    if normalized.startswith("/"):
        return True
    return any(part == ".." for part in normalized.split("/"))


def ignored(rel):
    for part in rel.parts:
        if part in ("__pycache__", "build"):
            return True
        if part.startswith(".") and part != ".github":
            return True
    return False


def doc_sources(root):
    """Return Markdown docs, YAML comments, input errors and skip notes."""
    sources = []
    input_errors = []
    notes = []
    markdown = []
    workflows = []
    github_root = root / ".github"
    wiki_root = github_root / "workflows"

    def lexists(path):
        try:
            return os.path.lexists(path)
        except OSError:
            return False

    if not lexists(github_root):
        notes.append(
            "Skipped: .github/workflows: folder is missing; "
            "workflow comments skipped"
        )
    elif github_root.is_symlink() or has_symlink_component(
        root, Path(".github")
    ):
        input_errors.append(
            ".github: path is a symlink; "
            "refusing to read outside the repository"
        )
    elif not github_root.is_dir():
        input_errors.append(".github: not a folder")
    elif is_unreadable_dir(github_root):
        input_errors.append(".github: cannot read folder: permission denied")
    elif not lexists(wiki_root):
        notes.append(
            "Skipped: .github/workflows: folder is missing; "
            "workflow comments skipped"
        )
    elif wiki_root.is_symlink() or has_symlink_component(
        root, Path(".github/workflows")
    ):
        input_errors.append(
            ".github/workflows: path is a symlink; "
            "refusing to read outside the repository"
        )
    elif not wiki_root.is_dir():
        input_errors.append(".github/workflows: not a folder")
    elif is_unreadable_dir(wiki_root):
        input_errors.append(
            ".github/workflows: cannot read folder: permission denied"
        )

    def walk_error(exc):
        try:
            rel = Path(exc.filename).relative_to(root).as_posix()
        except (TypeError, ValueError, OSError):
            rel = "."
        input_errors.append(
            f"{rel}: cannot read folder: "
            f"{exc.strerror or 'permission denied'}"
        )

    try:
        for dirpath, dirnames, filenames in os.walk(
            root,
            topdown=True,
            followlinks=False,
            onerror=walk_error,
        ):
            current = Path(dirpath)
            rel_dir = current.relative_to(root)
            keep = []
            for name in sorted(dirnames):
                child = current / name
                rel_path = rel_dir / name
                rel = rel_path.as_posix()
                if ignored(rel_path):
                    continue
                if child.is_symlink():
                    input_errors.append(
                        f"{rel}: path is a symlink; "
                        "refusing to read outside the repository"
                    )
                    continue
                if is_unreadable_dir(child):
                    input_errors.append(
                        f"{rel}: cannot read folder: permission denied"
                    )
                    continue
                if name.lower().endswith(".md"):
                    input_errors.append(f"{rel}: not a regular file")
                    continue
                if rel_path.parts[:2] == (".github", "workflows") and name.lower().endswith(
                    (".yml", ".yaml")
                ):
                    input_errors.append(f"{rel}: not a regular file")
                    continue
                keep.append(name)
            dirnames[:] = keep
            if rel_dir.parts and rel_dir.parts[0] in (
                "__pycache__",
                "build",
            ):
                continue
            for name in sorted(filenames):
                rel_path = rel_dir / name
                if ignored(rel_path):
                    continue
                child = current / name
                rel_posix = rel_path.as_posix()
                is_md = name.lower().endswith(".md")
                in_workflows = rel_dir.parts[:2] == (".github", "workflows")
                is_yml = in_workflows and name.lower().endswith((".yml", ".yaml"))
                if not (is_md or is_yml):
                    continue
                if child.is_symlink():
                    input_errors.append(
                        f"{rel_posix}: path is a symlink; "
                        "refusing to read outside the repository"
                    )
                    continue
                text, error = safe_read_text(root, rel_path)
                if error:
                    input_errors.append(error)
                    continue
                problem = text_input_problem(rel_posix, text)
                if problem:
                    input_errors.append(problem)
                    continue
                if is_md:
                    markdown.append((rel_posix, text))
                else:
                    workflows.append((rel_posix, text))
    except OSError as exc:
        input_errors.append(
            f"cannot scan repository: {exc.strerror or 'cannot read'}"
        )
    markdown.sort(key=lambda item: item[0])
    workflows.sort(key=lambda item: item[0])
    for rel_posix, text in markdown:
        sources.append((rel_posix, text))
    for rel_posix, text in workflows:
        lines = text.splitlines()
        kept = []
        for number, line in enumerate(lines, start=1):
            if line.strip().startswith("#"):
                kept.append(line)
            else:
                kept.append("")
        sources.append((rel_posix, "\n".join(kept)))
    return sources, sorted(set(input_errors)), sorted(set(notes))


def placeholder(token):
    if PLACEHOLDER_RE.search(token):
        return True
    if token.startswith(EXAMPLE_PREFIXES):
        return True
    return False


def actual_test_count(root, input_errors):
    tests_dir = root / "tests"
    tests_rel = Path("tests")
    if has_symlink_component(root, tests_rel):
        input_errors.append(
            "tests: path is a symlink; refusing to read outside the repository"
        )
        return 0
    if not tests_dir.exists():
        input_errors.append("tests/: folder is missing")
        return 0
    if not tests_dir.is_dir():
        input_errors.append("tests/: not a folder")
        return 0
    if is_unreadable_dir(tests_dir):
        input_errors.append("tests/: cannot read folder: permission denied")
        return 0

    def walk_error(exc):
        try:
            rel = Path(exc.filename).relative_to(root).as_posix()
        except (TypeError, ValueError, OSError):
            rel = "tests"
        input_errors.append(
            f"{rel}: cannot read folder: "
            f"{exc.strerror or 'permission denied'}"
        )

    count = 0
    try:
        for dirpath, dirnames, filenames in os.walk(
            tests_dir,
            topdown=True,
            followlinks=False,
            onerror=walk_error,
        ):
            current = Path(dirpath)
            rel_dir = current.relative_to(root)
            keep = []
            for name in sorted(dirnames):
                child = current / name
                rel_path = rel_dir / name
                rel = rel_path.as_posix()
                if child.is_symlink():
                    input_errors.append(
                        f"{rel}: path is a symlink; "
                        "refusing to read outside the repository"
                    )
                    continue
                if is_unreadable_dir(child):
                    input_errors.append(
                        f"{rel}: cannot read folder: permission denied"
                    )
                    continue
                if name.startswith("test") and name.endswith(".py"):
                    input_errors.append(f"{rel}: not a regular file")
                    continue
                keep.append(name)
            dirnames[:] = keep
            for name in sorted(filenames):
                if not (name.startswith("test") and name.endswith(".py")):
                    continue
                path = current / name
                rel = path.relative_to(root)
                shown = rel.as_posix()
                if has_symlink_component(root, rel):
                    input_errors.append(
                        f"{shown}: path is a symlink; "
                        "refusing to read outside the repository"
                    )
                    continue
                if not path.is_file():
                    input_errors.append(f"{shown}: not a regular file")
                    continue
                text, error = safe_read_text(root, rel)
                if error:
                    input_errors.append(error)
                    continue
                try:
                    tree = ast.parse(text, filename=shown)
                except SyntaxError as exc:
                    message = (exc.msg or "invalid syntax").splitlines()[0]
                    input_errors.append(
                        f"{shown}: invalid Python syntax: {message} "
                        f"(line {exc.lineno})"
                    )
                    continue
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if node.name.startswith("test"):
                            count += 1
    except OSError as exc:
        input_errors.append(
            f"tests/: cannot read folder: {exc.strerror or 'cannot read'}"
        )
    return count


def clean_text(text, root):
    if len(text) > MAX_COMMAND_OUTPUT:
        return None
    if any(
        (ord(char) < 32 and char not in "\n\r\t")
        or ord(char) == 127
        or 0x80 <= ord(char) <= 0x9F
        or 0xD800 <= ord(char) <= 0xDFFF
        for char in text
    ):
        return None
    return text.replace(str(root), ".")


def check_all_problem(root):
    rel = Path("scripts/check_all.py")
    shown = rel.as_posix()
    if has_symlink_component(root, rel):
        return (
            f"{shown}: path is a symlink; "
            "refusing to read outside the repository"
        )
    path = root / rel
    if not path.exists():
        return f"{shown}: is missing"
    if not path.is_file():
        return f"{shown}: not a regular file"
    text, error = safe_read_text(root, rel)
    if error:
        return error
    try:
        ast.parse(text, filename=shown)
    except SyntaxError as exc:
        message = (exc.msg or "invalid syntax").splitlines()[0]
        return (
            f"{shown}: invalid syntax: {message} (line {exc.lineno})"
        )
    return None


def actual_check_names(root):
    problem = check_all_problem(root)
    if problem:
        return None, problem
    check_all = root / "scripts" / "check_all.py"
    if not check_all.is_file():
        return None, None
    try:
        spec = importlib.util.spec_from_file_location(
            "doc_truth_check_all", str(check_all)
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if hasattr(module, "build_checks"):
            old = os.getcwd()
            try:
                os.chdir(root)
                checks = module.build_checks()
            finally:
                os.chdir(old)
        else:
            return None, (
                "scripts/check_all.py: has no build_checks"
            )
        try:
            items = list(checks)
        except TypeError:
            return None, (
                "scripts/check_all.py: cannot load checks: "
                "build_checks did not return a list"
            )
        names = []
        seen = set()
        for item in items:
            if not (isinstance(item, tuple) and len(item) == 2):
                return None, (
                    "scripts/check_all.py: cannot load checks: "
                    "each check must be a (name, command) pair"
                )
            name, command = item
            if (
                not isinstance(name, str)
                or not name.strip()
                or _has_control(name)
            ):
                return None, (
                    "scripts/check_all.py: cannot load checks: "
                    "check names must be plain text"
                )
            if not isinstance(command, (list, tuple)) or not all(
                isinstance(part, str) for part in command
            ):
                return None, (
                    "scripts/check_all.py: cannot load checks: "
                    f"command for '{name}' must be a list of text parts"
                )
            if name in seen:
                return None, (
                    "scripts/check_all.py: cannot load checks: "
                    f"duplicate check name '{name}'"
                )
            seen.add(name)
            names.append(name)
        if not names:
            return None, (
                "scripts/check_all.py: cannot load checks: "
                "build_checks returned no checks"
            )
        return names, None
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            raise
        reason = " ".join(str(exc).splitlines())
        reason = reason.replace(str(root), ".")
        return None, (
            f"scripts/check_all.py: cannot load checks: "
            f"{exc.__class__.__name__}: {reason}"
        )
    return None, None


def actual_check_count(root):
    names, _problem = actual_check_names(root)
    if names is not None:
        return len(names), "scripts/check_all.py"
    ci_rel = Path(".github/workflows/ci.yml")
    text, error = safe_read_text(root, ci_rel)
    if error:
        return 0, "this repo"
    found = set(
        re.findall(r"scripts/[A-Za-z0-9_./-]+_check\.py", text)
    )
    return len(found), ".github/workflows/ci.yml"


def check_table_problems(root, expected, load_problem, table_text=None):
    if load_problem:
        return []
    if table_text is None:
        doc_rel = Path(CHECKS_DOC_REL)
        if has_symlink_component(root, doc_rel):
            return []
        table_text, error = safe_read_text(root, doc_rel)
        if error:
            return []
    if not table_text:
        return []
    if expected is None:
        return [
            f"{CHECKS_DOC_REL}: cannot check its table now: "
            "scripts/check_all.py is missing or has no build_checks"
        ]
    text = table_text
    rows = []
    header_line = None
    in_table = False
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if not cells:
                continue
            first = cells[0].strip("`").strip()
            if first.lower() == "check" and len(cells) >= 2:
                in_table = True
                header_line = line_no
                rows = []
                continue
            if not in_table:
                continue
            if all(cell and set(cell) <= set("-: ") for cell in cells):
                continue
            name = cells[0].strip("`").strip()
            detail = cells[1].strip() if len(cells) > 1 else ""
            rows.append((name, line_no, detail))
        elif in_table:
            break

    if header_line is None:
        return [
            f"{CHECKS_DOC_REL}: needs a table with header "
            "'| Check | What break it catches |' now"
        ]
    if not rows:
        return [f"{CHECKS_DOC_REL}:{header_line}: check table has no rows now"]

    problems = []
    names = [row[0] for row in rows]
    missing = [name for name in expected if name not in names]
    extra = [name for name in names if name not in expected]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if missing:
        problems.append(
            f"{CHECKS_DOC_REL}: check table is missing check(s) that "
            f"scripts/check_all.py runs now: {', '.join(missing)}"
        )
    if extra:
        problems.append(
            f"{CHECKS_DOC_REL}: check table names check(s) that "
            f"scripts/check_all.py does not run now: {', '.join(extra)}"
        )
    if duplicates:
        problems.append(
            f"{CHECKS_DOC_REL}: check table repeats check(s) now: "
            f"{', '.join(duplicates)}"
        )
    if not missing and not extra and not duplicates and names != expected:
        for (name, line_no, _), wanted in zip(rows, expected):
            if name != wanted:
                problems.append(
                    f"{CHECKS_DOC_REL}:{line_no}: check table row '{name}' "
                    f"should be '{wanted}' to match scripts/check_all.py now"
                )
                break
    for name, line_no, detail in rows:
        if not detail:
            problems.append(
                f"{CHECKS_DOC_REL}:{line_no}: check row '{name}' needs a "
                "break description now"
            )
    return problems


def command_timeout(env=None):
    source = os.environ if env is None else env
    raw = source.get("DOC_TRUTH_COMMAND_TIMEOUT", "").strip()
    if not raw:
        return float(COMMAND_TIMEOUT)
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(
            "DOC_TRUTH_COMMAND_TIMEOUT: must be a positive number of seconds"
        ) from None
    if not (0 < value <= 3600):
        raise ValueError(
            "DOC_TRUTH_COMMAND_TIMEOUT: must be a positive number of seconds"
        )
    return value


_HELP_SEQUENCE = itertools.count()


class _OutputCapture:
    """Capture text and raw bytes printed by an in-process --help run."""

    def __init__(self):
        self.buffer = io.BytesIO()
        self.encoding = "utf-8"
        self.errors = "strict"

    def write(self, text):
        if isinstance(text, bytes):
            self.buffer.write(text)
            return len(text)
        data = str(text).encode("utf-8", errors="surrogatepass")
        self.buffer.write(data)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False

    def getvalue(self):
        return self.buffer.getvalue()


def crash_reason(text, root):
    reason = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("Traceback ", "File ", "^")):
            continue
        reason = line
    reason = reason.replace(str(root), ".")
    if "Traceback" in reason:
        reason = ""
    return reason[:300]


def run_help(root, script_rel, cache, timeout=None):
    if script_rel in cache:
        return cache[script_rel]
    rel = Path(script_rel)
    if rel.is_absolute() or ".." in rel.parts or "\\" in script_rel:
        result = (
            "bad",
            0,
            f"{script_rel}: path is outside the repository",
        )
        cache[script_rel] = result
        return result
    if has_symlink_component(root, rel):
        result = (
            "bad",
            0,
            f"{script_rel}: path is a symlink; "
            "refusing to read outside the repository",
        )
        cache[script_rel] = result
        return result
    script = root / rel
    if not script.exists():
        result = ("missing", 0, "")
        cache[script_rel] = result
        return result
    if not script.is_file():
        result = ("bad", 0, f"{script_rel}: not a regular file")
        cache[script_rel] = result
        return result
    text, error = safe_read_text(root, rel)
    if error:
        result = ("bad", 0, error)
        cache[script_rel] = result
        return result
    try:
        ast.parse(text, filename=script_rel)
    except SyntaxError as exc:
        message = (exc.msg or "invalid syntax").splitlines()[0]
        result = (
            "bad",
            0,
            f"{script_rel}: invalid syntax: {message} (line {exc.lineno})",
        )
        cache[script_rel] = result
        return result
    if timeout is None:
        timeout = command_timeout()
    message = (
        f"Error: {script_rel}: timed out on --help after {timeout:g} seconds"
    )
    stdout_capture = _OutputCapture()
    stderr_capture = _OutputCapture()
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_dont_write = sys.dont_write_bytecode
    had_timeout_env = "DOC_TRUTH_COMMAND_TIMEOUT" in os.environ
    old_timeout_env = os.environ.pop("DOC_TRUTH_COMMAND_TIMEOUT", None)
    limit = None
    unavailable = None
    returncode = 0

    def _exit_code(value):
        if value is None:
            return 0
        if isinstance(value, bool):
            return 0 if value else 1
        if isinstance(value, int):
            return value
        stderr_capture.write(f"{value}\n")
        return 1

    module_key = f"_doc_truth_help_{next(_HELP_SEQUENCE)}"
    try:
        os.chdir(str(root))
        sys.argv = [str(script), "--help"]
        sys.path.insert(0, str(script.parent.resolve()))
        sys.dont_write_bytecode = True
        sys.stdout = stdout_capture
        sys.stderr = stderr_capture
        try:
            with time_limit(timeout, message) as limit:
                try:
                    spec = importlib.util.spec_from_file_location(
                        module_key, script
                    )
                    module = importlib.util.module_from_spec(spec)
                    try:
                        spec.loader.exec_module(module)
                    except SystemExit as exc:
                        returncode = _exit_code(exc.code)
                    else:
                        if hasattr(module, "main"):
                            try:
                                value = module.main()
                            except SystemExit as exc:
                                returncode = _exit_code(exc.code)
                            else:
                                returncode = _exit_code(value)
                        else:
                            returncode = 0
                except Exception:
                    traceback.print_exc(file=sys.stderr)
                    returncode = 1
        except TimeoutUnavailable as exc:
            unavailable = str(exc)
    except OSError as exc:
        result = (
            "error",
            0,
            f"{script_rel}: could not run: {exc.strerror or 'cannot run'}",
        )
        cache[script_rel] = result
        return result
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr
        sys.argv = old_argv
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_dont_write
        if had_timeout_env:
            os.environ["DOC_TRUTH_COMMAND_TIMEOUT"] = old_timeout_env
        try:
            os.chdir(old_cwd)
        except OSError:
            pass
    if unavailable is not None:
        result = (
            "error",
            0,
            f"{script_rel}: could not enforce time limit: {unavailable}",
        )
        cache[script_rel] = result
        return result
    if limit is not None and limit.expired:
        result = ("timeout", 0, "")
        cache[script_rel] = result
        return result
    raw_out = stdout_capture.getvalue()
    raw_err = stderr_capture.getvalue()
    raw = raw_out + (b"\n" + raw_err if raw_err else b"")
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        result = (
            "garbage",
            0,
            f"{script_rel}: printed garbage output on --help",
        )
        cache[script_rel] = result
        return result
    cleaned = clean_text(decoded, root)
    if cleaned is None:
        result = (
            "garbage",
            0,
            f"{script_rel}: printed garbage output on --help",
        )
        cache[script_rel] = result
        return result
    if "Traceback (most recent call last)" in cleaned:
        reason = crash_reason(cleaned, root)
        detail = f"rule crashed: {reason}" if reason else "rule crashed"
        result = ("crash", returncode, detail)
        cache[script_rel] = result
        return result
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    detail = " ".join(lines[:1])
    if len(detail) > 300:
        detail = detail[:300] + " ..."
    if returncode != 0:
        result = ("ran", returncode, detail)
    else:
        result = ("ran", 0, detail)
    cache[script_rel] = result
    return result


def check_command(root, command, rel, line_no, problems, cache):
    try:
        parts = shlex.split(command)
    except ValueError:
        problems.append(
            f"{rel}:{line_no}: command '{command}' cannot be parsed now"
        )
        return
    if len(parts) < 2 or not parts[1].endswith(".py"):
        problems.append(
            f"{rel}:{line_no}: command '{command}' does not name a script now"
        )
        return
    script_rel = parts[1]
    while script_rel.startswith("./"):
        script_rel = script_rel[2:]
    state, code, detail = run_help(root, script_rel, cache)
    if state == "missing":
        problems.append(
            f"{rel}:{line_no}: command '{command}' names '{script_rel}', "
            "which does not exist now (missing)"
        )
    elif state == "timeout":
        problems.append(
            f"{rel}:{line_no}: command '{command}' timed out on --help now"
        )
    elif state == "garbage":
        problems.append(
            f"{rel}:{line_no}: command '{command}' printed garbage output: "
            f"{detail} now"
        )
    elif state == "crash":
        problems.append(
            f"{rel}:{line_no}: command '{command}' crashed on --help: "
            f"{detail} now"
        )
    elif state == "error":
        problems.append(
            f"{rel}:{line_no}: command '{command}' could not run: "
            f"{detail} now"
        )
    elif state == "bad":
        problems.append(
            f"{rel}:{line_no}: command '{command}' cannot run: "
            f"{detail} now"
        )
    elif code != 0:
        suffix = f" ({detail})" if detail else ""
        problems.append(
            f"{rel}:{line_no}: command '{command}' fails its harmless --help "
            f"run with exit {code}{suffix} now"
        )


def check_file(root, token, rel, line_no, problems, scan=None):
    if token_leaves_repo(token):
        problems.append(
            f"{rel}:{line_no}: names path '{token}', which is outside "
            "the repository now"
        )
        return
    if "/" in token:
        if token.startswith(".github/workflows/") or token.endswith(
            (".yml", ".yaml")
        ):
            return
        first = token.split("/", 1)[0]
        if not (root / first).is_dir():
            return
        if has_symlink_component(root, Path(token)):
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which is a symlink; "
                "refusing to read outside the repository now"
            )
            return
        path = root / token
        if not path.exists():
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which does not exist now"
            )
        elif not path.is_file():
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which is not a "
                "regular file now"
            )
        return
    lower = token.lower()
    if lower.endswith(".yml") or lower.endswith(".yaml"):
        return
    if lower.endswith(".py"):
        if scan is None:
            scan = {"py_paths": None, "py_names": {}}
        state = scan["py_names"].get(token)
        if state is None:
            if scan["py_paths"] is None:
                scan["py_paths"] = sorted(root.rglob("*.py"))
            matches = []
            symlink_match = False
            nonfile_match = False
            for path in scan["py_paths"]:
                rel_path = path.relative_to(root)
                if ".git" in rel_path.parts or path.name != token:
                    continue
                if has_symlink_component(root, rel_path):
                    symlink_match = True
                    continue
                if not path.is_file():
                    nonfile_match = True
                    continue
                matches.append(path)
            if symlink_match:
                state = "symlink"
            elif not matches and nonfile_match:
                state = "nonfile"
            elif not matches:
                state = "missing"
            else:
                state = "found"
            scan["py_names"][token] = state
        if state == "symlink":
            problems.append(
                f"{rel}:{line_no}: names script '{token}', which is a symlink; "
                "refusing to read outside the repository now"
            )
        elif state == "nonfile":
            problems.append(
                f"{rel}:{line_no}: names script '{token}', which is not a "
                "regular file now"
            )
        elif state == "missing":
            problems.append(
                f"{rel}:{line_no}: names script '{token}', which does not exist now"
            )
        return
    if lower.endswith(".json") or lower.endswith(".sh"):
        path = root / token
        if has_symlink_component(root, Path(token)):
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which is a symlink; "
                "refusing to read outside the repository now"
            )
        elif not path.exists():
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which does not exist now"
            )
        elif not path.is_file():
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which is not a "
                "regular file now"
            )
        return


def check_workflow(root, token, rel, line_no, problems):
    if token_leaves_repo(token):
        problems.append(
            f"{rel}:{line_no}: names path '{token}', which is outside "
            "the repository now"
        )
        return
    if token.startswith(".github/workflows/"):
        path = root / token
        shown = token
    elif "/" not in token and token.endswith((".yml", ".yaml")):
        path = root / ".github" / "workflows" / token
        shown = f".github/workflows/{token}"
    else:
        return
    if has_symlink_component(root, Path(shown)):
        problems.append(
            f"{rel}:{line_no}: names workflow '{token}', but {shown} "
            "is a symlink; refusing to read outside the repository now"
        )
    elif not path.exists():
        problems.append(
            f"{rel}:{line_no}: names workflow '{token}', but {shown} "
            "does not exist now"
        )
    elif not path.is_file():
        problems.append(
            f"{rel}:{line_no}: names workflow '{token}', but {shown} "
            "is not a regular file now"
        )


def iter_doc_commands(rel, text):
    """Yield (line_no, command) for each Python command claim in a doc."""
    in_fence = False
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if rel.endswith((".yml", ".yaml")):
            if not stripped:
                continue
        else:
            if stripped.startswith("```"):
                in_fence = not in_fence
                continue
            commands = []
            if in_fence:
                if PYTHON_COMMAND_RE.match(stripped):
                    commands.append(stripped)
            else:
                for match in INLINE_CODE_RE.finditer(line):
                    span = match.group(1).strip()
                    if PYTHON_COMMAND_RE.match(span):
                        commands.append(span)
            for command in commands:
                yield line_no, command
            continue
        if PYTHON_COMMAND_RE.match(stripped):
            yield line_no, stripped


def command_script(command):
    """Return the script token named by a Python command, if any."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    if len(parts) < 2 or not parts[1].endswith(".py"):
        return None
    script_rel = parts[1]
    while script_rel.startswith("./"):
        script_rel = script_rel[2:]
    return script_rel


def prefetch_help(root, sources, cache):
    """Run --help for unique scripts early, bounded to avoid a slow serial scan."""
    scripts = []
    seen = set()
    for rel, text in sources:
        for _line_no, command in iter_doc_commands(rel, text):
            script_rel = command_script(command)
            if script_rel is None or script_rel in seen:
                continue
            seen.add(script_rel)
            scripts.append(script_rel)
    if len(scripts) < 2:
        return
    for rel in scripts:
        run_help(root, rel, cache)


def check_docs(root):
    input_errors = []
    problems = []
    skipped = []
    cache = {}
    test_count = actual_test_count(root, input_errors)
    names, load_problem = actual_check_names(root)
    if load_problem:
        problems.append(load_problem)
    if names is not None:
        check_count, check_source = len(names), "scripts/check_all.py"
    else:
        check_count, check_source = actual_check_count(root)
    sources, source_errors, source_notes = doc_sources(root)
    input_errors.extend(source_errors)
    skipped.extend(source_notes)
    source_map = {}
    scan = {"py_paths": None, "py_names": {}}
    prefetch_help(root, sources, cache)
    for path_rel, text in sources:
        source_map[path_rel] = text
        rel = path_rel
        commands_by_line = {}
        for line_no, command in iter_doc_commands(rel, text):
            commands_by_line.setdefault(line_no, []).append(command)
        for line_no, line in enumerate(text.splitlines(), start=1):
            for command in commands_by_line.get(line_no, []):
                check_command(root, command, rel, line_no, problems, cache)

            for match in FILE_RE.finditer(line):
                token = match.group(1).rstrip(".,;:)")
                if placeholder(token):
                    continue
                if token.endswith((".yml", ".yaml")):
                    check_workflow(root, token, rel, line_no, problems)
                else:
                    check_file(root, token, rel, line_no, problems, scan)

            seen_tokens = set()
            for pattern in TEST_COUNT_RES:
                for match in pattern.finditer(line):
                    stated = int(match.group(1))
                    if ("tests", stated, match.start()) in seen_tokens:
                        continue
                    seen_tokens.add(("tests", stated, match.start()))
                    if abs(stated - test_count) > TEST_COUNT_TOLERANCE:
                        problems.append(
                            f"{rel}:{line_no}: says {stated} tests, but tests/ "
                            f"holds {test_count} tests now "
                            f"(tolerance ±{TEST_COUNT_TOLERANCE})"
                        )
            for match in CHECK_COUNT_RE.finditer(line):
                stated = int(match.group(1))
                if abs(stated - check_count) > TEST_COUNT_TOLERANCE:
                    problems.append(
                        f"{rel}:{line_no}: says {stated} checks, but "
                        f"{check_source} runs {check_count} checks now"
                    )
    table_text = source_map.get(CHECKS_DOC_REL)
    if table_text is not None:
        problems.extend(
            check_table_problems(root, names, load_problem, table_text)
        )
    elif not os.path.lexists(root / CHECKS_DOC_REL):
        skipped.append(
            "Skipped: docs/CROSS-CHECK.md is missing; check table skipped"
        )
    input_errors = sorted(set(input_errors))
    return input_errors, problems, sorted(set(skipped))


class DocError(Exception):
    """Bad command line arguments."""


class PlainArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise DocError(message)


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            print(f"Error: {problem}")
            return 1
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/doc_truth_check.py [--root PATH]")
        return 0
    if any(arg in ("-h", "--help") for arg in argv):
        print(
            "Error: unknown arguments: "
            + " ".join(shown_arg(arg) for arg in argv)
        )
        return 1
    raw_root = "."
    seen_root = False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--root":
            if seen_root:
                print("Error: --root is given more than once")
                return 1
            if index + 1 >= len(argv):
                print("Error: --root requires a path")
                return 1
            raw_root = argv[index + 1]
            seen_root = True
            index += 2
        elif arg.startswith("--root="):
            if seen_root:
                print("Error: --root is given more than once")
                return 1
            raw_root = arg[len("--root="):]
            seen_root = True
            index += 1
        else:
            print(f"Error: unexpected argument '{shown_arg(arg)}'")
            return 1
    raw = raw_root
    if not raw or not raw.strip():
        print("Error: repo root is empty")
        return 1
    if _has_control(raw):
        print("Error: repo root contains control characters")
        return 1
    raw_path = Path(raw)
    if ".." in raw_path.parts:
        print(
            f"Error: repo root {shown_root(raw)} is outside the repository"
        )
        return 1
    root_path = raw_path
    try:
        if has_symlink_component(Path.cwd(), root_path):
            print(
                f"Error: repo root {shown_root(raw)}: path is a symlink; "
                "refusing to read outside the repository"
            )
            return 1
    except (OSError, ValueError):
        print(
            f"Error: repo root {shown_root(raw)} cannot be read"
        )
        return 1
    try:
        info = root_path.stat()
    except FileNotFoundError:
        print(f"Error: repo root {shown_root(raw)} does not exist")
        return 1
    except OSError as exc:
        print(
            f"Error: repo root {shown_root(raw)} cannot be read: "
            f"{exc.strerror or 'cannot read'}"
        )
        return 1
    if not stat.S_ISDIR(info.st_mode):
        print(f"Error: repo root {shown_root(raw)} is not a folder")
        return 1
    if (info.st_mode & 0o444) == 0 or (info.st_mode & 0o111) == 0:
        print(
            f"Error: repo root {shown_root(raw)}: cannot read folder: "
            "permission denied"
        )
        return 1
    try:
        root = root_path.resolve()
    except (OSError, RuntimeError):
        print(
            f"Error: repo root {shown_root(raw)} cannot be resolved"
        )
        return 1
    try:
        command_timeout()
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1
    try:
        input_errors, problems, skipped = check_docs(root)
    except OSError as exc:
        print(f"Error: cannot read repository: {exc.strerror or 'cannot read'}")
        return 1
    except Exception as exc:
        reason = " ".join(str(exc).splitlines()).replace(str(root), ".")
        print(
            f"Error: cannot check docs: "
            f"{reason[:300] or 'unexpected error'}"
        )
        return 1
    if input_errors:
        for error in input_errors:
            print(f"Error: {error}")
        return 1
    if problems:
        print(f"{len(problems)} problem(s):")
        for problem in problems:
            print(" -", problem)
        return 1
    if skipped:
        print(
            "OK: doc truth passed all checks; " + "; ".join(skipped)
        )
    else:
        print("OK: doc truth passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
