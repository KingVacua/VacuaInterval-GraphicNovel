#!/usr/bin/env python3
"""Write docs/STATUS.md as a short, plain status page for the book.

It reuses the readiness and summary logic: canon entry counts and next steps
come from readiness.py, and issue, page and panel counts come from
book_summary.py. It runs the checks from check_all.py on a temp copy and
records which pass and which fail. It writes through a temp file and a rename,
and it does not rewrite an unchanged file. It exits 0 when the page is written
or unchanged, even when a check fails or a folder is empty; it exits 1 for bad
arguments or when it cannot write the status file.
"""
import argparse
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import book_summary  # noqa: E402
import safe_write  # noqa: E402
import check_all  # noqa: E402
import readiness  # noqa: E402

CANON_ENV_KEYS = (
    "CANON_REPO_PATH",
    "CANON_CLONE",
    "CANON_PATH",
    "CANON_DIR",
    "CANON_LIVE_PATH",
)

PROPOSALS = (
    ("AI workforce", "proposals/AI-WORKFORCE.md", "OPEN, waiting for Jermont"),
)

MAX_TEXT_BYTES = 8 * 1024 * 1024
MAX_CANON_FILE_BYTES = 8 * 1024 * 1024
MAX_CANON_TOTAL_BYTES = 64 * 1024 * 1024
MAX_ARG_CHARS = 4096
PROTECTED_DIRS = {
    ".git",
    "script",
    "story-bible",
    "lettering",
    "panels",
    "canon",
}
PROTECTED_FILES = {"roles.json"}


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


def _has_control(value):
    return any(
        ord(char) < 32
        or ord(char) == 127
        or 0x80 <= ord(char) <= 0x9F
        or 0xD800 <= ord(char) <= 0xDFFF
        for char in value
    )


def _has_non_ascii(value):
    return any(ord(char) > 126 for char in value)


def folder_display(name):
    chars = []
    for char in name:
        code = ord(char)
        if (
            code < 32
            or code == 127
            or 0x80 <= code <= 0x9F
            or 0xD800 <= code <= 0xDFFF
        ):
            chars.append("?")
        else:
            chars.append(char)
    text = "".join(chars)
    if len(text) > 80:
        text = text[:80] + "..."
    return text


def folder_problem(name):
    if any(0xD800 <= ord(char) <= 0xDFFF for char in name):
        return "folder name is not valid UTF-8"
    if any(
        ord(char) < 32 or ord(char) == 127 or 0x80 <= ord(char) <= 0x9F
        for char in name
    ):
        return "folder name contains control characters"
    return None


def display_root(raw):
    text = str(raw)
    path = Path(text)
    if path.is_absolute() or ".." in path.parts or text in (".", "./"):
        return path.name or "."
    return plain_line(text) or "."


def has_symlink_component(root, path):
    try:
        root_resolved = Path(root).resolve()
    except (OSError, RuntimeError):
        return True
    raw = Path(path)
    candidate = raw if raw.is_absolute() else root_resolved / raw
    current = candidate
    while True:
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
        if current == root_resolved or current == current.parent:
            break
        current = current.parent
    return False


def display_output(root, raw):
    path = Path(raw)
    root_resolved = Path(root).resolve()
    candidate = path if path.is_absolute() else root_resolved / path
    try:
        normalized = Path(os.path.normpath(str(candidate)))
        rel = normalized.relative_to(root_resolved)
        rel_text = rel.as_posix()
        if rel_text:
            return rel_text
    except (OSError, ValueError):
        pass
    return path.name or "status path"


def validate_root(raw):
    if not raw or not str(raw).strip():
        raise StatusError("repo root is empty")
    shown = display_root(raw)
    root_path = Path(raw)
    if not root_path.is_absolute():
        root_path = Path.cwd() / root_path
    if root_path.is_symlink():
        raise StatusError(f"repo root '{shown}' is a symlink")
    if not root_path.exists():
        raise StatusError(f"repo root '{shown}' is not found")
    if not root_path.is_dir():
        raise StatusError(f"repo root '{shown}' is not a folder")
    try:
        info = root_path.stat()
    except OSError as exc:
        reason = exc.strerror or "cannot read"
        raise StatusError(f"repo root '{shown}' cannot be read: {reason}")
    if (info.st_mode & 0o444) == 0 or (info.st_mode & 0o111) == 0:
        raise StatusError(
            f"repo root '{shown}' cannot be read: permission denied"
        )
    return root_path.resolve()


