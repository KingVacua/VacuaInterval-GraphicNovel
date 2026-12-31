#!/usr/bin/env python3
"""Check that workflows run every check and test file, and only existing files."""
import ast
import re
import stat
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

# Helper tools and scripts run inside another check, not as a separate
# workflow check. They are covered by tests.
NON_CHECK_SCRIPTS = {
    "new_issue.py",
    "panel_spec.py",
    "print_check.py",
    "body_check.py",
    "cinematic_check.py",
    "scene_engine.py",
    "spec_drift_check.py",
    "page_plan_check.py",
    "continuity_check.py",
    "page_proof.py",
    "page_proof_check.py",
    "proof_sheet.py",
    "spread_check.py",
    "build_pdf.py",
    "pdf_check.py",
    "print_handoff.py",
    "handoff_check.py",
    "issue_ready.py",
    "publish_check.py",
    "publish_pack.py",
    "ship_status.py",
    "art_sizes.py",
    "art_review.py",
    "art_queue.py",
    "art_drift.py",
    "art_intake.py",
    "art_record_fault_scan.py",
    "art_repair_queue.py",
    "art_decisions_report.py",
    "art_character_check.py",
    "art_answer_sheet.py",
    "book_rehearsal.py",
    "book_rehearsal_cases.py",
    "ready_digest.py",
    "lfs_check.py",
    "timeout_guard.py",
    "safe_write.py",
    "check_write_safety.py",
    "lettering_fit.py",
}
PATH_REF_RE = re.compile(r"(?:scripts|tests)/[A-Za-z0-9_./-]+\.py")
MAX_SCRIPT_BYTES = panel_spec.MAX_TEXT_BYTES
MAX_LINE_CHARS = panel_spec.MAX_LINE_CHARS


def short_arg(raw):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > 80:
        text = text[:80] + "..."
    return text


def text_input_problem(rel, text):
    if any(
        (ord(char) < 32 and char not in "\n\r\t") or ord(char) == 127
        for char in text
    ):
        return f"{rel}: contains control characters"
    for line_no, line in enumerate(text.splitlines(), start=1):
        if len(line) > MAX_LINE_CHARS:
            return (
                f"{rel}: line {line_no} is too long "
                f"({len(line)} characters; max {MAX_LINE_CHARS})"
            )
    return None


def is_plain_file(path):
    try:
        info = path.stat()
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode)


def check_single_python_file(root, path, rel):
    """Return one plain line when a Python file is not a regular readable file."""
    if path.is_symlink():
        return f"{rel}: path is a symlink; refusing to read outside the repo"
    if not path.exists():
        return f"{rel}: is not found"
    if not path.is_file() or not is_plain_file(path):
        return f"{rel}: not a regular file"
    try:
        info = path.stat()
    except OSError as exc:
        return f"{rel}: cannot read: {exc.strerror or exc}"
    if info.st_size == 0:
        return f"{rel}: file is empty"
    if info.st_size > MAX_SCRIPT_BYTES:
        return f"{rel}: file is too large ({info.st_size} bytes)"
    if (info.st_mode & 0o444) == 0:
        return f"{rel}: cannot read: permission denied"
    try:
        data = path.read_bytes()
    except OSError as exc:
        return f"{rel}: cannot read: {exc.strerror or exc}"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return f"{rel}: not valid UTF-8"
    problem = text_input_problem(rel, text)
    if problem:
        return problem
    try:
        ast.parse(text, filename=rel)
    except SyntaxError as exc:
        message = (exc.msg or "invalid syntax").splitlines()[0]
        return (
            f"{rel}: invalid Python syntax: {message} "
            f"(line {exc.lineno})"
        )
    return None


def walk_test_files(root, tests_dir, errors):
    files = []

    def walk(folder, prefix):
        if panel_spec.is_unreadable_dir(folder):
            shown = prefix or "tests"
            errors.append(f"{shown}: cannot read folder: permission denied")
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            shown = prefix or "tests"
            errors.append(
                f"{shown}: cannot read folder: {exc.strerror or exc}"
            )
            return
        for path in entries:
            rel = f"{prefix}/{path.name}" if prefix else f"tests/{path.name}"
            if path.is_symlink():
                errors.append(
                    f"{rel}: path is a symlink; refusing to read outside the repo"
                )
                continue
            if path.is_dir():
                if path.suffix == ".py":
                    errors.append(f"{rel}: not a regular file")
                else:
                    walk(path, rel)
                continue
            if path.suffix != ".py":
                continue
            files.append((path, rel))

    walk(tests_dir, "tests")
    return files


