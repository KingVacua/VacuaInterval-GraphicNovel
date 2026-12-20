"""Tests for scripts/print_check.py, the print rules and page checks."""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PRINT_CHECK = REPO / "scripts" / "print_check.py"


def png_chunk(kind, data):
    crc = zlib.crc32(kind + data) & 0xFFFFFFFF
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", crc)
    )


def make_png(
    width,
    height,
    pixel=(0, 0, 0),
    color_type=2,
    border=None,
    border_px=0,
    alpha=255,
):
    if color_type == 2:
        channels = 3
        row_pixel = bytes(pixel)
        border_pixel = bytes(border) if border is not None else None
    elif color_type == 6:
        channels = 4
        row_pixel = bytes(pixel) + bytes([alpha])
        border_pixel = bytes(border) + bytes([alpha]) if border is not None else None
    else:
        channels = 1
        row_pixel = bytes([pixel[0]])
        border_pixel = bytes([border[0]]) if border is not None else None
    row = row_pixel * width
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        if border_pixel is not None and (
            y < border_px or y >= height - border_px
        ):
            raw.extend(border_pixel * width)
        elif border_pixel is not None:
            raw.extend(
                border_pixel * border_px
                + row[channels * border_px : channels * (width - border_px)]
                + border_pixel * border_px
            )
        else:
            raw.extend(row)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0),
        )
        + png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + png_chunk(b"IEND", b"")
    )


def make_jpeg(width, height, components=3):
    payload = struct.pack(">BHHB", 8, height, width, components)
    payload += b"".join(
        struct.pack(">BBB", index + 1, 0x11, 0) for index in range(components)
    )
    sof = b"\xff\xc0" + struct.pack(">H", len(payload) + 2) + payload
    return b"\xff\xd8" + sof + b"\xff\xd9"


PASS_PNG = make_png(2063, 3132)
PASS_JPEG = make_jpeg(2063, 3132)