def check_output_path(root, raw):
    if not raw or not str(raw).strip():
        raise StatusError("output status path is empty")
    shown = display_output(root, raw)
    path = Path(raw)
    if has_symlink_component(root, path):
        raise StatusError(f"refusing to write through a symlink: {shown}")
    candidate = path if path.is_absolute() else Path(root) / path
    try:
        resolved = candidate.resolve(strict=False)
        rel = resolved.relative_to(Path(root).resolve())
    except (OSError, RuntimeError, ValueError):
        raise StatusError(
            f"refusing to write outside the repository: {shown}"
        ) from None
    rel_text = rel.as_posix()
    if rel.parts and (
        rel.parts[0] in PROTECTED_DIRS or rel_text in PROTECTED_FILES
    ):
        raise StatusError(
            f"refusing to write inside protected path: {rel_text}"
        )
    return resolved, shown


def read_script_safe(script_file):
    folder = script_file.parent.name
    rel = f"script/{folder_display(folder)}/script.md"
    if script_file.is_symlink():
        raise book_summary.ScriptProblem(
            f"{rel} is a symlink; replace it with a regular file."
        )
    try:
        info = script_file.stat()
    except FileNotFoundError:
        raise book_summary.ScriptProblem(
            f"{rel} is not found; add a regular script.md file."
        ) from None
    except OSError as exc:
        reason = exc.strerror or "cannot read"
        raise book_summary.ScriptProblem(f"cannot read {rel}: {reason}") from None
    if not stat.S_ISREG(info.st_mode):
        raise book_summary.ScriptProblem(
            f"{rel} is not a regular file; replace it with a regular file."
        )
    if info.st_size > MAX_TEXT_BYTES:
        raise book_summary.ScriptProblem(
            f"{rel} is too large ({info.st_size} bytes; max "
            f"{MAX_TEXT_BYTES})."
        )
    if (info.st_mode & 0o444) == 0:
        raise book_summary.ScriptProblem(
            f"cannot read {rel}: permission denied"
        )
    try:
        data = script_file.read_bytes()
    except OSError as exc:
        reason = exc.strerror or "cannot read"
        raise book_summary.ScriptProblem(f"cannot read {rel}: {reason}") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise book_summary.ScriptProblem(
            f"{rel} is not valid UTF-8; save it as UTF-8."
        ) from None


def read_optional_text(path):
    try:
        info = path.stat()
    except OSError:
        return None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_size > MAX_TEXT_BYTES
        or (info.st_mode & 0o444) == 0
    ):
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) > MAX_TEXT_BYTES:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def zip_canon_folder(root):
    root = Path(root)
    entries = []
    total = 0
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if ".git" in path.parts or path.is_symlink() or not path.is_file():
            continue
        if _has_control(rel):
            raise ValueError("canon folder has an unsupported file name")
        try:
            info = path.stat()
        except OSError as exc:
            reason = exc.strerror or "cannot read"
            raise ValueError(f"cannot read canon file {rel}: {reason}") from None
        if not stat.S_ISREG(info.st_mode):
            continue
        if info.st_size > MAX_CANON_FILE_BYTES:
            raise ValueError(
                f"canon file {rel} is too large ({info.st_size} bytes; "
                f"max {MAX_CANON_FILE_BYTES})"
            )
        total += info.st_size
        if total > MAX_CANON_TOTAL_BYTES:
            raise ValueError(
                "canon folder is too large (max "
                f"{MAX_CANON_TOTAL_BYTES} bytes)"
            )
        if (info.st_mode & 0o444) == 0:
            raise ValueError(
                f"cannot read canon file {rel}: permission denied"
            )
        entries.append((path, rel))
    data = io.BytesIO()
    try:
        with zipfile.ZipFile(data, "w") as archive:
            for path, rel in entries:
                archive.write(path, f"VacuaInterval-Canon-main/{rel}")
    except (OSError, ValueError, RuntimeError):
        raise ValueError("cannot build canon archive") from None
    return data.getvalue()


