#!/usr/bin/env python3
"""Check that workflows run every check and test file, and only existing files."""
import re
import sys
from pathlib import Path

# Helper tools, not checks. They are covered by tests.
NON_CHECK_SCRIPTS = {"new_issue.py", "panel_spec.py"}
PATH_REF_RE = re.compile(r"(?:scripts|tests)/[A-Za-z0-9_./-]+\.py")


def main():
    root = Path(".")
    workflow_dir = root / ".github" / "workflows"
    ci_file = workflow_dir / "ci.yml"
    if not ci_file.is_file():
        print("Error: .github/workflows/ci.yml is missing")
        sys.exit(1)
    workflow_files = sorted(workflow_dir.glob("*.yml"))
    texts = {}
    for path in workflow_files:
        rel = path.relative_to(root).as_posix()
        texts[rel] = path.read_text(encoding="utf-8", errors="replace")
    all_text = "\n".join(texts.values())
    errors = []

    for rel, text in texts.items():
        for ref in sorted(set(PATH_REF_RE.findall(text))):
            if not (root / ref).is_file():
                errors.append(
                    f"{rel} runs '{ref}', but that file does not exist"
                )

    scripts_dir = root / "scripts"
    if scripts_dir.is_dir():
        for path in sorted(scripts_dir.glob("*.py")):
            if path.name in NON_CHECK_SCRIPTS:
                continue
            rel = f"scripts/{path.name}"
            if rel not in all_text:
                errors.append(
                    f"{rel}: check file is not run by any workflow in "
                    ".github/workflows/"
                )

    tests_dir = root / "tests"
    test_files = sorted(tests_dir.rglob("*.py")) if tests_dir.is_dir() else []
    discover = any(
        "unittest" in line and "discover" in line and "tests" in line
        for line in all_text.splitlines()
    )
    for path in test_files:
        rel = path.relative_to(root).as_posix()
        if rel in all_text:
            continue
        if discover and path.name.startswith("test") and path.suffix == ".py":
            continue
        errors.append(
            f"{rel}: test file is not run by any workflow in .github/workflows/"
        )

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        sys.exit(1)
    print("OK: all check and test files are wired in workflows")


if __name__ == "__main__":
    main()
