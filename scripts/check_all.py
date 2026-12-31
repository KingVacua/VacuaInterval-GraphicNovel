#!/usr/bin/env python3
"""Run every check and all tests in a fixed order. Exit 1 if any fails."""
import ast
import io
import json
import os
import runpy
import shutil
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

from panel_spec import has_symlink_component, safe_read_text  # noqa: E402
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402

RULE_TIMEOUT = 900
MAX_OUTPUT_BYTES = 1_000_000
MAX_OUTPUT_LINES = 2000
MAX_OUTPUT_LINE_CHARS = 2000
MAX_CRASH_REASON = 300
SKIP_TESTS_ENV = "CHECK_ALL_SKIP_TESTS"

# Rules-only checks and helper rehearsals that share an existing gate entry
# so the gate stays at 15 checks. They need no page images in the repository.
EXTRA_RULES = {
    "panel art": [
        [sys.executable, "scripts/print_check.py", "--rules-only"],
        [sys.executable, "scripts/spec_drift_check.py"],
        [sys.executable, "scripts/page_plan_check.py"],
        [sys.executable, "scripts/continuity_check.py"],
        [sys.executable, "scripts/ship_status.py"],
        [sys.executable, "scripts/art_sizes.py"],
        [sys.executable, "scripts/art_review.py", "--check"],
        [sys.executable, "scripts/art_queue.py", "--check"],
        [sys.executable, "scripts/art_drift.py", "--check"],
        [sys.executable, "scripts/art_intake.py", "--check"],
        [sys.executable, "scripts/art_record_fault_scan.py", "--check"],
        [sys.executable, "scripts/art_repair_queue.py", "--check"],
        [sys.executable, "scripts/art_decisions_report.py", "--check"],
        [sys.executable, "scripts/art_character_check.py", "--check"],
        [sys.executable, "scripts/art_answer_sheet.py", "--check"],
        [sys.executable, "scripts/preflight.py"],
        [
            sys.executable,
            "scripts/book_rehearsal.py",
            "--break",
            "lettering",
        ],
        [
            sys.executable,
            "scripts/book_rehearsal.py",
            "--break",
            "publish",
        ],
        [sys.executable, "scripts/check_write_safety.py"],
    ],
}


class InputError(Exception):
    """A broken input for the runner."""