def main():
    argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/wiring_check.py")
        return 0
    if argv:
        print(f"Error: unexpected argument '{short_arg(argv[0])}'")
        return 1

    root = Path(".")
    workflow_dir = root / ".github" / "workflows"
    ci_file = workflow_dir / "ci.yml"
    errors = []
    texts = {}
    workflow_ok = True
    workflow_read_errors = False

    if panel_spec.has_symlink_component(root, workflow_dir):
        errors.append(
            ".github/workflows: folder is a symlink; refusing to read outside the repo"
        )
        workflow_ok = False
    elif not workflow_dir.exists():
        errors.append(".github/workflows/: folder is missing")
        workflow_ok = False
    elif not workflow_dir.is_dir():
        errors.append(".github/workflows: not a folder")
        workflow_ok = False
    elif panel_spec.is_unreadable_dir(workflow_dir):
        errors.append(
            ".github/workflows/: cannot read folder: permission denied"
        )
        workflow_ok = False
    elif not panel_spec.has_symlink_component(root, ci_file) and not ci_file.exists():
        errors.append(".github/workflows/ci.yml is missing")
        workflow_ok = False

    if workflow_ok:
        try:
            workflow_children = sorted(
                workflow_dir.iterdir(), key=lambda item: item.name
            )
        except OSError as exc:
            errors.append(
                ".github/workflows/: cannot read folder: "
                f"{exc.strerror or exc}"
            )
            workflow_children = []
            workflow_read_errors = True
        for path in workflow_children:
            if not path.name.endswith((".yml", ".yaml")):
                continue
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                errors.append(
                    f"{rel}: path is a symlink; refusing to read outside the repo"
                )
                workflow_read_errors = True
                continue
            if path.is_dir():
                errors.append(f"{rel}: not a regular file")
                workflow_read_errors = True
                continue
            if not path.exists():
                errors.append(f"{rel}: is not found")
                workflow_read_errors = True
                continue
            text, error = panel_spec.safe_read_text(root, path)
            if error:
                errors.append(error)
                workflow_read_errors = True
                continue
            problem = text_input_problem(rel, text)
            if problem:
                errors.append(problem)
                workflow_read_errors = True
                continue
            texts[rel] = text

    all_text = "\n".join(texts[rel] for rel in sorted(texts))

    for rel in sorted(texts):
        for ref in sorted(set(PATH_REF_RE.findall(texts[rel]))):
            parts = PurePosixPath(ref).parts
            if (
                ref.startswith("/")
                or "\\" in ref
                or ".." in parts
                or not parts
            ):
                errors.append(
                    f"{rel} runs '{ref}', but that file does not exist"
                )
                continue
            target = root / ref
            if panel_spec.has_symlink_component(root, target):
                errors.append(
                    f"{rel} runs '{ref}', but that path is a symlink; "
                    "refusing to read outside the repo"
                )
                continue
            if not target.is_file():
                errors.append(
                    f"{rel} runs '{ref}', but that file does not exist"
                )

    scripts_dir = root / "scripts"
    if panel_spec.has_symlink_component(root, scripts_dir):
        errors.append(
            "scripts: folder is a symlink; refusing to read outside the repo"
        )
    elif not scripts_dir.exists():
        errors.append("scripts/: folder is missing")
    elif not scripts_dir.is_dir():
        errors.append("scripts/: not a folder")
    elif panel_spec.is_unreadable_dir(scripts_dir):
        errors.append("scripts/: cannot read folder: permission denied")
    else:
        try:
            script_children = sorted(
                scripts_dir.iterdir(), key=lambda item: item.name
            )
        except OSError as exc:
            errors.append(
                f"scripts/: cannot read folder: {exc.strerror or exc}"
            )
            script_children = []
        for path in script_children:
            if not path.name.endswith(".py"):
                continue
            rel = f"scripts/{path.name}"
            file_error = check_single_python_file(root, path, rel)
            if file_error:
                errors.append(file_error)
                continue
            if path.name in NON_CHECK_SCRIPTS:
                continue
            if workflow_ok and not workflow_read_errors and rel not in all_text:
                errors.append(
                    f"{rel}: check file is not run by any workflow in "
                    ".github/workflows/"
                )

    tests_dir = root / "tests"
    test_files = []
    if panel_spec.has_symlink_component(root, tests_dir):
        errors.append(
            "tests: folder is a symlink; refusing to read outside the repo"
        )
    elif not tests_dir.exists():
        errors.append("tests/: folder is missing")
    elif not tests_dir.is_dir():
        errors.append("tests/: not a folder")
    elif panel_spec.is_unreadable_dir(tests_dir):
        errors.append("tests/: cannot read folder: permission denied")
    else:
        test_files = walk_test_files(root, tests_dir, errors)

    discover = any(
        "unittest" in line and "discover" in line and "tests" in line
        for line in all_text.splitlines()
    )
    for path, rel in test_files:
        file_error = check_single_python_file(root, path, rel)
        if file_error:
            errors.append(file_error)
            continue
        if rel in all_text:
            continue
        if discover and path.name.startswith("test") and path.suffix == ".py":
            continue
        if workflow_ok and not workflow_read_errors:
            errors.append(
                f"{rel}: test file is not run by any workflow in .github/workflows/"
            )

    if errors:
        for error in sorted(errors):
            print(f"Error: {error}")
        return 1
    print("OK: all check and test files are wired in workflows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
