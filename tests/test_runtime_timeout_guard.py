"""Hardening tests for the in-process helper time limits added in B75."""

import ast
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
TIMEOUT_ENVS = (
    "DOC_TRUTH_COMMAND_TIMEOUT",
    "PRINT_CHECK_HELPER_TIMEOUT",
    "ISSUE_READY_TOOL_TIMEOUT",
    "READY_DIGEST_TIMEOUT",
    "BOOK_REHEARSAL_STEP_TIMEOUT",
    "CHECK_ALL_RULE_TIMEOUT",
    "CANON_ARCHIVE_URL",
    "VACUAINTERVAL_ARCHIVE_URL",
)
WRAPPER_LIMITS = {
    "print_check.py": 2,
    "issue_ready.py": 1,
    "ready_digest.py": 1,
    "book_rehearsal.py": 1,
    "doc_truth_check.py": 1,
}
SLOW_HELPER = "import time\ntime.sleep(60)\n"
SWALLOW_ONCE = (
    "import time\n"
    "try:\n"
    "    time.sleep(60)\n"
    "except BaseException:\n"
    "    pass\n"
)
SWALLOW_FOREVER = (
    "import time\n"
    "while True:\n"
    "    try:\n"
    "        time.sleep(60)\n"
    "    except BaseException:\n"
    "        pass\n"
)
STUB_OK = {
    "page_proof_check.py": "ok (0 pages, 0 panels, 0 gaps)\n",
    "proof_sheet.py": "ok (0 pages, 0 panels, 0 pages not ready)\n",
    "spread_check.py": "ok (0 pages, 0 spreads, 0 filler pages)\n",
    "build_pdf.py": "ok (0 issues, 0 pages written)\n",
    "pdf_check.py": "ok (0 pages, 0 matched pages, 0 problems)\n",
}
CANON_STUB = (
    "def collect_script_references(root, errors):\n"
    "    return []\n"
    "\n"
    "\n"
    "def main():\n"
    "    print('ok (0 references)')\n"
    "    return 0\n"
)
MINIMAL_SCRIPT = "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT\n"


def timeout_guard_problems(scripts_dir):
    """Return one line per wrapper that lost its shared time limit."""
    problems = []
    scripts_dir = Path(scripts_dir)
    for name, minimum in WRAPPER_LIMITS.items():
        path = scripts_dir / name
        if not path.is_file():
            problems.append(f"{name}: missing wrapper")
            continue
        text = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(text, filename=name)
        except SyntaxError as exc:
            problems.append(f"{name}: invalid syntax: {exc.msg}")
            continue
        calls = 0
        raw_signal = False
        imported_time_limit = False
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "timeout_guard"
            ):
                if any(alias.name == "time_limit" for alias in node.names):
                    imported_time_limit = True
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "time_limit":
                calls += 1
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "signal"
                and func.attr in ("setitimer", "signal", "alarm")
            ):
                raw_signal = True
        if not imported_time_limit:
            problems.append(
                f"{name}: does not import time_limit from timeout_guard"
            )
        if calls < minimum:
            problems.append(
                f"{name}: needs {minimum} time_limit call(s), found {calls}"
            )
        if raw_signal:
            problems.append(f"{name}: still uses its own signal timer")
    return problems


