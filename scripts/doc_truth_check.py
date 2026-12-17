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
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

TEST_COUNT_TOLERANCE = 2
COMMAND_TIMEOUT = 30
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


def ignored(rel):
    for part in rel.parts:
        if part in ("__pycache__", "build"):
            return True
        if part.startswith(".") and part != ".github":
            return True
    return False


def doc_sources(root):
    """Return (relative path, lines) pairs for Markdown docs and YAML comments."""
    sources = []
    md_files = [
        path
        for path in root.rglob("*.md")
        if path.is_file() and not ignored(path.relative_to(root))
    ]
    for path in sorted(md_files, key=lambda p: p.relative_to(root).as_posix()):
        sources.append(
            (path, path.read_text(encoding="utf-8", errors="replace"))
        )
    workflow_dir = root / ".github" / "workflows"
    if workflow_dir.is_dir():
        for path in sorted(workflow_dir.glob("*.yml")):
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            kept = []
            for number, line in enumerate(lines, start=1):
                if line.strip().startswith("#"):
                    kept.append((number, line))
                else:
                    kept.append((number, ""))
            sources.append((path, "\n".join(text for _, text in kept)))
    return sources


def placeholder(token):
    if PLACEHOLDER_RE.search(token):
        return True
    if token.startswith(EXAMPLE_PREFIXES):
        return True
    return False


def actual_test_count(root):
    tests_dir = root / "tests"
    if not tests_dir.is_dir():
        return 0
    count = 0
    for path in sorted(tests_dir.rglob("test*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    count += 1
    return count


def actual_check_names(root):
    check_all = root / "scripts" / "check_all.py"
    if check_all.is_file():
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
                return [name for name, _ in checks]
        except Exception:
            pass
    return None


def actual_check_count(root):
    names = actual_check_names(root)
    if names is not None:
        return len(names), "scripts/check_all.py"
    ci_file = root / ".github" / "workflows" / "ci.yml"
    if ci_file.is_file():
        text = ci_file.read_text(encoding="utf-8", errors="replace")
        found = set(
            re.findall(r"scripts/[A-Za-z0-9_./-]+_check\.py", text)
        )
        return len(found), ".github/workflows/ci.yml"
    return 0, "this repo"


def check_table_problems(root):
    doc = root / CHECKS_DOC_REL
    if not doc.is_file():
        return []
    expected = actual_check_names(root)
    if expected is None:
        return [
            f"{CHECKS_DOC_REL}: cannot check its table now: "
            "scripts/check_all.py is missing or has no build_checks"
        ]
    text = doc.read_text(encoding="utf-8", errors="replace")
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


def run_help(root, script_rel, cache):
    if script_rel in cache:
        return cache[script_rel]
    script = root / script_rel
    if not script.is_file():
        result = ("missing", 0, "")
        cache[script_rel] = result
        return result
    try:
        run = subprocess.run(
            [sys.executable, str(script), "--help"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
        detail = (run.stderr or run.stdout).strip().splitlines()
        detail = detail[0] if detail else ""
        result = ("ran", run.returncode, detail)
    except subprocess.TimeoutExpired:
        result = ("timeout", 0, "")
    except OSError as exc:
        result = ("error", 0, str(exc))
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
            "which does not exist now"
        )
    elif state == "timeout":
        problems.append(
            f"{rel}:{line_no}: command '{command}' timed out on --help now"
        )
    elif state == "error":
        problems.append(
            f"{rel}:{line_no}: command '{command}' could not run: "
            f"{detail} now"
        )
    elif code != 0:
        suffix = f" ({detail})" if detail else ""
        problems.append(
            f"{rel}:{line_no}: command '{command}' fails its harmless --help "
            f"run with exit {code}{suffix} now"
        )


def check_file(root, token, rel, line_no, problems):
    if "/" in token:
        if token.startswith(".github/workflows/") or token.endswith(
            (".yml", ".yaml")
        ):
            return
        first = token.split("/", 1)[0]
        if not (root / first).is_dir():
            return
        if not (root / token).is_file():
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which does not exist now"
            )
        return
    lower = token.lower()
    if lower.endswith(".yml") or lower.endswith(".yaml"):
        return
    if lower.endswith(".py"):
        matches = [
            path
            for path in root.rglob("*.py")
            if ".git" not in path.relative_to(root).parts
            and path.name == token
        ]
        if not matches:
            problems.append(
                f"{rel}:{line_no}: names script '{token}', which does not exist now"
            )
        return
    if lower.endswith(".json") or lower.endswith(".sh"):
        if not (root / token).is_file():
            problems.append(
                f"{rel}:{line_no}: names file '{token}', which does not exist now"
            )
        return


def check_workflow(root, token, rel, line_no, problems):
    if token.startswith(".github/workflows/"):
        path = root / token
        shown = token
    elif "/" not in token and token.endswith((".yml", ".yaml")):
        path = root / ".github" / "workflows" / token
        shown = f".github/workflows/{token}"
    else:
        return
    if not path.is_file():
        problems.append(
            f"{rel}:{line_no}: names workflow '{token}', but {shown} "
            "does not exist now"
        )


def check_docs(root):
    problems = []
    cache = {}
    test_count = actual_test_count(root)
    check_count, check_source = actual_check_count(root)
    for path, text in doc_sources(root):
        rel = path.relative_to(root).as_posix()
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
                    check_command(root, command, rel, line_no, problems, cache)

            for match in FILE_RE.finditer(line):
                token = match.group(1).rstrip(".,;:)")
                if placeholder(token):
                    continue
                if token.endswith((".yml", ".yaml")):
                    check_workflow(root, token, rel, line_no, problems)
                else:
                    check_file(root, token, rel, line_no, problems)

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
    problems.extend(check_table_problems(root))
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="repository root")
    args = parser.parse_args()
    root = Path(args.root)
    if not root.is_absolute():
        root = Path.cwd() / root
    if not root.is_dir():
        print(f"Error: repo root {root} does not exist")
        return 1
    root = root.resolve()
    problems = check_docs(root)
    if problems:
        print(f"{len(problems)} problem(s):")
        for problem in problems:
            print(" -", problem)
        return 1
    print("OK: doc truth passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
