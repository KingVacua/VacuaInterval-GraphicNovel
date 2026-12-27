"""Tests for scripts/art_check.py, the panel art check."""

import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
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


def make_png(width, height):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    row = b"\x00" + b"\x00" * width
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def make_jpeg(width, height):
    sof = (
        b"\xff\xc0"
        + struct.pack(">HBHHB", 11, 8, height, width, 1)
        + b"\x01\x11\x00"
    )
    return b"\xff\xd8" + sof + b"\xff\xd9"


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
    def add_image(
        root,
        panel_index,
        stage="inks",
        subfolder=None,
        ext="png",
        size=None,
    ):
        folder = root / "panels" / "issue-01"
        if subfolder:
            folder = folder / subfolder
            folder.mkdir(parents=True, exist_ok=True)
        name = f"issue-01_p{panel_index:02d}_{stage}.{ext}"
        path = folder / name
        if size is None:
            size = {
                1: (1632, 1224),
                2: (1632, 1224),
                3: (3384, 2538),
            }.get(panel_index, (16, 12))
        width, height = size
        if ext == "png":
            path.write_bytes(make_png(width, height))
        elif ext in ("jpg", "jpeg"):
            path.write_bytes(make_jpeg(width, height))
        else:
            path.write_bytes(make_png(width, height))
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

    def test_valid_jpeg_passes(self):
        root = self.make_repo()
        self.add_image(root, 1, "inks", ext="jpg")
        self.add_image(root, 2, "inks", ext="jpeg")
        self.add_image(root, 3, "inks", ext="jpg")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_image_fails(self):
        root = self.make_repo()
        self.add_image(root, 1)
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 2", result.stdout)
        self.assertIn("missing panel image", result.stdout)
        self.assertIn("p02", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_draft_issue_missing_images_reported_without_crash(self):
        root = self.make_repo()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("missing panel image", result.stdout)
        self.assertIn("issue-01 page 1 panel 1", result.stdout)
        self.assertIn("issue-01 page 2 panel 1", result.stdout)
        self.assertIn("panel p01", result.stdout)
        self.assertIn("panel p03", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_wrong_width_fails_and_names_needed_size(self):
        root = self.make_repo()
        self.add_image(root, 1, size=(1600, 1200))
        self.add_image(root, 2)
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 1", result.stdout)
        self.assertIn("image is 1600 x 1200 pixels", result.stdout)
        self.assertIn("needs 1632 x 1224 pixels", result.stdout)
        self.assertIn("p01", result.stdout)

    def test_wrong_height_fails_and_names_needed_size(self):
        root = self.make_repo()
        self.add_image(root, 1)
        self.add_image(root, 2, size=(1632, 1200))
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 2", result.stdout)
        self.assertIn("needs 1632 x 1224 pixels", result.stdout)

    def test_below_minimum_size_fails(self):
        root = self.make_repo()
        self.add_image(root, 1)
        self.add_image(root, 2, size=(800, 600))
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 2", result.stdout)
        self.assertIn("below minimum 1000 x 750 pixels", result.stdout)

    def test_corrupt_png_fails(self):
        root = self.make_repo()
        path = self.add_image(root, 1)
        path.write_bytes(b"not a png")
        self.add_image(root, 2)
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 1", result.stdout)
        self.assertIn("not a valid PNG or JPEG", result.stdout)

    def test_corrupt_jpeg_fails(self):
        root = self.make_repo()
        path = self.add_image(root, 1, ext="jpg")
        path.write_bytes(b"\xff\xd8broken")
        self.add_image(root, 2)
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a valid PNG or JPEG", result.stdout)

    def test_other_file_type_fails(self):
        root = self.make_repo()
        self.add_image(root, 1, ext="psd")
        self.add_image(root, 2)
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 1", result.stdout)
        self.assertIn("must be a valid PNG or JPEG", result.stdout)

    def test_gif_file_type_fails(self):
        root = self.make_repo()
        self.add_image(root, 1, ext="gif")
        self.add_image(root, 2)
        self.add_image(root, 3)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 1", result.stdout)
        self.assertIn("must be a valid PNG or JPEG", result.stdout)
        self.assertIn("not '.gif'", result.stdout)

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

    def test_partly_drawn_issue_allows_missing_unreviewed_panel(self):
        root = self.make_repo()
        self.add_image(root, 1)
        self.add_image(root, 3)
        review_dir = root / "docs" / "art-review"
        review_dir.mkdir(parents=True)
        review = review_dir / "issue-01.json"
        records = [
            {"panel": "p01", "result": "pass"},
            {"panel": "p02", "result": "unset"},
            {"panel": "p03", "result": "pass"},
        ]
        review.write_text(
            json.dumps({"issue": "issue-01", "records": records}),
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("missing panel image", result.stdout)
        self.assertIn("p02", result.stdout)
        records[1]["result"] = "pass"
        review.write_text(
            json.dumps({"issue": "issue-01", "records": records}),
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("missing panel image", result.stdout)


if __name__ == "__main__":
    unittest.main()
