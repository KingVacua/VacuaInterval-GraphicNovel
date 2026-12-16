"""Tests for scripts/art_check.py, the panel art check."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "art_check.py"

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


class TestArtCheck(unittest.TestCase):
    def make_repo(self, with_script=True):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        (root / "panels").mkdir()
        if with_script:
            issue_dir = root / "script" / "issue-01"
            issue_dir.mkdir()
            (issue_dir / "script.md").write_text(SCRIPT, encoding="utf-8")
            (root / "panels" / "issue-01").mkdir()
        return root

    @staticmethod
    def add_image(root, panel_index, stage="inks", subfolder=None):
        folder = root / "panels" / "issue-01"
        if subfolder:
            folder = folder / subfolder
            folder.mkdir(parents=True, exist_ok=True)
        name = f"issue-01_p{panel_index:02d}_{stage}.png"
        path = folder / name
        path.write_bytes(b"placeholder")
        return path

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
        self.add_image(root, 1, "pencils")
        self.add_image(root, 2, "inks", subfolder="inks")
        self.add_image(root, 3, "colors")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_missing_image_fails(self):
        root = self.make_repo()
        self.add_image(root, 1)
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 2", result.stdout)
        self.assertIn("missing panel image", result.stdout)
        self.assertIn("p02", result.stdout)

    def test_extra_image_fails(self):
        root = self.make_repo()
        self.add_image(root, 1)
        self.add_image(root, 2)
        self.add_image(root, 3)
        self.add_image(root, 4)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01", result.stdout)
        self.assertIn("extra panel image", result.stdout)
        self.assertIn("p04", result.stdout)

    def test_empty_folders_pass(self):
        root = self.make_repo(with_script=False)
        (root / "panels" / "issue-01").mkdir()
        (root / "script" / "issue-01").mkdir()
        (root / "panels" / "README.md").write_text("# Panels\n", encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_final_issue_needs_colors_image(self):
        root = self.make_repo()
        script_file = root / "script" / "issue-01" / "script.md"
        script_file.write_text(
            SCRIPT.replace("Status: script", "Status: final"), encoding="utf-8"
        )
        self.add_image(root, 1, "pencils")
        self.add_image(root, 2, "inks")
        self.add_image(root, 3, "inks")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 2", result.stdout)
        self.assertIn("missing colors image", result.stdout)
        self.assertIn("final", result.stdout)

    def test_final_issue_with_colors_passes(self):
        root = self.make_repo()
        script_file = root / "script" / "issue-01" / "script.md"
        script_file.write_text(
            SCRIPT.replace("Status: script", "Status: final"), encoding="utf-8"
        )
        self.add_image(root, 1, "colors")
        self.add_image(root, 2, "inks")
        self.add_image(root, 2, "colors")
        self.add_image(root, 3, "colors")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