class TestRuntimeTimeoutGuard(unittest.TestCase):
    def make_dir(self):
        temp = tempfile.TemporaryDirectory(prefix="b76-")
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def make_repo(self):
        root = self.make_dir() / "repo"
        shutil.copytree(
            REPO,
            root,
            ignore=shutil.ignore_patterns(
                ".git",
                "__pycache__",
                "*.pyc",
                "build",
                "proofs",
            ),
        )
        return root

    @staticmethod
    def run_script(root, script_rel, args=(), env_extra=None, timeout=20):
        env = os.environ.copy()
        for key in TIMEOUT_ENVS:
            env.pop(key, None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(root / script_rel), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )

    @staticmethod
    def timeout_lines(result):
        return [
            line.strip()
            for line in result.stdout.splitlines()
            if "timed out" in line
        ]

    def test_nested_time_limit_keeps_outer_deadline_and_restores_it(self):
        spec = importlib.util.spec_from_file_location(
            "timeout_guard_under_test", SCRIPTS / "timeout_guard.py"
        )
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        started = time.monotonic()
        with guard.time_limit(0.2, "Error: outer timed out") as outer:
            with guard.time_limit(5.0, "Error: inner timed out") as inner:
                time.sleep(2)
        elapsed = time.monotonic() - started
        self.assertTrue(outer.expired)
        self.assertFalse(inner.expired)
        self.assertLess(elapsed, 1.2)

        started = time.monotonic()
        with guard.time_limit(0.3, "Error: outer timed out") as outer:
            with guard.time_limit(0.05, "Error: inner timed out") as inner:
                time.sleep(0.01)
            self.assertFalse(inner.expired)
            time.sleep(1)
        elapsed = time.monotonic() - started
        self.assertTrue(outer.expired)
        self.assertLess(elapsed, 1.2)

    def make_doc_repo(self):
        root = self.make_dir() / "docrepo"
        (root / "docs").mkdir(parents=True)
        (root / "scripts").mkdir()
        (root / "tests").mkdir()
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / "docs" / "GUIDE.md").write_text("# Guide\n", encoding="utf-8")
        for name in (
            "doc_truth_check.py",
            "panel_spec.py",
            "layout_sheet.py",
            "safe_write.py",
            "timeout_guard.py",
        ):
            shutil.copy2(SCRIPTS / name, root / "scripts" / name)
        (root / "scripts" / "tool.py").write_text(SLOW_HELPER, encoding="utf-8")
        (root / "scripts" / "check_all.py").write_text(
            "def build_checks():\n"
            "    return [('one', []), ('two', []), ('three', [])]\n",
            encoding="utf-8",
        )
        (root / "tests" / "test_sample.py").write_text(
            "import unittest\n\n"
            "class TestSample(unittest.TestCase):\n"
            "    def test_a(self):\n        pass\n"
            "    def test_b(self):\n        pass\n",
            encoding="utf-8",
        )
        (root / ".github" / "workflows" / "ci.yml").write_text(
            "name: ci\n", encoding="utf-8"
        )
        (root / "README.md").write_text(
            "# Test Repo\n\n"
            "See `docs/GUIDE.md`.\n\n"
            "Run `python scripts/tool.py`.\n\n"
            "This repo has 2 tests and runs 3 checks.\n",
            encoding="utf-8",
        )
        return root

    def test_doc_truth_slow_swallow_and_stuck_helpers_stop_in_budget(self):
        root = self.make_doc_repo()
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/doc_truth_check.py",
            env_extra={"DOC_TRUTH_COMMAND_TIMEOUT": "0.2"},
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(len(self.timeout_lines(result)), 1, text)
        self.assertIn("timed out on --help now", result.stdout)
        self.assertLess(elapsed, 2.5)

        root = self.make_doc_repo()
        (root / "scripts" / "tool.py").write_text(
            SWALLOW_ONCE, encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/doc_truth_check.py",
            env_extra={"DOC_TRUTH_COMMAND_TIMEOUT": "0.2"},
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(len(self.timeout_lines(result)), 1, text)
        self.assertIn("timed out on --help now", result.stdout)
        self.assertLess(elapsed, 2.5)

        root = self.make_doc_repo()
        (root / "scripts" / "tool.py").write_text(
            SWALLOW_FOREVER, encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/doc_truth_check.py",
            env_extra={"DOC_TRUTH_COMMAND_TIMEOUT": "0.2"},
            timeout=5,
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 124, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(
            result.stdout.strip(),
            "Error: scripts/tool.py: timed out on --help after 0.2 seconds",
        )
        self.assertLess(elapsed, 2.0)

    def test_print_check_regular_and_handoff_helpers_stop_in_budget(self):
        root = self.make_repo()
        (root / "scripts" / "page_proof_check.py").write_text(
            SLOW_HELPER, encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/print_check.py",
            args=("--rules-only",),
            env_extra={"PRINT_CHECK_HELPER_TIMEOUT": "0.2"},
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(
            lines,
            ["Error: scripts/page_proof_check.py timed out after 0.2 seconds"],
            result.stdout,
        )
        self.assertLess(elapsed, 2.5)

        root = self.make_repo()
        for name, line in STUB_OK.items():
            (root / "scripts" / name).write_text(
                "def main():\n"
                f"    print({line!r})\n"
                "    return 0\n",
                encoding="utf-8",
            )
        (root / "scripts" / "print_handoff.py").write_text(
            SLOW_HELPER, encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/print_check.py",
            args=("--rules-only",),
            env_extra={"PRINT_CHECK_HELPER_TIMEOUT": "0.2"},
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(
            lines[-1],
            "Error: handoff build timed out after 0.2 seconds",
            result.stdout,
        )
        self.assertEqual(len(self.timeout_lines(result)), 1, text)
        self.assertLess(elapsed, 2.5)

    def test_issue_ready_slow_checker_ends_as_unknown_in_budget(self):
        root = self.make_dir() / "issuerepo"
        (root / "scripts").mkdir(parents=True)
        for name in ("issue_ready.py", "safe_write.py", "timeout_guard.py"):
            shutil.copy2(SCRIPTS / name, root / "scripts" / name)
        (root / "scripts" / "issue_script_check.py").write_text(
            SLOW_HELPER, encoding="utf-8"
        )
        (root / "scripts" / "canon_ref_check.py").write_text(
            CANON_STUB, encoding="utf-8"
        )
        (root / "script" / "issue-01").mkdir(parents=True)
        (root / "script" / "issue-01" / "script.md").write_text(
            MINIMAL_SCRIPT, encoding="utf-8"
        )
        (root / "docs").mkdir()
        (root / "docs" / "CANON-BASELINE.json").write_text(
            "{}\n", encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/issue_ready.py",
            args=("--issue", "issue-01"),
            env_extra={"ISSUE_READY_TOOL_TIMEOUT": "0.2"},
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(
            len(
                [
                    line
                    for line in result.stdout.splitlines()
                    if line.startswith("script: unknown:")
                ]
            ),
            1,
            text,
        )
        self.assertIn(
            "script: unknown: scripts/issue_script_check.py timed out "
            "after 0.2 seconds",
            result.stdout,
        )
        self.assertTrue(
            all(
                "scripts/issue_script_check.py timed out after 0.2 seconds"
                in line
                for line in self.timeout_lines(result)
            ),
            text,
        )
        self.assertLess(elapsed, 2.5)

    def test_ready_digest_outer_deadline_is_not_reset_by_issue_ready(self):
        root = self.make_repo()
        (root / "script" / "issue-01").mkdir(parents=True, exist_ok=True)
        (root / "script" / "issue-01" / "script.md").write_text(
            MINIMAL_SCRIPT, encoding="utf-8"
        )
        (root / "scripts" / "issue_script_check.py").write_text(
            SLOW_HELPER, encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/ready_digest.py",
            env_extra={"READY_DIGEST_TIMEOUT": "0.2"},
            timeout=5,
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(
            lines,
            ["Error: scripts/issue_ready.py timed out after 0.2 seconds"],
            result.stdout,
        )
        self.assertLess(elapsed, 2.5)

        root = self.make_repo()
        (root / "script" / "issue-01").mkdir(parents=True, exist_ok=True)
        (root / "script" / "issue-01" / "script.md").write_text(
            MINIMAL_SCRIPT, encoding="utf-8"
        )
        (root / "scripts" / "issue_ready.py").write_text(
            SLOW_HELPER, encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/ready_digest.py",
            env_extra={"READY_DIGEST_TIMEOUT": "0.2"},
            timeout=5,
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(
            lines,
            ["Error: scripts/issue_ready.py timed out after 0.2 seconds"],
            result.stdout,
        )
        self.assertLess(elapsed, 2.5)

    def test_book_rehearsal_step_stops_in_budget(self):
        root = self.make_repo()
        (root / "scripts" / "continuity_check.py").write_text(
            SLOW_HELPER, encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_script(
            root,
            "scripts/book_rehearsal.py",
            args=("--break", "lettering"),
            env_extra={"BOOK_REHEARSAL_STEP_TIMEOUT": "0.2"},
            timeout=20,
        )
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        self.assertIn("FAIL continuity check", result.stdout)
        self.assertEqual(len(self.timeout_lines(result)), 1, text)
        self.assertIn(
            "Error: scripts/continuity_check.py timed out after 0.2 seconds",
            result.stdout,
        )
        self.assertLess(elapsed, 15)

    def test_every_wrapper_uses_the_shared_time_limit(self):
        self.assertEqual(timeout_guard_problems(SCRIPTS), [])

    def test_break_removing_a_time_limit_fails_the_guard(self):
        root = self.make_dir() / "scripts"
        shutil.copytree(
            SCRIPTS, root, ignore=shutil.ignore_patterns("__pycache__")
        )
        path = root / "issue_ready.py"
        text = path.read_text(encoding="utf-8")
        changed = text.replace(
            "with time_limit(timeout, message) as limit:",
            "with contextlib.nullcontext() as limit:",
        )
        self.assertNotEqual(changed, text)
        path.write_text(changed, encoding="utf-8")
        problems = timeout_guard_problems(root)
        self.assertTrue(
            any(problem.startswith("issue_ready.py:") for problem in problems),
            problems,
        )

        path = root / "issue_ready.py"
        path.write_text(
            text.replace(
                "from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402",
                "from timeout_guard import TimeoutUnavailable  # noqa: E402",
            ).replace(
                "with time_limit(timeout, message) as limit:",
                "with contextlib.nullcontext() as limit:",
            ),
            encoding="utf-8",
        )
        problems = timeout_guard_problems(root)
        self.assertTrue(
            any(
                "does not import time_limit from timeout_guard" in item
                for item in problems
            ),
            problems,
        )


if __name__ == "__main__":
    unittest.main()
