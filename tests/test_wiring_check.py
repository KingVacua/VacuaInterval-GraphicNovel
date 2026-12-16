"""Tests for scripts/wiring_check.py, the CI wiring check."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "wiring_check.py"


class TestWiringCheck(unittest.TestCase):
    def make_repo(self, ci_text):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / "scripts").mkdir()
        (root / "tests").mkdir()
        (root / ".github" / "workflows" / "ci.yml").write_text(
            ci_text, encoding="utf-8"
        )
        (root / "scripts" / "check_a.py").write_text("print('OK')\n", encoding="utf-8")
        (root / "scripts" / "new_issue.py").write_text(
            "print('tool')\n", encoding="utf-8"
        )
        (root / "tests" / "test_ok.py").write_text("# test\n", encoding="utf-8")
        return root

    @staticmethod
    def run_check(root):
        return subprocess.run(
            [sys.executable, str(CHECK)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def good_ci():
        return (
            "name: ci\n"
            "jobs:\n"
            "  checks:\n"
            "    steps:\n"
            "      - run: python scripts/check_a.py\n"
            "      - run: python -m unittest discover -s tests -v\n"
        )

    def test_wired_repo_passes(self):
        root = self.make_repo(self.good_ci())
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unwired_checker_fails(self):
        root = self.make_repo(self.good_ci())
        (root / "scripts" / "extra_check.py").write_text("print('OK')\n", encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("scripts/extra_check.py", result.stdout)
        self.assertIn("not run by", result.stdout)

    def test_missing_referenced_file_fails(self):
        ci = self.good_ci().replace(
            "scripts/check_a.py", "scripts/check_a.py\n      - run: python scripts/gone.py"
        )
        root = self.make_repo(ci)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("scripts/gone.py", result.stdout)
        self.assertIn("does not exist", result.stdout)

    def test_unwired_test_file_fails(self):
        root = self.make_repo(self.good_ci())
        (root / "tests" / "helper.py").write_text("# helper\n", encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("tests/helper.py", result.stdout)
        self.assertIn("not run by", result.stdout)


if __name__ == "__main__":
    unittest.main()
