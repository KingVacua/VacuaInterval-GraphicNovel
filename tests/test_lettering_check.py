"""Tests for scripts/lettering_check.py, the lettering check."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "lettering_check.py"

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
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

### Panel 2
- Shot / framing: Close shot
- Action: Placeholder action.
- Caption: Placeholder caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes:

### Panel 3
- Shot / framing: Close shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER): Placeholder line.
- SFX: Placeholder sound.
- Art notes:

## Page 2
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER): Placeholder line.
- SFX:
- Art notes:

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

LETTERING = """# Lettering: issue-01

## Page 1
### Panel 2
- Captions: Placeholder caption.

### Panel 3
- Balloons: Placeholder line.
- SFX: Placeholder sound.

## Page 2
### Panel 1
- Balloons: Placeholder line.
"""


class TestLetteringCheck(unittest.TestCase):
    def make_repo(self, script=SCRIPT, lettering=LETTERING, issue="issue-01"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        (root / "lettering").mkdir()
        if script is not None:
            issue_dir = root / "script" / issue
            issue_dir.mkdir()
            (issue_dir / "script.md").write_text(script, encoding="utf-8")
        if lettering is not None:
            (root / "lettering" / f"{issue}.md").write_text(
                lettering, encoding="utf-8"
            )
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

    def test_matching_issue_passes(self):
        root = self.make_repo()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_missing_entry_fails(self):
        root = self.make_repo()
        lettering = LETTERING.replace(
            "### Panel 3\n- Balloons: Placeholder line.\n"
            "- SFX: Placeholder sound.\n\n",
            "",
        )
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 3", result.stdout)
        self.assertIn("missing lettering entry", result.stdout)

    def test_missing_lettering_file_fails(self):
        root = self.make_repo(lettering=None)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 2", result.stdout)
        self.assertIn("missing lettering entry", result.stdout)

    def test_entry_for_nonexistent_panel_fails(self):
        root = self.make_repo()
        lettering = LETTERING + "\n### Panel 9\n- Balloons: Placeholder extra.\n"
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 2 panel 9", result.stdout)
        self.assertIn("does not exist", result.stdout)

    def test_entry_for_panel_without_lettering_fails(self):
        root = self.make_repo()
        lettering = LETTERING.replace(
            "## Page 1\n", "## Page 1\n### Panel 1\n- Balloons: Placeholder extra.\n\n", 1
        )
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 1", result.stdout)
        self.assertIn("extra lettering entry", result.stdout)

    def test_empty_folders_pass(self):
        root = self.make_repo(script=None, lettering=None)
        (root / "script" / "issue-01").mkdir()
        (root / "lettering" / "README.md").write_text("# Lettering\n", encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
