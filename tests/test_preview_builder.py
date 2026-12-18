"""Tests for scripts/build_preview.py, the read-only HTML preview builder."""

import base64
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILDER = REPO / "scripts" / "build_preview.py"
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zt9sAAAAASUVORK5CYII="
)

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
- Action: Placeholder action one.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

## Page 2
### Panel 1
- Shot / framing: Close shot
- Action: Placeholder action two.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Balloons: Placeholder lettering line.
"""


class TestPreviewBuilder(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script" / "issue-01").mkdir(parents=True)
        (root / "panels" / "issue-01").mkdir(parents=True)
        (root / "lettering").mkdir()
        (root / "script" / "issue-01" / "script.md").write_text(
            SCRIPT, encoding="utf-8"
        )
        (root / "panels" / "issue-01" / "issue-01_p01_inks.png").write_bytes(
            TINY_PNG
        )
        (root / "lettering" / "issue-01.md").write_text(LETTERING, encoding="utf-8")
        return root

    @staticmethod
    def run_builder(root, *args):
        return subprocess.run(
            [sys.executable, str(BUILDER), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_builds_one_html_for_two_page_sample(self):
        root = self.make_repo()
        sources = {
            path: path.read_bytes()
            for path in [
                root / "script" / "issue-01" / "script.md",
                root / "panels" / "issue-01" / "issue-01_p01_inks.png",
                root / "lettering" / "issue-01.md",
            ]
        }
        result = self.run_builder(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = root / "build" / "issue-01.html"
        self.assertTrue(output.is_file())
        text = output.read_text(encoding="utf-8")
        self.assertIn("Page 1", text)
        self.assertIn("Page 2", text)
        self.assertLess(text.index("Page 1"), text.index("Page 2"))
        self.assertIn("Panel 1", text)
        self.assertIn("Placeholder action one.", text)
        self.assertIn("Placeholder action two.", text)
        self.assertIn("Placeholder lettering line.", text)
        self.assertIn("<img", text)
        self.assertIn("../panels/issue-01/issue-01_p01_inks.png", text)
        self.assertIn("missing", text)
        for path, content in sources.items():
            self.assertEqual(path.read_bytes(), content, str(path))

    def test_build_all_issues(self):
        root = self.make_repo()
        result = self.run_builder(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((root / "build" / "issue-01.html").is_file())

    def test_bad_input_fails(self):
        root = self.make_repo()
        for bad in (
            "abc",
            "..",
            "../issue-01",
            "1/2",
            "-1",
            "issue-../x",
        ):
            result = self.run_builder(root, bad)
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("whole number", result.stdout, bad)
        self.assertFalse((root / "build").exists())
        result = self.run_builder(root, "99")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not found", result.stdout)
        self.assertFalse((root / "build" / "issue-99.html").exists())

    def test_cannot_create_build_folder_fails(self):
        root = self.make_repo()
        (root / "build").write_text("not a folder\n", encoding="utf-8")
        result = self.run_builder(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error: cannot create build/ folder", result.stdout)


if __name__ == "__main__":
    unittest.main()