def load_canon(args):
    """Return (counts, known, unreachable, reason) using readiness rules."""
    local = ""
    if args.canon:
        local = args.canon.strip()
    if not local:
        for key in CANON_ENV_KEYS:
            value = os.environ.get(key, "").strip()
            if value:
                local = value
                break
    if local:
        canon_root = Path(local)
        shown = display_root(local)
        if canon_root.is_symlink():
            return None, set(), True, f"canon repo at {shown} is a symlink"
        if not canon_root.is_dir():
            return None, set(), True, f"canon repo not available at {shown}"
        try:
            archive_bytes = zip_canon_folder(canon_root)
        except (OSError, ValueError, RuntimeError) as exc:
            reason = exc.strerror if isinstance(exc, OSError) else ""
            if not reason:
                reason = str(exc) or "cannot read canon folder"
            return None, set(), True, plain_line(reason)
    else:
        url = os.environ.get("CANON_ARCHIVE_URL", "").strip()
        if not url:
            url = readiness.DEFAULT_ARCHIVE_URL
        archive_bytes, error = readiness.fetch_canon_archive(url)
        if error is not None:
            return None, set(), True, plain_line(error)
    counts, known, roles_result, archive_error = readiness.read_canon(
        archive_bytes
    )
    if archive_error is not None:
        return None, set(), True, plain_line(archive_error)
    return counts, known, False, ""


def script_folders(root):
    script_dir = Path(root) / "script"
    if script_dir.is_symlink() or not script_dir.is_dir():
        return []
    try:
        return book_summary.issue_dirs(root)
    except OSError:
        return []


def scan_scripts(root):
    problems = []
    broken = set()
    script_dir = Path(root) / "script"
    if script_dir.is_symlink():
        problems.append(
            "script: folder is a symlink; refusing to read outside the repo."
        )
        return problems, broken
    for issue_dir in script_folders(root):
        folder = issue_dir.name
        shown = folder_display(folder)
        name_problem = folder_problem(folder)
        if name_problem:
            problems.append(
                f"script/{shown}: {name_problem}; rename it to plain UTF-8 "
                "text with no control characters."
            )
            broken.add(folder)
            continue
        if issue_dir.is_symlink():
            problems.append(
                f"script/{folder} is a symlink; replace it with a regular "
                "folder."
            )
            broken.add(folder)
            continue
        try:
            info = issue_dir.stat()
        except OSError as exc:
            reason = exc.strerror or "cannot read"
            problems.append(
                f"script/{folder}: cannot read folder: {reason}"
            )
            broken.add(folder)
            continue
        if (info.st_mode & 0o444) == 0 or (info.st_mode & 0o111) == 0:
            problems.append(
                f"script/{folder}: cannot read folder: permission denied"
            )
            broken.add(folder)
            continue
        try:
            entries = [
                path for path in issue_dir.iterdir() if path.name != ".gitkeep"
            ]
        except OSError as exc:
            reason = exc.strerror or "cannot read"
            problems.append(
                f"script/{folder}: cannot read folder: {reason}"
            )
            broken.add(folder)
            continue
        if not entries:
            continue
        script_file = issue_dir / "script.md"
        if script_file.is_symlink():
            try:
                read_script_safe(script_file)
            except book_summary.ScriptProblem as exc:
                problems.append(str(exc))
            broken.add(folder)
            continue
        if not script_file.exists():
            problems.append(
                f"script/{folder}: missing required file 'script.md'"
            )
            broken.add(folder)
            continue
        if not script_file.is_file():
            problems.append(
                f"script/{folder}/script.md is not a regular file"
            )
            broken.add(folder)
            continue
        try:
            read_script_safe(script_file)
        except book_summary.ScriptProblem as exc:
            problems.append(str(exc))
            broken.add(folder)
    return problems, broken


