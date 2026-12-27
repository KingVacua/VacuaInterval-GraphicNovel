#!/usr/bin/env python3
"""Build a temp copy with a fake issue, back it up, restore it and compare.

Reports PASS or the first gap. It never writes into the real book folders.
"""
import argparse
import io
import os
import runpy
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402
except ImportError:
    class TimeoutUnavailable(Exception):
        """The process cannot enforce a wall-clock time limit."""

    class _LocalTimeout(BaseException):
        pass

    class _LocalGuard:
        expired = False

    @contextmanager
    def time_limit(seconds, message=None):
        if threading.current_thread() is not threading.main_thread():
            raise TimeoutUnavailable("time limit needs the main thread")
        guard = _LocalGuard()

        def handler(_signum, _frame):
            guard.expired = True
            raise _LocalTimeout()

        old = signal.signal(signal.SIGALRM, handler)
        signal.setitimer(signal.ITIMER_REAL, float(seconds))
        try:
            yield guard
        except BaseException as exc:
            if not isinstance(exc, _LocalTimeout):
                raise
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)

REPO = SCRIPT_DIR.parent
CONTENT_FOLDERS = ("script", "panels", "lettering", "story-bible")
SKIP_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
}
SKIP_SUFFIXES = {".pyc", ".pyo"}

MAX_ARG_CHARS = 4096
MAX_OUTPUT_BYTES = 1_000_000
MAX_OUTPUT_LINE_CHARS = 2000
MAX_OUTPUT_LINES = 200
MAX_SCRIPT_BYTES = 8 * 1024 * 1024
MAX_BACKUP_FILE_BYTES = 512 * 1024 * 1024
MAX_BACKUP_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
COMMAND_TIMEOUT = 60.0
DEFAULT_TIMEOUT = COMMAND_TIMEOUT
MAX_TIMEOUT = 3600.0
CHILD_SCRIPTS = ("book_backup.py", "book_restore.py")

FAKE_SCRIPT = """# Issue 99: TEST FIXTURE ONLY - NOT STORY TEXT

Status: outline
"""
FAKE_LETTERING = """# Lettering: issue-99

## Page 1
### Panel 1
- Balloons: TEST FIXTURE ONLY fake line.
"""
FAKE_PANEL = b"\x89PNG\r\n\x1a\nTEST FIXTURE ONLY panel placeholder\n"


class RoundtripError(Exception):
    """A plain failure for the round trip check."""


class PlainArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise RoundtripError(message)


def plain_line(value):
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
    for char in raw:
        code = ord(char)
        if code < 32 or code == 127 or 0x80 <= code <= 0x9F:
            return "argument contains control characters"
        if 0xD800 <= code <= 0xDFFF:
            return "argument contains invalid UTF-8"
    return None


def command_timeout():
    raw = os.environ.get("BACKUP_ROUNDTRIP_TIMEOUT", "").strip()
    if not raw:
        return COMMAND_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        raise RoundtripError(
            "BACKUP_ROUNDTRIP_TIMEOUT: must be a positive number of seconds"
        ) from None
    if not (0 < value <= MAX_TIMEOUT):
        raise RoundtripError(
            "BACKUP_ROUNDTRIP_TIMEOUT: must be a positive number of seconds"
        )
    return value


def check_scripts():
    for name in CHILD_SCRIPTS:
        path = SCRIPT_DIR / name
        if path.is_symlink():
            raise RoundtripError(f"script {name} is a symlink")
        if not path.exists():
            raise RoundtripError(f"script {name} is missing")
        try:
            info = path.stat()
        except OSError as exc:
            reason = exc.strerror or "cannot read"
            raise RoundtripError(
                f"script {name} cannot be read: {reason}"
            ) from None
        if not stat.S_ISREG(info.st_mode):
            raise RoundtripError(f"script {name} is not a regular file")
        if info.st_size == 0:
            raise RoundtripError(f"script {name} is empty")
        if info.st_size > MAX_SCRIPT_BYTES:
            raise RoundtripError(
                f"script {name} is too large ({info.st_size} bytes; "
                f"max {MAX_SCRIPT_BYTES})"
            )
        if (info.st_mode & 0o444) == 0:
            raise RoundtripError(
                f"script {name} cannot be read: permission denied"
            )


