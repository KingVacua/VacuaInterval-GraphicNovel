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

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from panel_spec import has_symlink_component, safe_read_text  # noqa: E402

TEST_COUNT_TOLERANCE = 2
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
    input_errors = []
    markdown = []
    workflows = []
    wiki_root = root / ".github" / "workflows"
    if wiki_root.exists() and not wiki_root.is_dir():
        if wiki_root.is_symlink():
            input_errors.append(
                ".github/workflows: path is a symlink; "
                "refusing to read outside the repository"
            )
        else:
            input_errors.append(".github/workflows: not a folder")
    try:
        for dirpath, dirnames, filenames in os.walk(
            root, topdown=True, followlinks=False
        ):
            current = Path(dirpath)
            rel_dir = current.relative_to(root)
            keep = []
            for name in sorted(dirnames):
                child = current / name
                rel = (rel_dir / name).as_posix()
                if ignored(rel_dir / name):
                    continue
                if child.is_symlink():
                    input_errors.append(
                        f"{rel}: path is a symlink; "
                        "refusing to read outside the repository"
                    )
                    continue
                if name.lower().endswith(".md"):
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
    return sources, sorted(set(input_errors))


def placeholder(token):
    if PLACEHOLDER_RE.search(token):
        return True
    if token.startswith(EXAMPLE_PREFIXES):
        return True
    return False


def actual_test_count(root, input_errors):
    tests_dir = root / "tests"
    if not tests_dir.is_dir():
        return 0
    count = 0
    for path in sorted(tests_dir.rglob("test*.py")):
        rel = path.relative_to(root)
        shown = rel.as_posix()
        if has_symlink_component(root, rel):
            input_errors.append(
                f"{shown}: path is a symlink; refusing to read outside the repo"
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
                f"{shown}: invalid Python syntax: {message} (line {exc.lineno})"
            )
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    count += 1
    return count


def clean_text(text, root):
    if len(text) > MAX_COMMAND_OUTPUT:
        return None
    if any(
        (ord(char) < 32 and char not in "\n\r\t") or ord(char) == 127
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
        return None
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
            return [name for name, _ in checks], None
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
    ci_file = root / ".github" / "workflows" / "ci.yml"
    if ci_file.is_file():
        text = ci_file.read_text(encoding="utf-8", errors="replace")
        found = set(
            re.findall(r"scripts/[A-Za-z0-9_./-]+_check\.py", text)
        )
        return len(found), ".github/workflows/ci.yml"
    return 0, "this repo"


def check_table_problems(root, expected, load_problem):
    if load_problem:
        return []
    doc = root / CHECKS_DOC_REL
    if not doc.is_file():
        return []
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
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("DOC_TRUTH_COMMAND_TIMEOUT", None)
    try:
        run = subprocess.run(
            [sys.executable, str(script), "--help"],
            cwd=root,
            env=env,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        result = ("timeout", 0, "")
        cache[script_rel] = result
        return result
    except OSError as exc:
        result = (
            "error",
            0,
            f"{script_rel}: could not run: {exc.strerror or 'cannot run'}",
        )
        cache[script_rel] = result
        return result
    raw = (run.stdout or b"") + (b"\n" + run.stderr if run.stderr else b"")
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
        result = ("crash", run.returncode, detail)
        cache[script_rel] = result
        return result
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    detail = " ".join(lines[:1])
    if len(detail) > 300:
        detail = detail[:300] + " ..."
    if run.returncode != 0:
        result = ("ran", run.returncode, detail)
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
    input_errors = []
    problems = []
    cache = {}
    test_count = actual_test_count(root, input_errors)
    names, load_problem = actual_check_names(root)
    if load_problem:
        problems.append(load_problem)
    if names is not None:
        check_count, check_source = len(names), "scripts/check_all.py"
    else:
        check_count, check_source = actual_check_count(root)
    sources, source_errors = doc_sources(root)
    input_errors.extend(source_errors)
    for path_rel, text in sources:
        rel = path_rel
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
    problems.extend(check_table_problems(root, names, load_problem))
    input_errors = sorted(set(input_errors))
    return input_errors, problems


class DocError(Exception):
    """Bad command line arguments."""


class PlainArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise DocError(message)


def main():
    parser = PlainArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="repository root")
    argv = sys.argv[1:]
    if any(arg in ("-h", "--help") for arg in argv) and argv not in (
        ["-h"],
        ["--help"],
    ):
        print("Error: unknown arguments: " + " ".join(argv))
        return 1
    try:
        args = parser.parse_args()
    except DocError as exc:
        print(f"Error: {exc}")
        return 1
    raw = args.root
    if not raw or not raw.strip():
        print("Error: repo root is empty")
        return 1
    if ".." in Path(raw).parts:
        print(f"Error: repo root {raw} is outside the repository")
        return 1
    root_path = Path(raw)
    if root_path.is_symlink():
        print(
            f"Error: repo root {raw}: path is a symlink; "
            "refusing to read outside the repository"
        )
        return 1
    if not root_path.exists():
        print(f"Error: repo root {root_path} does not exist")
        return 1
    if not root_path.is_dir():
        print(f"Error: repo root {root_path} is not a folder")
        return 1
    try:
        root = root_path.resolve()
    except (OSError, RuntimeError):
        print(f"Error: repo root {root_path} cannot be resolved")
        return 1
    try:
        command_timeout()
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1
    try:
        input_errors, problems = check_docs(root)
    except OSError as exc:
        print(f"Error: cannot read repository: {exc.strerror or 'cannot read'}")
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
    print("OK: doc truth passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