def collect_references_safe(root, broken, problems):
    refs = []
    for issue_dir in script_folders(root):
        folder = issue_dir.name
        if folder in broken:
            continue
        script_file = issue_dir / "script.md"
        if not script_file.is_file():
            continue
        try:
            text = read_script_safe(script_file)
        except book_summary.ScriptProblem:
            continue
        malformed = False
        for line in text.splitlines():
            if not line.startswith("Canon references"):
                continue
            match = readiness.REF_LINE_RE.match(line)
            if not match:
                if not malformed:
                    problems.append(
                        f"script/{folder_display(folder)}/script.md has a "
                        "malformed Canon references line; add a colon after "
                        "the heading."
                    )
                    malformed = True
                continue
            value = match.group(1).strip()
            if not value or value.lower() == "none":
                continue
            if (
                len(value) > 500
                or _has_control(value)
                or _has_non_ascii(value)
                or value.lower() in ("null", "true", "false")
                or value.startswith(("[", "{"))
            ):
                if not malformed:
                    problems.append(
                        f"script/{folder_display(folder)}/script.md has a "
                        "Canon references line with unsupported characters; "
                        "use plain ASCII IDs or names."
                    )
                    malformed = True
                continue
            for token in re.split(r"[,\s]+", value):
                if not token:
                    continue
                if (
                    len(token) > 100
                    or _has_control(token)
                    or _has_non_ascii(token)
                ):
                    if not malformed:
                        problems.append(
                            f"script/{folder_display(folder)}/script.md has "
                            "a Canon references line with unsupported "
                            "characters; use plain ASCII IDs or names."
                        )
                        malformed = True
                    continue
                refs.append((folder, token))
    return refs


def collect_issues_safe(root, broken):
    issues = []
    for issue_dir in script_folders(root):
        folder = issue_dir.name
        if folder in broken:
            continue
        script_file = issue_dir / "script.md"
        if not script_file.is_file():
            continue
        try:
            text = read_script_safe(script_file)
        except book_summary.ScriptProblem:
            continue
        pages = 0
        panels = []
        page = None
        for line in text.splitlines():
            page_match = readiness.PAGE_RE.match(line)
            if page_match:
                pages += 1
                page = int(page_match.group(1))
                continue
            panel_match = readiness.PANEL_RE.match(line)
            if panel_match and page is not None:
                panels.append((page, int(panel_match.group(1))))
        art_indices = set()
        panels_dir = root / "panels" / folder
        if not has_symlink_component(root, panels_dir) and panels_dir.is_dir():
            try:
                for path in panels_dir.rglob("*"):
                    if path.is_symlink() or not path.is_file():
                        continue
                    match = readiness.IMAGE_RE.match(path.name)
                    if match:
                        art_indices.add(int(match.group(1)))
            except OSError:
                pass
        with_art = sum(
            1 for index in range(1, len(panels) + 1) if index in art_indices
        )
        lettering_keys = set()
        lettering_file = root / "lettering" / f"{folder}.md"
        if (
            not has_symlink_component(root, lettering_file)
            and lettering_file.is_file()
        ):
            letter_text = read_optional_text(lettering_file) or ""
            page = None
            for line in letter_text.splitlines():
                page_match = readiness.PAGE_RE.match(line)
                if page_match:
                    page = int(page_match.group(1))
                    continue
                panel_match = readiness.PANEL_RE.match(line)
                if panel_match:
                    lettering_keys.add((page, int(panel_match.group(1))))
        with_lettering = sum(1 for key in panels if key in lettering_keys)
        status_match = readiness.STATUS_RE.search(text)
        status = status_match.group(1).strip() if status_match else "missing"
        issues.append(
            {
                "name": folder,
                "pages": pages,
                "panels": len(panels),
                "with_art": with_art,
                "with_lettering": with_lettering,
                "status": status,
                "final": status.lower() == "final",
            }
        )
    return issues


def problem_sort_key(message):
    match = re.search(r"script/([^/]+)/script\.md", message)
    folder = match.group(1) if match else ""
    return (book_summary.folder_sort_key(folder), message)


def collect_book(root):
    problems, broken = scan_scripts(root)
    refs = collect_references_safe(root, broken, problems)
    issues = collect_issues_safe(root, broken)
    problems = sorted(problems, key=problem_sort_key)
    try:
        book_roles, roles_error = readiness.read_book_roles(root)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else ""
        if not reason:
            reason = str(exc) or "cannot read roles.json"
        book_roles, roles_error = None, plain_line(reason)
    if book_roles is None:
        empty_roles = list(readiness.ESSENTIAL_ROLES)
    else:
        empty_roles = readiness.empty_book_roles(book_roles)
    script_dir = Path(root) / "script"
    if script_dir.is_symlink():
        totals = {
            "issues": 0,
            "pages": 0,
            "panels": 0,
            "with_art": 0,
            "with_lettering": 0,
        }
    else:
        try:
            totals = book_summary.collect_totals(root, skip=broken)
        except OSError:
            totals = {
                "issues": 0,
                "pages": 0,
                "panels": 0,
                "with_art": 0,
                "with_lettering": 0,
            }
    return issues, refs, empty_roles, totals, roles_error, problems


