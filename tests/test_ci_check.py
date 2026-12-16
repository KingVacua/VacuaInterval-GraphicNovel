"""Tests for scripts/ci_check.py, the repository integrity check."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "ci_check.py"


class TestCiCheck(unittest.TestCase):
    @staticmethod
    def run_git(root, *args):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)

    @staticmethod
    def run_check(root):
        return subprocess.run(
            [sys.executable, str(CHECK)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.run_git(root, "init", "-q")
        roles = {
            "roles": {"founder": {"title": "Owner", "perms": ["*"]}},
            "members": {"owner": {"role": "founder"}},
        }
        (root / "roles.json").write_text(json.dumps(roles), encoding="utf-8")
        (root / ".gitattributes").write_text("*.png filter=lfs diff=lfs merge=lfs -text\n", encoding="utf-8")
        (root / "README.md").write_text("# Test\n", encoding="utf-8")
        self.run_git(root, "add", "-A")
        return root

    def test_clean_repository_passes(self):
        root = self.make_repo()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_conflict_marker_fails(self):
        root = self.make_repo()
        marker = "<<<<<<<" + " HEAD\n"
        (root / "notes.md").write_text("# Notes\n\n" + marker, encoding="utf-8")
        self.run_git(root, "add", "-A")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("unresolved merge conflict markers", result.stdout)


if __name__ == "__main__":
    unittest.main()