class TestPrintCheck(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "spec").mkdir()
        shutil.copy(
            REPO / "spec" / "print_rules.json",
            root / "spec" / "print_rules.json",
        )
        shutil.copy(
            REPO / "spec" / "panel_rules.json",
            root / "spec" / "panel_rules.json",
        )
        return root

    @staticmethod
    def run_check(root, *args):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, str(PRINT_CHECK), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def write_page(root, name, data):
        path = root / "pages" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    @staticmethod
    def write_sheet(root, pages):
        path = root / "build" / "spec" / "issue-01.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"issue": "issue-01", "pages": pages}),
            encoding="utf-8",
        )
        return path

    @staticmethod
    def sheet_page(number, panel_count=2):
        return {
            "page": number,
            "panels": [
                {
                    "panel": index,
                    "id": f"p{index:02d}",
                    "shape": "full width" if index == 1 else "half width",
                }
                for index in range(1, panel_count + 1)
            ],
        }

    def assert_one_error(self, result, needle):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, text)
        self.assertTrue(lines[0].startswith("Error: "), text)
        self.assertIn(needle, lines[0])

    def test_clean_png_passes(self):
        root = self.make_repo()
        self.write_page(root, "page-01.png", PASS_PNG)
        result = self.run_check(root, "pages/page-01.png")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn(
            "OK: print check passed for 1 page image(s)", result.stdout
        )
        self.assertNotIn("Warning:", result.stdout)

    def test_clean_jpeg_passes(self):
        root = self.make_repo()
        self.write_page(root, "page-01.jpg", PASS_JPEG)
        result = self.run_check(root, "pages/page-01.jpg")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "OK: print check passed for 1 page image(s)", result.stdout
        )

    def test_refuses_too_few_pixels_per_inch(self):
        root = self.make_repo()
        self.write_page(root, "page-01.png", make_png(400, 608))
        result = self.run_check(root, "pages/page-01.png")
        self.assert_one_error(
            result,
            "does not reach the required 300 pixels per inch (ppi)",
        )
        self.assertNotIn("OK:", result.stdout)

    def test_refuses_no_bleed_area(self):
        root = self.make_repo()
        self.write_page(root, "page-01.png", make_png(1988, 3057))
        result = self.run_check(root, "pages/page-01.png")
        self.assert_one_error(result, "no bleed area")
        self.assertNotIn("OK:", result.stdout)

    def test_refuses_art_that_does_not_reach_trim(self):
        root = self.make_repo()
        page = make_png(
            2063,
            3132,
            pixel=(0, 0, 0),
            border=(255, 255, 255),
            border_px=80,
        )
        self.write_page(root, "page-01.png", page)
        result = self.run_check(root, "pages/page-01.png")
        self.assert_one_error(result, "art does not reach the trim")
        self.assertNotIn("OK:", result.stdout)

    def test_refuses_transparent_art_border(self):
        root = self.make_repo()
        page = make_png(
            2063,
            3132,
            pixel=(0, 0, 0),
            color_type=6,
            border=(0, 0, 0),
            border_px=80,
            alpha=0,
        )
        self.write_page(root, "page-01.png", page)
        result = self.run_check(root, "pages/page-01.png")
        self.assert_one_error(result, "art does not reach the trim")

    def test_refuses_wrong_page_shape(self):
        root = self.make_repo()
        self.write_page(root, "page-01.png", make_png(1000, 1000))
        result = self.run_check(root, "pages/page-01.png")
        self.assert_one_error(result, "sides do not match the page shape")

    def test_refuses_unreadable_image(self):
        root = self.make_repo()
        self.write_page(root, "page-01.png", b"not an image")
        result = self.run_check(root, "pages/page-01.png")
        self.assert_one_error(result, "not a readable image")

    def test_refuses_wrong_extension(self):
        root = self.make_repo()
        self.write_page(root, "page-01.txt", b"not an image")
        result = self.run_check(root, "pages/page-01.txt")
        self.assert_one_error(result, "not a readable image")

    def test_refuses_symlink_page(self):
        root = self.make_repo()
        target = root / "outside.png"
        target.write_bytes(PASS_JPEG)
        link = root / "pages" / "page-01.png"
        link.parent.mkdir(parents=True)
        link.symlink_to(target)
        result = self.run_check(root, "pages/page-01.png")
        self.assert_one_error(result, "path is a symlink")
        self.assertNotIn("OK:", result.stdout)

    def test_refuses_symlink_in_folder_with_no_partial_report(self):
        root = self.make_repo()
        self.write_page(root, "folder/page-01.jpg", PASS_JPEG)
        link = root / "pages" / "folder" / "page-02.jpg"
        link.symlink_to(root / "outside.jpg")
        result = self.run_check(root, "pages/folder")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn("path is a symlink", result.stdout)
        self.assertNotIn("OK:", result.stdout)
        self.assertNotIn("Warning:", result.stdout)

    def test_refuses_one_bad_page_in_folder_with_no_partial_report(self):
        root = self.make_repo()
        self.write_page(root, "folder/page-01.jpg", PASS_JPEG)
        self.write_page(root, "folder/page-02.png", b"broken")
        result = self.run_check(root, "pages/folder")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn("not a readable image", result.stdout)
        self.assertNotIn("OK:", result.stdout)
        self.assertNotIn("Page count:", result.stdout)

    def test_warns_page_above_size_cap_and_still_passes(self):
        root = self.make_repo()
        self.write_page(root, "page-01.jpg", make_jpeg(4200, 6400))
        result = self.run_check(root, "pages/page-01.jpg")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Warning: pages/page-01.jpg: page is above the size cap: "
            "image is 4200 x 6400 pixels, cap is 4130 x 6265 pixels",
            result.stdout,
        )
        self.assertIn("OK: print check passed", result.stdout)

    def test_warns_wrong_colour_space_and_still_passes(self):
        root = self.make_repo()
        self.write_page(root, "page-01.jpg", make_jpeg(2063, 3132, 4))
        result = self.run_check(root, "pages/page-01.jpg")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Warning: pages/page-01.jpg: wrong colour space: "
            "image is CMYK, required is RGB",
            result.stdout,
        )
        self.assertIn("OK: print check passed", result.stdout)

    def test_warns_panel_boxes_inside_safe_margin(self):
        root = self.make_repo()
        rules_path = root / "spec" / "panel_rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["safe_margin"] = {"value": 2, "unit": "rem"}
        rules_path.write_text(json.dumps(rules), encoding="utf-8")
        self.write_page(root, "page-01.jpg", PASS_JPEG)
        self.write_sheet(root, [self.sheet_page(1)])
        result = self.run_check(
            root, "--sheet", "1", "pages/page-01.jpg"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Warning: pages/page-01.jpg: Page 1 Panel 1 (p01) panel boxes "
            "from the layout sheet land inside the 2 rem safe margin",
            result.stdout,
        )
        self.assertIn("OK: print check passed", result.stdout)

    def test_no_safe_margin_warning_when_panel_boxes_are_outside_margin(self):
        root = self.make_repo()
        self.write_page(root, "page-01.jpg", PASS_JPEG)
        self.write_sheet(root, [self.sheet_page(1)])
        result = self.run_check(
            root, "--sheet", "issue-01", "pages/page-01.jpg"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("safe margin", result.stdout)
        self.assertNotIn("Warning:", result.stdout)

    def test_sheet_page_count_matches(self):
        root = self.make_repo()
        self.write_page(root, "page-01.jpg", PASS_JPEG)
        self.write_page(root, "page-02.jpg", PASS_JPEG)
        self.write_sheet(
            root, [self.sheet_page(1), self.sheet_page(2)]
        )
        result = self.run_check(root, "--sheet", "1", "pages")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Page count: 2 page image(s); sheet issue-01: 2 page(s)",
            result.stdout,
        )
        self.assertNotIn("page count differs", result.stdout)
        self.assertIn(
            "OK: print check passed for 2 page image(s)", result.stdout
        )

    def test_sheet_page_count_mismatch_warns_and_still_passes(self):
        root = self.make_repo()
        self.write_page(root, "page-01.jpg", PASS_JPEG)
        self.write_sheet(root, [self.sheet_page(1), self.sheet_page(2)])
        result = self.run_check(root, "--sheet", "1", "pages")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Page count: 1 page image(s); sheet issue-01: 2 page(s)",
            result.stdout,
        )
        self.assertIn(
            "Warning: page count differs: 1 page image(s); "
            "sheet issue-01 says 2 page(s)",
            result.stdout,
        )
        self.assertIn("OK: print check passed for 1 page image(s)", result.stdout)

    def test_rules_only_passes_with_no_page_images(self):
        root = self.make_repo()
        self.assertFalse((root / "pages").exists())
        result = self.run_check(root, "--rules-only")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn(
            "OK: print rules passed (no page images checked)", result.stdout
        )

    def test_bad_print_rules_fail_plainly(self):
        root = self.make_repo()
        rules_path = root / "spec" / "print_rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["required_ppi"] = 0
        rules_path.write_text(json.dumps(rules), encoding="utf-8")
        result = self.run_check(root, "--rules-only")
        self.assert_one_error(
            result, "spec/print_rules.json: required_ppi must be a number"
        )
        self.assertNotIn("OK:", result.stdout)

    def test_missing_sheet_fails_plainly(self):
        root = self.make_repo()
        self.write_page(root, "page-01.jpg", PASS_JPEG)
        result = self.run_check(
            root, "--sheet", "1", "pages/page-01.jpg"
        )
        self.assert_one_error(result, "build/spec/issue-01.json")
        self.assertNotIn("OK:", result.stdout)


if __name__ == "__main__":
    unittest.main()