def parse_check_lines(output):
    passing = []
    failing = []
    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith("PASS "):
            passing.append(line[5:].strip())
        elif line.startswith("FAIL "):
            name = line[5:]
            if " (exit " in name:
                name = name.split(" (exit ", 1)[0]
            failing.append(name.strip())
    return passing, failing


def check_commands_for(root):
    old_cwd = os.getcwd()
    try:
        os.chdir(root)
        return check_all.build_checks()
    finally:
        os.chdir(old_cwd)


class StatusError(Exception):
    """Bad command line arguments."""


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain error line for bad arguments."""

    def error(self, message):
        raise StatusError(message)


def make_check_copy(root):
    temp = tempfile.TemporaryDirectory(prefix="write-status-checks-")
    copy_root = Path(temp.name) / "repo"
    try:
        shutil.copytree(
            root,
            copy_root,
            symlinks=True,
            ignore=shutil.ignore_patterns("build", "__pycache__", "*.pyc"),
        )
    except (OSError, shutil.Error):
        temp.cleanup()
        raise
    return temp, copy_root


def run_checks(root, include_tests):
    """Return (passing names, failing names). Never raises for a failed check."""
    try:
        temp, copy_root = make_check_copy(root)
    except (OSError, shutil.Error):
        return [], ["checks"]
    try:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if include_tests:
            env.pop("STATUS_INCLUDE_TESTS", None)
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        str(copy_root / "scripts" / "check_all.py"),
                    ],
                    cwd=copy_root,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError:
                return [], ["checks"]
            passing, failing = parse_check_lines(result.stdout)
            if not passing and not failing:
                failing = ["checks"]
            return passing, failing

        passing = []
        failing = []
        try:
            commands = check_commands_for(copy_root)
        except (OSError, ValueError):
            return [], ["checks"]
        try:
            timeout = check_all.rule_timeout()
        except ValueError:
            timeout = float(check_all.RULE_TIMEOUT)
        for name, command in commands:
            if name == "tests":
                continue
            in_process = check_all._in_process_rule(copy_root, command)
            if in_process is not None:
                script, args = in_process
                try:
                    result = check_all._run_rule_in_process(
                        copy_root,
                        script,
                        args,
                        timeout,
                        f"{name} timed out after {timeout:g} seconds",
                    )
                    ok = result.returncode == 0
                except check_all._RuleTimeout:
                    ok = False
                except check_all.TimeoutUnavailable:
                    in_process = None
            if in_process is None:
                try:
                    result = subprocess.run(
                        command,
                        cwd=copy_root,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    ok = result.returncode == 0
                except OSError:
                    ok = False
            if ok:
                passing.append(name)
            else:
                failing.append(name)
        return passing, failing
    finally:
        temp.cleanup()


def status_text(
    canon_counts,
    canon_unreachable,
    canon_reason,
    totals,
    passing,
    failing,
    blockers,
):
    lines = [
        "# Book Status",
        "",
        "This page is written by `scripts/write_status.py`. Do not edit it by hand.",
        "",
        "## Canon entries",
    ]
    if canon_unreachable or canon_counts is None:
        reason = (
            f" ({plain_line(canon_reason)})" if canon_reason else ""
        )
        lines.append(
            f"Canon entries: unknown, the canon source cannot be reached{reason}."
        )
    else:
        characters = canon_counts.get("characters", 0)
        factions = canon_counts.get("factions", 0)
        line = (
            "Canon entries: "
            f"{readiness.part(characters, 'character')}, "
            f"{readiness.part(factions, 'faction')} exist."
        )
        if characters == 0 and factions == 0:
            line += " None yet."
        lines.append(line)

    lines.extend(["", "## Book"])
    issues = totals.get("issues", 0)
    pages = totals.get("pages", 0)
    panels = totals.get("panels", 0)
    line = (
        "Issues: "
        f"{book_summary.part(issues, 'issue')}, "
        f"{book_summary.part(pages, 'page')}, "
        f"{book_summary.part(panels, 'panel')} scripted."
    )
    if issues == 0:
        line += " None yet."
    lines.append(line)

    lines.extend(["", "## Proposals"])
    for title, rel, state in PROPOSALS:
        lines.append(f"- [{title}]({rel}): {state}.")

    lines.extend(["", "## Checks"])
    lines.append(
        "PASS: "
        + (", ".join(plain_line(name) for name in passing) if passing else "none")
    )
    lines.append(
        "FAIL: "
        + (", ".join(plain_line(name) for name in failing) if failing else "none")
    )

    lines.extend(["", "## Next steps"])
    if blockers:
        for index, blocker in enumerate(blockers, start=1):
            lines.append(f"{index}. {plain_line(blocker)}")
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def write_output(output, text, root=None):
    """Write through the shared helper. Return True when content changed."""
    encoded = text.encode("utf-8")
    if output.is_symlink():
        raise OSError("path is a symlink; refusing to write through it")
    if output.exists():
        if not output.is_file():
            raise OSError("path is not a regular file")
        info = output.stat()
        if info.st_size <= MAX_TEXT_BYTES:
            existing = output.read_bytes()
            if existing == encoded:
                return False
        if (info.st_mode & 0o222) == 0:
            raise PermissionError("file is read-only")
        mode = stat.S_IMODE(info.st_mode)
    else:
        mode = 0o644
    parent = output.parent
    if parent.exists():
        if parent.is_symlink():
            raise OSError("parent folder is a symlink")
        if not parent.is_dir():
            raise OSError("parent path is not a folder")
        if (parent.stat().st_mode & 0o222) == 0:
            raise PermissionError("folder is read-only")
    else:
        parent.mkdir(parents=True, exist_ok=True)
    base = Path.cwd() if root is None else root
    safe_write.write_text(
        base, output, text, mode=mode, preserve_mode=False
    )
    return True


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            print(f"Error: {problem}")
            return 1
    parser = PlainArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--root", default=".", help="book repository root")
    parser.add_argument(
        "--canon",
        help="optional local clone path of KingVacua/VacuaInterval-Canon",
    )
    parser.add_argument(
        "--output",
        default="docs/STATUS.md",
        help="status file path, relative to the book root by default",
    )
    if argv in (["-h"], ["--help"]):
        parser.print_help()
        return 0
    try:
        args = parser.parse_args(argv)
    except StatusError as exc:
        print(f"Error: {plain_line(exc)}")
        return 1
    if not args.root or not args.root.strip():
        print("Error: repo root is empty")
        return 1
    if args.canon is not None and not args.canon.strip():
        print("Error: canon path is empty")
        return 1
    if args.output is None or not args.output.strip():
        print("Error: output status path is empty")
        return 1
    try:
        root = validate_root(args.root)
    except StatusError as exc:
        print(f"Error: {exc}")
        return 1
    try:
        output, shown_output = check_output_path(root, args.output)
    except StatusError as exc:
        print(f"Error: {exc}")
        return 1

    try:
        canon_counts, known, canon_unreachable, canon_reason = load_canon(args)
        issues, refs, empty_roles, totals, _roles_error, script_problems = (
            collect_book(root)
        )
        missing_refs = []
        if not canon_unreachable:
            missing_refs = readiness.unresolved_refs(refs, known)
        try:
            blockers = readiness.build_blockers(
                canon_unreachable,
                canon_counts,
                missing_refs,
                empty_roles,
                issues,
            )
        except (OSError, ValueError, TypeError):
            blockers = []
        blockers = script_problems + blockers

        include_tests = os.environ.get("STATUS_INCLUDE_TESTS") == "1"
        passing, failing = run_checks(root, include_tests)
        text = status_text(
            canon_counts,
            canon_unreachable,
            canon_reason,
            totals,
            passing,
            failing,
            blockers,
        )
    except Exception as exc:
        reason = exc.strerror if isinstance(exc, OSError) else ""
        if not reason:
            reason = str(exc) or "unknown error"
        reason = plain_line(reason.replace(str(root), ".")) or "unknown error"
        print(f"Error: cannot build status for {shown_output}: {reason[:300]}")
        return 1
    try:
        changed = write_output(output, text, root=root)
    except (OSError, ValueError) as exc:
        if isinstance(exc, OSError):
            reason = exc.strerror or str(exc) or "cannot write"
        else:
            reason = str(exc) or "cannot write"
        reason = plain_line(reason)
        reason = reason.replace(str(root), ".")
        reason = reason.replace(str(output), shown_output)
        print(f"Error: cannot write {shown_output}: {reason[:300]}")
        return 1
    if changed:
        print(f"Wrote {shown_output}")
    else:
        print(f"Unchanged {shown_output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