def list_book_files(root):
    root = Path(root)
    files = {}
    for folder in CONTENT_FOLDERS:
        base = root / folder
        if base.is_symlink() or not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(
            base, followlinks=False
        ):
            current = Path(dirpath)
            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in SKIP_NAMES
                and not (current / name).is_symlink()
            )
            for name in sorted(filenames):
                path = current / name
                if path.is_symlink() or not path.is_file():
                    continue
                if name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIXES:
                    continue
                files[path.relative_to(root).as_posix()] = path
    roles = root / "roles.json"
    if roles.is_file() and not roles.is_symlink():
        files["roles.json"] = roles
    return files


def copy_book(src, dst):
    src = Path(src)
    dst = Path(dst)
    roles = src / "roles.json"
    if roles.is_symlink():
        raise RoundtripError("roles.json is a symlink; refusing to copy it")
    if not roles.exists():
        raise RoundtripError("roles.json is missing")
    if not roles.is_file():
        raise RoundtripError("roles.json is not a regular file")
    files = list_book_files(src)
    checked = []
    total = 0
    for rel in sorted(files):
        source = files[rel]
        if source.is_symlink():
            raise RoundtripError(
                f"{rel} is a symlink; refusing to copy it"
            )
        try:
            info = source.stat()
        except OSError as exc:
            reason = exc.strerror or "cannot read"
            raise RoundtripError(f"cannot read {rel}: {reason}") from None
        if not stat.S_ISREG(info.st_mode):
            raise RoundtripError(f"{rel} is not a regular file")
        if info.st_size > MAX_BACKUP_FILE_BYTES:
            raise RoundtripError(
                f"{rel} is too large ({info.st_size} bytes; "
                f"max {MAX_BACKUP_FILE_BYTES})"
            )
        total += info.st_size
        if total > MAX_BACKUP_TOTAL_BYTES:
            raise RoundtripError(
                "backup content is too large (over "
                f"{MAX_BACKUP_TOTAL_BYTES} bytes)"
            )
        if (info.st_mode & 0o444) == 0:
            raise RoundtripError(f"cannot read {rel}: permission denied")
        checked.append((rel, source))
    for rel, source in checked:
        target = dst / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        except OSError as exc:
            reason = exc.strerror or "cannot copy"
            raise RoundtripError(f"cannot copy {rel}: {reason}") from None


def add_fake_issue(root):
    script_dir = root / "script" / "issue-99"
    script_dir.mkdir(parents=True, exist_ok=True)
    (script_dir / "script.md").write_text(FAKE_SCRIPT, encoding="utf-8")
    panels_dir = root / "panels" / "issue-99"
    panels_dir.mkdir(parents=True, exist_ok=True)
    (panels_dir / "issue-99_p01_inks.png").write_bytes(FAKE_PANEL)
    (root / "lettering").mkdir(parents=True, exist_ok=True)
    (root / "lettering" / "issue-99.md").write_text(
        FAKE_LETTERING, encoding="utf-8"
    )


def same_bytes(first, second):
    if first.stat().st_size != second.stat().st_size:
        return False
    with first.open("rb") as left, second.open("rb") as right:
        while True:
            a = left.read(1024 * 1024)
            b = right.read(1024 * 1024)
            if a != b:
                return False
            if not a:
                return True


def clean_child_output(stdout, stderr):
    raw = stdout or b""
    if raw and stderr:
        raw += b"\n"
    raw += stderr or b""
    if len(raw) > MAX_OUTPUT_BYTES:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    for char in text:
        code = ord(char)
        if (
            code < 32 and char not in "\n\r\t"
        ) or code == 127 or 0x80 <= code <= 0x9F:
            return None
        if 0xD800 <= code <= 0xDFFF:
            return None
    lines = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        if len(line) > MAX_OUTPUT_LINE_CHARS:
            return None
        lines.append(line)
        if len(lines) > MAX_OUTPUT_LINES:
            return None
    return text, lines


