"""Tests for scripts/book_summary.py, the empty-repo honesty summary."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SUMMARY = REPO / "scripts" / "book_summary.py"

SCRIPT = """# Issue 01: Placeholder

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

### Panel 2
- Shot / framing: Close shot
- Action: Placeholder action.

## Page 2
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Balloons: Placeholder.

### Panel 2
- SFX: Placeholder.
"""


class TestBookSummary(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        (root / "panels").mkdir()
        (root / "lettering").mkdir()
        return root

    @staticmethod
    def run_summary(root):
        return subprocess.run(
            [sys.executable, str(SUMMARY)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_empty_repo_reports_zero_and_passes(self):
        root = self.make_repo()
        result = self.run_summary(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Summary: 0 issues, 0 pages, 0 panels scripted, "
            "0 panels with art, 0 panels with lettering.",
            result.stdout,
        )

    def test_counts_issues_pages_panels_art_lettering(self):
        root = self.make_repo()
        issue_dir = root / "script" / "issue-01"
        issue_dir.mkdir()
        (issue_dir / "script.md").write_text(SCRIPT, encoding="utf-8")
        panels_dir = root / "panels" / "issue-01"
        panels_dir.mkdir(parents=True)
        (panels_dir / "issue-01_p01_inks.png").write_bytes(b"placeholder")
        (root / "lettering" / "issue-01.md").write_text(LETTERING, encoding="utf-8")
        result = self.run_summary(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Summary: 1 issue, 2 pages, 3 panels scripted, "
            "1 panel with art, 2 panels with lettering.",
            result.stdout,
        )

    def test_page_count_mismatch_fails_with_clear_line(self):
        root = self.make_repo()
        issue_dir = root / "script" / "issue-01"
        issue_dir.mkdir()
        (issue_dir / "script.md").write_text(
            SCRIPT.replace("Page count: 2", "Page count: 99"),
            encoding="utf-8",
        )
        result = self.run_summary(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "script/issue-01/script.md: Page count line says 99 page(s), "
            "but the script has 2 page(s)",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
