#!/usr/bin/env python3
"""Write docs/STATUS.md as a short, plain status page for the book.

It reuses the readiness and summary logic: canon entry counts and next steps
come from readiness.py, and issue, page and panel counts come from
book_summary.py. It runs the checks from check_all.py and records which pass
and which fail. It exits 0 when the page is written, even when a check fails
or a folder is empty; it exits 1 only when it cannot write the status file.
"""
import argparse
import io
import os
import subprocess
import sys
import zipfile
from pathlib import Path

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


def collect_book(root):
    try:
        book_roles, roles_error = readiness.read_book_roles(root)
    except (OSError, ValueError) as exc:
        book_roles, roles_error = None, str(exc)
    try:
        issues = readiness.collect_issues(root)
    except OSError:
        issues = []
    try:
        refs = readiness.collect_references(root)
    except OSError:
        refs = []
    if book_roles is None:
        empty_roles = list(readiness.ESSENTIAL_ROLES)
    else:
        empty_roles = readiness.empty_book_roles(book_roles)
    try:
        totals = book_summary.collect_totals(root)
    except OSError:
        totals = {
            "issues": 0,
            "pages": 0,
            "panels": 0,
            "with_art": 0,
            "with_lettering": 0,
        }
    return issues, refs, empty_roles, totals, roles_error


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


def run_checks(root, include_tests):
    """Return (passing names, failing names). Never raises for a failed check."""
    if include_tests:
        env = os.environ.copy()
        env.pop("STATUS_INCLUDE_TESTS", None)
        try:
            result = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "check_all.py")],
                cwd=root,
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
        commands = check_commands_for(root)
    except (OSError, ValueError):
        return [], ["checks"]
    for name, command in commands:
        if name == "tests":
            continue
        try:
            result = subprocess.run(
                command,
                cwd=root,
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
    args = parser.parse_args()

    root = Path(args.root)
    if not root.is_absolute():
        root = Path.cwd() / root

    canon_counts, known, canon_unreachable, canon_reason = load_canon(args)
    issues, refs, empty_roles, totals, _roles_error = collect_book(root)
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
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    except OSError as exc:
        print(f"Error: cannot write {output}: {exc}")
        return 1
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
