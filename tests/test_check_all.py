"""Tests for scripts/check_all.py, the single entry point."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK_ALL = REPO / "scripts" / "check_all.py"

SCRIPT_NAMES = (
    "ci_check.py",
    "wiring_check.py",
    "issue_script_check.py",
    "canon_ref_check.py",
    "canon_sources_check.py",
    "lettering_check.py",
    "art_check.py",
    "roles_check.py",
    "build_preview.py",
    "book_summary.py",
    "readiness.py",
    "issue_status.py",
    "backup_roundtrip_check.py",
    "doc_truth_check.py",
    "print_check.py",
    "spec_drift_check.py",
    "page_plan_check.py",
    "continuity_check.py",
    "book_rehearsal.py",
    "lfs_check.py",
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
    "preflight.py",
    "check_write_safety.py",
)


class TestCheckAll(unittest.TestCase):
    def make_repo(self, failing=None, failing_test=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "scripts").mkdir()
        (root / "tests").mkdir()
        for name in SCRIPT_NAMES:
            if name == failing:
                content = "import sys\nprint('ERROR: broken check')\nsys.exit(1)\n"
            else:
                content = "print('OK')\n"
            (root / "scripts" / name).write_text(content, encoding="utf-8")
        if failing_test:
            test_text = (
                "import unittest\n\n"
                "class TestFail(unittest.TestCase):\n"
                "    def test_fail(self):\n"
                "        self.assertEqual(1, 2)\n"
            )
        else:
            test_text = (
                "import unittest\n\n"
                "class TestOk(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        pass\n"
            )
        (root / "tests" / "test_ok.py").write_text(test_text, encoding="utf-8")
        return root

    @staticmethod
    def run_all(root, env_extra=None):
        env = os.environ.copy()
        env.pop("CHECK_ALL_SKIP_TESTS", None)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(CHECK_ALL)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def load_checks(self, root):
        spec = importlib.util.spec_from_file_location(
            "check_all_under_test", CHECK_ALL
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        old = os.getcwd()
        try:
            os.chdir(root)
            return module.build_checks()
        finally:
            os.chdir(old)

    def test_all_checks_pass(self):
        root = self.make_repo()
        result = self.run_all(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS repo integrity", result.stdout)
        self.assertIn("PASS tests", result.stdout)
        self.assertIn("OK: all 15 checks passed", result.stdout)

    def test_failing_check_is_named_and_output_shown(self):
        root = self.make_repo(failing="lettering_check.py")
        result = self.run_all(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL lettering", result.stdout)
        self.assertIn("ERROR: broken check", result.stdout)
        self.assertIn("FAILED: 1 check(s) failed: lettering", result.stdout)

    def test_failing_test_suite_fails_tests_check(self):
        root = self.make_repo(failing_test=True)
        result = self.run_all(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL tests (exit 1)", result.stdout)
        self.assertIn("FAILED: 1 check(s) failed: tests", result.stdout)
        self.assertIn("AssertionError", result.stdout)

    def test_skip_tests_marker_skips_only_tests_step(self):
        root = self.make_repo(failing_test=True)
        normal = self.run_all(root)
        self.assertEqual(normal.returncode, 1, normal.stdout + normal.stderr)
        self.assertIn("FAIL tests", normal.stdout)
        result = self.run_all(root, {"CHECK_ALL_SKIP_TESTS": "1"})
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertIn("SKIP tests (CHECK_ALL_SKIP_TESTS=1)", result.stdout)
        self.assertNotIn("PASS tests", result.stdout)
        self.assertNotIn("FAIL tests", result.stdout)
        pass_names = [
            line[5:].strip()
            for line in result.stdout.splitlines()
            if line.startswith("PASS ")
        ]
        self.assertEqual(len(pass_names), 14, result.stdout)
        checks = self.load_checks(root)
        self.assertEqual(len(checks), 15)
        self.assertEqual([name for name, _command in checks][-1], "tests")
        self.assertIn(
            "OK: 14 of 15 checks passed "
            "(tests skipped by CHECK_ALL_SKIP_TESTS=1)",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
