"""Tests for scripts/panel_spec.py, the panel pixel size spec printer."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "panel_spec.py"

SCRIPT_TEXT = """# Issue 01: ZZZ_HIDDEN_TITLE

## Page 1
### Panel 1
- Caption: ZZZ_HIDDEN_CAPTION
### Panel 2
- Dialogue: ZZZ_HIDDEN_LINE
## Page 2
### Panel 1
- Caption: fake
### Panel 2
- Caption: fake
### Panel 3
- Caption: fake
## Page 3
### Panel 1
- Caption: fake
## Page 4
### Panel 1
- Caption: fake
### Panel 2
- Caption: fake
### Panel 3
- Caption: fake
### Panel 4
- Caption: fake
"""


class TestPanelSpec(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def make_script(self, root, text=SCRIPT_TEXT):
        script_dir = root / "script" / "issue-01"
        script_dir.mkdir(parents=True)
        path = script_dir / "script.md"
        path.write_text(text, encoding="utf-8")
        return path

    @staticmethod
    def run_spec(cwd, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_sizes_follow_page_panel_count(self):
        root = self.make_temp()
        self.make_script(root)
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = result.stdout
        self.assertIn("Panel art spec for issue-01", text)
        self.assertIn(
            "Page 1 Panel 1 (panel p01): 1632 x 1224 pixels", text
        )
        self.assertIn(
            "Page 1 Panel 2 (panel p02): 1632 x 1224 pixels", text
        )
        self.assertIn(
            "Page 2 Panel 1 (panel p03): 1048 x 786 pixels", text
        )
        self.assertIn(
            "Page 2 Panel 3 (panel p05): 1048 x 786 pixels", text
        )
        self.assertIn(
            "Page 3 Panel 1 (panel p06): 3384 x 2538 pixels", text
        )
        self.assertIn(
            "Page 4 Panel 4 (panel p10): 1048 x 786 pixels", text
        )
        self.assertIn("1000 x 750", text)

    def test_output_has_no_story_text(self):
        root = self.make_temp()
        self.make_script(root)
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for token in (
            "ZZZ_HIDDEN_TITLE",
            "ZZZ_HIDDEN_CAPTION",
            "ZZZ_HIDDEN_LINE",
        ):
            self.assertNotIn(token, result.stdout)

    def test_help_is_harmless(self):
        root = self.make_temp()
        result = self.run_spec(root, "--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("scripts/panel_spec.py", result.stdout)

    def test_missing_script_fails(self):
        root = self.make_temp()
        (root / "script").mkdir()
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/issue-01/script.md is not found", result.stdout)

    def test_missing_script_folder_fails(self):
        root = self.make_temp()
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/: folder is missing", result.stdout)

    def test_script_with_no_panels_fails(self):
        root = self.make_temp()
        self.make_script(root, "# Issue 01: empty\n\n## Page 1\n")
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("has no scripted panels", result.stdout)

    def test_no_issues_prints_ok(self):
        root = self.make_temp()
        (root / "script").mkdir()
        result = self.run_spec(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK: no issues to spec", result.stdout)

    def test_path_argument_works(self):
        root = self.make_temp()
        self.make_script(root)
        result = self.run_spec(root, "script/issue-01/script.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Panel art spec for issue-01", result.stdout)


if __name__ == "__main__":
    unittest.main()
