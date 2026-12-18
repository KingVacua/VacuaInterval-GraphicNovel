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


def zip_canon_folder(root):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or ".git" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            archive.write(path, f"VacuaInterval-Canon-main/{rel}")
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
        if not canon_root.is_dir():
            return None, set(), True, f"canon repo not available at {local}"
        try:
            archive_bytes = zip_canon_folder(canon_root)
        except OSError as exc:
            return None, set(), True, str(exc)
    else:
        url = os.environ.get("CANON_ARCHIVE_URL", "").strip()
        if not url:
            url = readiness.DEFAULT_ARCHIVE_URL
        archive_bytes, error = readiness.fetch_canon_archive(url)
        if error is not None:
            return None, set(), True, error
    counts, known, roles_result, archive_error = readiness.read_canon(
        archive_bytes
    )
    if archive_error is not None:
        return None, set(), True, archive_error
    return counts, known, False, ""


def script_folders(root):
    try:
        return book_summary.issue_dirs(root)
    except OSError:
        return []


def scan_scripts(root):
    problems = []
    broken = set()
    for issue_dir in script_folders(root):
        folder = issue_dir.name
        if issue_dir.is_symlink():
            problems.append(
                f"script/{folder} is a symlink; replace it with a regular "
                "folder."
            )
            broken.add(folder)
            continue
        script_file = issue_dir / "script.md"
        if not script_file.is_file() and not script_file.is_symlink():
            continue
        try:
            book_summary.read_script(script_file)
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
            text = book_summary.read_script(script_file)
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
                        f"script/{folder}/script.md has a malformed Canon "
                        "references line; add a colon after the heading."
                    )
                    malformed = True
                continue
            value = match.group(1).strip()
            if not value or value.lower() == "none":
                continue
            for token in re.split(r"[,\s]+", value):
                if token:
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
            text = book_summary.read_script(script_file)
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
        if panels_dir.is_dir():
            for path in panels_dir.rglob("*"):
                if path.is_file():
                    match = readiness.IMAGE_RE.match(path.name)
                    if match:
                        art_indices.add(int(match.group(1)))
        with_art = sum(
            1 for index in range(1, len(panels) + 1) if index in art_indices
        )
        lettering_keys = set()
        lettering_file = root / "lettering" / f"{folder}.md"
        if lettering_file.is_file():
            try:
                letter_text = lettering_file.read_text(
                    encoding="utf-8", errors="replace"
                )
            except OSError:
                letter_text = ""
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
    except (OSError, ValueError) as exc:
        book_roles, roles_error = None, str(exc)
    if book_roles is None:
        empty_roles = list(readiness.ESSENTIAL_ROLES)
    else:
        empty_roles = readiness.empty_book_roles(book_roles)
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
    except OSError:
        temp.cleanup()
        raise
    return temp, copy_root


def run_checks(root, include_tests):
    """Return (passing names, failing names). Never raises for a failed check."""
    try:
        temp, copy_root = make_check_copy(root)
    except OSError:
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
        for name, command in commands:
            if name == "tests":
                continue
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
        reason = f" ({canon_reason})" if canon_reason else ""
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
    lines.append("PASS: " + (", ".join(passing) if passing else "none"))
    lines.append("FAIL: " + (", ".join(failing) if failing else "none"))

    lines.extend(["", "## Next steps"])
    if blockers:
        for index, blocker in enumerate(blockers, start=1):
            lines.append(f"{index}. {blocker}")
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def write_output(output, text):
    """Write through a temp file and rename. Return True when content changed."""
    if output.is_symlink():
        raise OSError("path is a symlink; refusing to write through it")
    if output.exists():
        if not output.is_file():
            raise OSError("path is not a regular file")
        existing = output.read_bytes()
        if existing == text.encode("utf-8"):
            return False
        info = output.stat()
        if (info.st_mode & 0o222) == 0:
            raise PermissionError("file is read-only")
        mode = stat.S_IMODE(info.st_mode)
    else:
        mode = 0o644
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{output.name}.", suffix=".tmp", dir=str(output.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, output)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return True


def main():
    parser = PlainArgumentParser(description=__doc__)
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
    try:
        args = parser.parse_args()
    except StatusError as exc:
        print(f"Error: {exc}")
        return 1

    root = Path(args.root)
    if not root.is_absolute():
        root = Path.cwd() / root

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

    output = Path(args.output)
    if not output.is_absolute():
        output = root / output
    try:
        changed = write_output(output, text)
    except OSError as exc:
        message = str(exc).replace("\n", " ").strip()
        print(f"Error: cannot write {output}: {message}")
        return 1
    if changed:
        print(f"Wrote {output}")
    else:
        print(f"Unchanged {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
