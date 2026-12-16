"""Tests for scripts/new_issue.py, the issue folder scaffolder."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
NEW_ISSUE = REPO / "scripts" / "new_issue.py"
ISSUE_CHECK = REPO / "scripts" / "issue_script_check.py"
TEMPLATE = REPO / "script" / "_ISSUE_TEMPLATE.md"


class TestNewIssue(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        shutil.copyfile(TEMPLATE, root / "script" / "_ISSUE_TEMPLATE.md")
        return root

    @staticmethod
    def run_tool(root, *args):
        return subprocess.run(
            [sys.executable, str(NEW_ISSUE), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_new_folder_passes_checker(self):
        root = self.make_repo()
        result = self.run_tool(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        script_file = root / "script" / "issue-01" / "script.md"
        self.assertTrue(script_file.is_file())
        text = script_file.read_text(encoding="utf-8")
        self.assertIn("# Issue 01", text)
        self.assertIn("## Summary", text)
        self.assertIn("## Continuity checks", text)
        self.assertNotIn("## Page", text)
        check = subprocess.run(
            [sys.executable, str(ISSUE_CHECK)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("passed all checks", check.stdout)

    def test_existing_number_refused(self):
        root = self.make_repo()
        first = self.run_tool(root, "1")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        script_file = root / "script" / "issue-01" / "script.md"
        original = script_file.read_text(encoding="utf-8")
        second = self.run_tool(root, "1")
        self.assertEqual(second.returncode, 1)
        self.assertIn("already exists", second.stdout)
        self.assertIn("script/issue-01", second.stdout)
        self.assertIn("refusing to overwrite", second.stdout)
        self.assertEqual(script_file.read_text(encoding="utf-8"), original)

    def test_existing_empty_folder_refused(self):
        root = self.make_repo()
        (root / "script" / "issue-02").mkdir()
        result = self.run_tool(root, "2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("already exists", result.stdout)
        self.assertIn("script/issue-02", result.stdout)
        self.assertFalse((root / "script" / "issue-02" / "script.md").exists())

    def test_bad_number_refused(self):
        root = self.make_repo()
        for bad in (
            "abc",
            "1.5",
            "-1",
            "-x",
            "0",
            "..",
            "../outside",
            "1/2",
            "issue/01",
            "..\\outside",
        ):
            result = self.run_tool(root, bad)
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("whole number", result.stdout, bad)
        self.assertEqual(list((root / "script").glob("issue-*")), [])

    def test_bad_number_writes_nothing_outside(self):
        root = self.make_repo()
        before = sorted(p.name for p in root.iterdir())
        result = self.run_tool(root, "../outside-issue")
        self.assertEqual(result.returncode, 1)
        self.assertIn("whole number", result.stdout)
        self.assertEqual(sorted(p.name for p in root.iterdir()), before)

    def test_two_digit_folder_name(self):
        root = self.make_repo()
        result = self.run_tool(root, "7")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((root / "script" / "issue-07" / "script.md").is_file())


if __name__ == "__main__":
    unittest.main()
