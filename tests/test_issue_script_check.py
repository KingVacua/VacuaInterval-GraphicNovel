"""Tests for scripts/issue_script_check.py, the issue folder check."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "issue_script_check.py"

GOOD_SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 2
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Page 1
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

### Panel 2
- Shot / framing: Close shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

## Page 2
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""


class TestIssueScriptCheck(unittest.TestCase):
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
        (root / "script").mkdir()
        (root / "script" / "README.md").write_text("# Scripts\n", encoding="utf-8")
        return root

    def add_issue(self, root, text, name="issue-01"):
        issue = root / "script" / name
        issue.mkdir(parents=True, exist_ok=True)
        (issue / "script.md").write_text(text, encoding="utf-8")
        return issue

    def test_good_issue_passes(self):
        root = self.make_repo()
        self.add_issue(root, GOOD_SCRIPT)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_empty_folder_and_template_pass(self):
        root = self.make_repo()
        (root / "script" / "_ISSUE_TEMPLATE.md").write_text(
            GOOD_SCRIPT, encoding="utf-8"
        )
        (root / "script" / "issue-01").mkdir()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_file_fails(self):
        root = self.make_repo()
        issue = root / "script" / "issue-01"
        issue.mkdir()
        (issue / "notes.md").write_text("# Notes\n", encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01", result.stdout)
        self.assertIn("missing required file 'script.md'", result.stdout)

    def test_missing_heading_fails(self):
        root = self.make_repo()
        self.add_issue(root, GOOD_SCRIPT.replace("## Summary\n", ""))
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01", result.stdout)
        self.assertIn("missing required section '## Summary'", result.stdout)

    def test_panel_number_gap_fails(self):
        root = self.make_repo()
        bad = GOOD_SCRIPT.replace("### Panel 2\n", "### Panel 3\n")
        self.add_issue(root, bad)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "issue-01 page 1: panel number gap: expected panel 2, found panel 3",
            result.stdout,
        )

    def test_panel_number_repeat_fails(self):
        root = self.make_repo()
        parts = GOOD_SCRIPT.split("## Page 2")
        parts[0] = parts[0].replace("### Panel 2\n", "### Panel 1\n", 1)
        self.add_issue(root, "## Page 2".join(parts))
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "issue-01 page 1: repeated panel number 1", result.stdout
        )

    def test_empty_panel_fails(self):
        root = self.make_repo()
        bad = GOOD_SCRIPT.replace("Placeholder summary.", "Placeholder summary.")
        start = bad.index("### Panel 2")
        end = bad.index("## Page 2")
        empty_panel = (
            "### Panel 2\n"
            "- Shot / framing:\n"
            "- Action:\n"
            "- Caption:\n"
            "- Dialogue (CHARACTER):\n"
            "- SFX:\n"
            "- Art notes:\n\n"
        )
        self.add_issue(root, bad[:start] + empty_panel + bad[end:])
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "issue-01 page 1 panel 2: panel is empty", result.stdout
        )

    def test_page_number_gap_fails(self):
        root = self.make_repo()
        bad = GOOD_SCRIPT.replace("## Page 2", "## Page 3")
        self.add_issue(root, bad)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 3: page number gap", result.stdout)

    def test_bad_root_refused(self):
        root = self.make_repo()
        for bad in ("..", "../outside", "sub/dir", "-x", "a\\b"):
            result = subprocess.run(
                [sys.executable, str(CHECK), bad],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("invalid path", result.stdout, bad)


if __name__ == "__main__":
    unittest.main()
