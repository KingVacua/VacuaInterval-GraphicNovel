"""Tests for scripts/layout_sheet.py, the page layout sheet builder."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "layout_sheet.py"


class TestLayoutSheet(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def make_script(self, root, text):
        script_dir = root / "script" / "issue-01"
        script_dir.mkdir(parents=True)
        script_path = script_dir / "script.md"
        script_path.write_text(text, encoding="utf-8")
        return script_path

    @staticmethod
    def run_sheet(cwd, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def panel_count(html_text):
        return len(re.findall(r'<article class="panel">', html_text))

    def test_three_panels_produce_three_boxes_in_order(self):
        root = self.make_temp()
        self.make_script(
            root,
            "# Issue 01: Test\n\n"
            "## Page 1\n"
            "### Panel 1\n- Caption: fake\n- Dialogue: fake\n\n"
            "### Panel 2\n- Caption:\n- Dialogue: fake\n\n"
            "### Panel 3\n- Caption:\n- Dialogue:\n\n"
            "## Continuity checks\n",
        )
        out_path = root / "out.html"
        result = self.run_sheet(root, "1", "--output", str(out_path))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = out_path.read_text(encoding="utf-8")
        self.assertEqual(self.panel_count(text), 3)
        self.assertEqual(text.count('class="art"'), 3)
        first = text.index("Panel 1")
        second = text.index("Panel 2")
        third = text.index("Panel 3")
        self.assertLess(first, second)
        self.assertLess(second, third)
        self.assertIn("Caption", text)
        self.assertIn("Line", text)
        self.assertIn("Page 1 of 1", text)

    def test_sample_mode_produces_two_pages(self):
        root = self.make_temp()
        out_path = root / "sample.html"
        result = self.run_sheet(root, "--sample", "--output", str(out_path))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = out_path.read_text(encoding="utf-8")
        self.assertIn("Sample layout, no story", text)
        self.assertEqual(text.count('<section class="page">'), 2)
        self.assertIn("Page 1 of 2", text)
        self.assertIn("Page 2 of 2", text)
        sections = re.findall(
            r'<section class="page">(.*?)</section>', text, re.S
        )
        self.assertEqual(len(sections), 2)
        self.assertEqual(
            [self.panel_count(section) for section in sections], [3, 4]
        )

    def test_panel_number_gap_still_renders_and_says_so(self):
        root = self.make_temp()
        self.make_script(
            root,
            "# Issue 01: Test\n\n"
            "## Page 1\n"
            "### Panel 1\n- Caption:\n- Dialogue:\n\n"
            "### Panel 3\n- Caption:\n- Dialogue:\n",
        )
        out_path = root / "gap.html"
        result = self.run_sheet(root, "1", "--output", str(out_path))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = out_path.read_text(encoding="utf-8")
        self.assertEqual(self.panel_count(text), 2)
        self.assertIn("Panel 1", text)
        self.assertIn("Panel 3", text)
        self.assertIn(
            "Panel number gap: expected Panel 2, found Panel 3.", text
        )

    def test_no_outside_file_referenced(self):
        root = self.make_temp()
        out_path = root / "sample.html"
        result = self.run_sheet(root, "--sample", "--output", str(out_path))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = out_path.read_text(encoding="utf-8").lower()
        for needle in (
            "<script",
            "<link",
            "<img",
            "<iframe",
            "src=",
            "href=",
            "url(",
            "@import",
            "http://",
            "https://",
            "file:",
        ):
            self.assertNotIn(needle, text)

    def test_no_story_text_from_script_or_canon_folders(self):
        root = self.make_temp()
        self.make_script(
            root,
            "# Issue 01: ZZZ_HIDDEN_TITLE\n\n"
            "Canon references: ZZZ_HIDDEN_CANON\n\n"
            "## Page 1\n"
            "### Panel 1\n"
            "- Caption: ZZZ_HIDDEN_CAPTION\n"
            "- Dialogue: ZZZ_HIDDEN_LINE\n",
        )
        out_path = root / "out.html"
        result = self.run_sheet(root, "1", "--output", str(out_path))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = out_path.read_text(encoding="utf-8")
        for token in (
            "ZZZ_HIDDEN_TITLE",
            "ZZZ_HIDDEN_CANON",
            "ZZZ_HIDDEN_CAPTION",
            "ZZZ_HIDDEN_LINE",
        ):
            self.assertNotIn(token, text)

        for name in ("canon", "story-bible", "characters", "factions"):
            folder = REPO / name
            if not folder.is_dir():
                continue
            for path in folder.rglob("*"):
                if not path.is_file():
                    continue
                try:
                    content = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for line in content.splitlines():
                    stripped = line.strip()
                    if len(stripped) >= 12:
                        self.assertNotIn(stripped, text, path)


if __name__ == "__main__":
    unittest.main()