def parse_actor_data(text):
    def no_duplicates(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise ValueError(f"duplicate key {key!r}")
            data[key] = value
        return data

    data = json.loads(text, object_pairs_hook=no_duplicates)
    if not isinstance(data, dict):
        raise ValueError("top level must be an object")
    members = data.get("members", {})
    if not isinstance(members, dict):
        raise ValueError("'members' must be an object")
    for name, info in members.items():
        if not isinstance(info, dict):
            raise ValueError(f"member {name!r} must be an object")
    return members


def checked_actor():
    root = Path.cwd()
    roles = Path("roles.json")
    if has_symlink_component(root, roles):
        raise InputError(
            "roles.json: path is a symlink; refusing to read outside the repo"
        )
    if not roles.exists():
        return "unknown"
    text, error = safe_read_text(root, roles)
    if error:
        raise InputError(error)
    try:
        members = parse_actor_data(text)
    except ValueError as exc:
        raise InputError(f"roles.json: invalid JSON: {exc}") from None
    if len(members) == 1:
        return next(iter(members))
    for name, info in members.items():
        if info.get("role") == "founder":
            return name
    return "unknown"


def pick_actor():
    for key in ("CHECK_ALL_ACTOR", "ACTOR", "GITHUB_ACTOR"):
        value = os.environ.get(key)
        if value:
            return value
    try:
        return checked_actor()
    except InputError:
        return "unknown"


def build_checks():
    actor = pick_actor()
    roles_cmd = [
        sys.executable,
        "scripts/roles_check.py",
        "--actor",
        actor,
    ]
    if Path("changed-files.txt").is_file():
        roles_cmd.extend(["--files-from", "changed-files.txt"])
    elif not Path(".git").exists():
        # The throwaway copy may have no git metadata. Give roles_check the
        # file list explicitly so it checks permissions instead of failing on
        # a missing history.
        for path in sorted(Path.cwd().rglob("*")):
            if path.is_file():
                roles_cmd.append(path.relative_to(Path.cwd()).as_posix())
    return [
        ("repo integrity", [sys.executable, "scripts/ci_check.py"]),
        ("wiring", [sys.executable, "scripts/wiring_check.py"]),
        ("issue scripts", [sys.executable, "scripts/issue_script_check.py"]),
        ("canon references", [sys.executable, "scripts/canon_ref_check.py"]),
        ("canon sources", [sys.executable, "scripts/canon_sources_check.py"]),
        ("lettering", [sys.executable, "scripts/lettering_check.py"]),
        ("panel art", [sys.executable, "scripts/art_check.py"]),
        ("roles", roles_cmd),
        ("preview build", [sys.executable, "scripts/build_preview.py"]),
        ("book summary", [sys.executable, "scripts/book_summary.py"]),
        ("readiness", [sys.executable, "scripts/readiness.py"]),
        ("issue status", [sys.executable, "scripts/issue_status.py"]),
        ("backup roundtrip", [sys.executable, "scripts/backup_roundtrip_check.py"]),
        ("doc truth", [sys.executable, "scripts/doc_truth_check.py"]),
        ("tests", [sys.executable, "-m", "unittest", "discover", "-s", "tests"]),
    ]


def skip_tests_requested():
    return os.environ.get(SKIP_TESTS_ENV, "").strip() == "1"


def rule_timeout():
    raw = os.environ.get("CHECK_ALL_RULE_TIMEOUT", "").strip()
    if not raw:
        return float(RULE_TIMEOUT)
    try:
        value = float(raw)
    except ValueError:
        raise InputError(
            "CHECK_ALL_RULE_TIMEOUT: must be a positive number of seconds"
        ) from None
    if not (0 < value <= 3600):
        raise InputError(
            "CHECK_ALL_RULE_TIMEOUT: must be a positive number of seconds"
        )
    return value


def script_problem(root, command):
    if len(command) < 2:
        return None
    script = command[1]
    if not isinstance(script, str) or script.startswith("-") or not script.endswith(".py"):
        return None
    rel = Path(script)
    if rel.is_absolute() or ".." in rel.parts:
        return f"rule script '{script}' is outside the repository"
    if has_symlink_component(root, rel):
        return f"rule script {script} is a symlink"
    path = root / rel
    if not path.exists():
        return f"rule script {script} is missing"
    if not path.is_file():
        return f"rule script {script} is not a regular file"
    text, error = safe_read_text(root, rel, "rule script")
    if error:
        return error
    try:
        ast.parse(text, filename=script)
    except SyntaxError as exc:
        message = (exc.msg or "invalid syntax").splitlines()[0]
        return (
            f"rule script {script} has invalid syntax: {message} "
            f"(line {exc.lineno})"
        )
    return None


def decode_clean(data):
    if len(data) > MAX_OUTPUT_BYTES:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if any(
        (ord(char) < 32 and char not in "\n\r\t") or ord(char) == 127
        for char in text
    ):
        return None
    return text


def clean_lines(text):
    lines = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if len(line) > MAX_OUTPUT_LINE_CHARS:
            line = line[:MAX_OUTPUT_LINE_CHARS] + " ..."
        lines.append(line)
        if len(lines) > MAX_OUTPUT_LINES:
            return None
    return lines


def has_traceback(text):
    return "Traceback (most recent call last)" in text or "\nTraceback (" in text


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
    return reason[:MAX_CRASH_REASON]


def find_starting_with_error(lines):
    for line in lines:
        if line.strip().startswith("Error:"):
            return line.strip()
    return None


def print_failure(name, exit_code, finding_lines):
    print(f"FAIL {name} (exit {exit_code})")
    for line in finding_lines:
        for part in str(line).splitlines() or [""]:
            print(f"  {part}")


class _RuleTimeout(Exception):
    pass


class _ProcResult:
    def __init__(self, returncode, stdout, stderr):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _in_process_rule(root, command):
    if len(command) < 2 or command[0] != sys.executable:
        return None
    script_arg = command[1]
    if not isinstance(script_arg, str) or not script_arg.endswith(".py"):
        return None
    rel = Path(script_arg)
    if rel.is_absolute() or ".." in rel.parts:
        return None
    script = Path(root) / rel
    if not script.is_file():
        return None
    return script, list(command[2:])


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


def _run_rule_in_process(root, script, args, timeout, label):
    if threading.current_thread() is not threading.main_thread():
        raise TimeoutUnavailable("time limit needs the main thread")
    script_dir = script.resolve().parent
    _purge_other_script_modules(script_dir)
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_env = os.environ.copy()
    old_stdout, old_stderr = sys.stdout, sys.stderr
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
        sys.argv = [str(script.relative_to(Path(root))), *args]
        sys.path.insert(0, str(script_dir))
        sys.dont_write_bytecode = True
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        os.environ.pop("CHECK_ALL_RULE_TIMEOUT", None)
        os.environ.pop("DOC_TRUTH_COMMAND_TIMEOUT", None)
        os.environ.pop(SKIP_TESTS_ENV, None)
        try:
            try:
                old_stdout.flush()
                old_stderr.flush()
            except (OSError, ValueError):
                pass
            os.dup2(out_file.fileno(), 1)
            os.dup2(err_file.fileno(), 2)
            sys.stdout, sys.stderr = out, err
            with time_limit(timeout, label) as limit:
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
        raise _RuleTimeout()
    return _ProcResult(code, raw_out, raw_err)


def run_rule(root, name, command, timeout, announce=True):
    problem = script_problem(root, command)
    if problem is not None:
        print_failure(name, 1, [f"Error: {name}: {problem}"])
        return False
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("CHECK_ALL_RULE_TIMEOUT", None)
    env.pop("DOC_TRUTH_COMMAND_TIMEOUT", None)
    env.pop(SKIP_TESTS_ENV, None)
    in_process = _in_process_rule(root, command)
    if in_process is not None:
        script, args = in_process
        try:
            result = _run_rule_in_process(
                root,
                script,
                args,
                timeout,
                f"{name} timed out after {timeout:g} seconds",
            )
        except _RuleTimeout:
            print_failure(
                name,
                124,
                [
                    f"Error: {name}: rule timed out (timeout) "
                    f"after {timeout:g} seconds"
                ],
            )
            return False
        except TimeoutUnavailable:
            in_process = None
    if in_process is None:
        try:
            result = subprocess.run(
                command,
                cwd=root,
                env=env,
                capture_output=True,
                check=False,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            print_failure(
                name,
                124,
                [f"Error: {name}: rule timed out (timeout) after {timeout:g} seconds"],
            )
            return False
        except OSError as exc:
            reason = (exc.strerror or "cannot run").replace("\n", " ")
            print_failure(name, 1, [f"Error: {name}: rule could not run: {reason}"])
            return False
    raw_stdout = result.stdout or b""
    raw_stderr = result.stderr or b""
    text_out = decode_clean(raw_stdout)
    text_err = decode_clean(raw_stderr)
    if text_out is None or text_err is None:
        print_failure(
            name,
            result.returncode if result.returncode else 1,
            [f"Error: {name}: rule printed garbage output"],
        )
        return False
    combined = "\n".join(part for part in (text_out, text_err) if part.strip())
    if has_traceback(combined) and name != "tests":
        reason = crash_reason(combined, root)
        finding = f"Error: {name}: rule crashed"
        if reason:
            finding += f": {reason}"
        print_failure(name, result.returncode if result.returncode else 1, [finding])
        return False
    if has_traceback(combined):
        combined = "\n".join(
            line
            for line in combined.splitlines()
            if not line.strip().startswith(("Traceback ", "File ", "^"))
            and "Traceback (most recent call last)" not in line
        )
    lines = clean_lines(combined)
    if lines is None:
        print_failure(
            name,
            result.returncode if result.returncode else 1,
            [f"Error: {name}: rule printed garbage output"],
        )
        return False
    if result.returncode == 0:
        if announce:
            print(f"PASS {name}")
        return True
    if not lines:
        finding = (
            f"Error: {name}: rule exited {result.returncode} without a finding"
        )
        print_failure(name, result.returncode, [finding])
        return False
    if find_starting_with_error(lines) is None:
        # Keep the child's clear finding lines, but always name the rule too.
        finding_lines = [f"Error: {name}: rule exited {result.returncode}"] + lines
    else:
        finding_lines = lines
    print_failure(name, result.returncode, finding_lines)
    return False


def parse_argv(argv):
    if not argv:
        return "run"
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/check_all.py")
        return "help"
    print("Error: unknown arguments: " + " ".join(argv))
    return "error"


def tolerant_copy(src, dst, **kwargs):
    try:
        shutil.copy2(src, dst, follow_symlinks=False)
    except PermissionError:
        mode = stat.S_IMODE(os.lstat(src).st_mode)
        with open(dst, "wb") as handle:
            handle.write(b"x")
        os.chmod(dst, mode)


def make_copy(root):
    holder = tempfile.mkdtemp(prefix="check-all-")
    copy_root = Path(holder) / "repo"
    try:
        shutil.copytree(
            root,
            copy_root,
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            copy_function=tolerant_copy,
        )
    except (OSError, shutil.Error) as exc:
        shutil.rmtree(holder, ignore_errors=True)
        reason = str(exc).replace(str(root), ".").replace("\n", " ")
        raise InputError(f"cannot copy repository: {reason}") from None
    return holder, copy_root


def main():
    parsed = parse_argv(sys.argv[1:])
    if parsed == "help":
        return 0
    if parsed == "error":
        return 1
    try:
        timeout = rule_timeout()
        checked_actor()
    except InputError as exc:
        print(f"Error: {exc}")
        return 1
    original = Path.cwd()
    try:
        holder, copy_root = make_copy(original)
    except InputError as exc:
        print(f"Error: {exc}")
        return 1
    old_cwd = os.getcwd()
    try:
        os.chdir(copy_root)
        checks = build_checks()
        skip_tests = skip_tests_requested()
        skipped = []
        failures = []
        for name, command in checks:
            if skip_tests and name == "tests":
                print(f"SKIP {name} ({SKIP_TESTS_ENV}=1)")
                skipped.append(name)
                continue
            passed = run_rule(copy_root, name, command, timeout)
            if passed and name in EXTRA_RULES:
                for extra in EXTRA_RULES[name]:
                    passed = run_rule(
                        copy_root,
                        name,
                        extra,
                        timeout,
                        announce=False,
                    )
                    if not passed:
                        break
            if not passed:
                failures.append(name)
        if failures:
            print(f"FAILED: {len(failures)} check(s) failed: {', '.join(failures)}")
            return 1
        if skipped:
            passed = len(checks) - len(skipped)
            print(
                f"OK: {passed} of {len(checks)} checks passed "
                f"({', '.join(skipped)} skipped by {SKIP_TESTS_ENV}=1)"
            )
            return 0
        print(f"OK: all {len(checks)} checks passed")
        return 0
    finally:
        os.chdir(old_cwd)
        shutil.rmtree(holder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