def hide_paths(text, hide):
    cleaned = str(text)
    for path in sorted(
        {str(item) for item in hide if item},
        key=len,
        reverse=True,
    ):
        cleaned = cleaned.replace(path, ".")
    cleaned = cleaned.replace(str(REPO.resolve()), ".")
    cleaned = cleaned.replace(str(REPO), ".")
    cleaned = cleaned.replace(str(SCRIPT_DIR), "scripts")
    return plain_line(cleaned)


def _run_child_in_process(script, args, cwd, timeout, message):
    if threading.current_thread() is not threading.main_thread():
        raise TimeoutUnavailable("time limit needs the main thread")
    script = Path(script)
    if not script.is_file():
        raise RoundtripError(
            f"{script.name} could not run: file not found"
        )
    child_dir = script.resolve().parent
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    out_file = tempfile.TemporaryFile()
    err_file = tempfile.TemporaryFile()
    saved_out_fd = os.dup(1)
    saved_err_fd = os.dup(2)
    saved_stdout, saved_stderr = sys.stdout, sys.stderr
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
        os.chdir(cwd)
        sys.argv = [str(script), *args]
        sys.path.insert(0, str(child_dir))
        sys.path.insert(0, str(Path(cwd)))
        sys.modules.pop("safe_write", None)
        for name in ("book_backup", "book_restore"):
            sys.modules.pop(name, None)
        try:
            try:
                saved_stdout.flush()
                saved_stderr.flush()
            except (OSError, ValueError):
                pass
            os.dup2(out_file.fileno(), 1)
            os.dup2(err_file.fileno(), 2)
            sys.stdout, sys.stderr = out, err
            with time_limit(timeout, message) as limit:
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
                except BaseException:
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
            sys.stdout, sys.stderr = saved_stdout, saved_stderr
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
        raise RoundtripError(message) from None
    return code, raw_out, raw_err


def run_child(command, cwd, label, timeout, hide=()):
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("BACKUP_ROUNDTRIP_TIMEOUT", None)
    script = Path(command[1]) if len(command) > 1 else None
    if script is not None and script.suffix == ".py":
        try:
            code, raw_out, raw_err = _run_child_in_process(
                script,
                list(command[2:]),
                cwd,
                timeout,
                f"{label} timed out after {timeout:g} seconds",
            )
            cleaned = clean_child_output(raw_out, raw_err)
            if cleaned is None:
                raise RoundtripError(f"{label} printed garbage output")
            text, lines = cleaned
            if "Traceback (most recent call last)" in text or any(
                line.strip().startswith("Traceback") for line in lines
            ):
                raise RoundtripError(f"{label} failed: script crashed")
            if any(line.strip().startswith('File "') for line in lines) and any(
                "Error" in line for line in lines
            ):
                raise RoundtripError(f"{label} failed: script crashed")
            if code == 0:
                return
            if not lines:
                raise RoundtripError(
                    f"{label} failed with exit {code} and no output"
                )
            first = hide_paths(lines[0], hide)
            if len(first) > 300:
                first = first[:300] + " ..."
            if not first:
                raise RoundtripError(
                    f"{label} failed with exit {code} and no output"
                )
            raise RoundtripError(
                f"{label} failed with exit {code}: {first}"
            )
        except TimeoutUnavailable:
            pass
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RoundtripError(
            f"{label} timed out after {timeout:g} seconds"
        ) from None
    except OSError as exc:
        reason = exc.strerror or "cannot run"
        raise RoundtripError(f"{label} could not run: {reason}") from None
    cleaned = clean_child_output(result.stdout, result.stderr)
    if cleaned is None:
        raise RoundtripError(f"{label} printed garbage output")
    text, lines = cleaned
    if "Traceback (most recent call last)" in text or any(
        line.strip().startswith("Traceback") for line in lines
    ):
        raise RoundtripError(f"{label} failed: script crashed")
    if any(line.strip().startswith('File "') for line in lines) and any(
        "Error" in line for line in lines
    ):
        raise RoundtripError(f"{label} failed: script crashed")
    if result.returncode == 0:
        return
    if not lines:
        raise RoundtripError(
            f"{label} failed with exit {result.returncode} and no output"
        )
    first = hide_paths(lines[0], hide)
    if len(first) > 300:
        first = first[:300] + " ..."
    if not first:
        raise RoundtripError(
            f"{label} failed with exit {result.returncode} and no output"
        )
    raise RoundtripError(
        f"{label} failed with exit {result.returncode}: {first}"
    )


def verify_archive(archive, label):
    if archive.is_symlink():
        raise RoundtripError(f"{label} archive is a symlink")
    if not archive.exists():
        raise RoundtripError(f"{label} did not create an archive")
    try:
        info = archive.stat()
    except OSError as exc:
        reason = exc.strerror or "cannot read"
        raise RoundtripError(
            f"{label} archive cannot be read: {reason}"
        ) from None
    if not stat.S_ISREG(info.st_mode):
        raise RoundtripError(f"{label} archive is not a regular file")
    if info.st_size == 0:
        raise RoundtripError(f"{label} archive is empty")
    if info.st_size > MAX_ARCHIVE_BYTES:
        raise RoundtripError(
            f"{label} archive is too large ({info.st_size} bytes; "
            f"max {MAX_ARCHIVE_BYTES})"
        )


def run_roundtrip(timeout):
    check_scripts()
    with tempfile.TemporaryDirectory(prefix="backup-roundtrip-") as tmp:
        base = Path(tmp)
        source = base / "book"
        source.mkdir()
        copy_book(REPO, source)
        add_fake_issue(source)
        expected = list_book_files(source)

        for suffix in ("zip", "tar.gz"):
            archive = base / f"backup.{suffix}"
            restored = base / f"restored-{suffix.replace('.', '-')}"
            if suffix == "tar.gz":
                restored.mkdir()
            hide = (base, source, archive, restored)
            backup_label = f"backup {suffix}"
            run_child(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "book_backup.py"),
                    "--out",
                    str(archive),
                ],
                source,
                backup_label,
                timeout,
                hide,
            )
            verify_archive(archive, backup_label)
            restore_label = f"restore {suffix}"
            run_child(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "book_restore.py"),
                    "--from",
                    str(archive),
                    "--into",
                    str(restored),
                ],
                base,
                restore_label,
                timeout,
                hide,
            )

            actual = list_book_files(restored)
            for rel in sorted(set(expected) | set(actual)):
                if rel not in actual:
                    raise RoundtripError(f"missing restored file: {rel}")
                if rel not in expected:
                    raise RoundtripError(f"extra restored file: {rel}")
                if not same_bytes(expected[rel], actual[rel]):
                    raise RoundtripError(
                        f"changed file: {rel} ({suffix})"
                    )


def parse_argv(argv):
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            print(f"Error: {problem}")
            return "error"
    parser = PlainArgumentParser(description=__doc__, add_help=False)
    if argv in (["-h"], ["--help"]):
        parser.print_help()
        return "help"
    if argv:
        print(f"Error: unexpected argument '{short_arg(argv[0])}'")
        return "error"
    return "run"


def main():
    parsed = parse_argv(sys.argv[1:])
    if parsed == "help":
        return 0
    if parsed == "error":
        return 1
    try:
        timeout = command_timeout()
        run_roundtrip(timeout)
    except RoundtripError as exc:
        print(f"FAIL: {plain_line(str(exc)) or 'round trip failed'}")
        return 1
    except OSError as exc:
        print(f"FAIL: {plain_line(exc.strerror or 'filesystem error')}")
        return 1
    except Exception as exc:
        print(f"FAIL: unexpected {exc.__class__.__name__}")
        return 1
    print("PASS: backup round trip is identical")
    return 0


if __name__ == "__main__":
    sys.exit(main())
