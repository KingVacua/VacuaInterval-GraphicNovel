"""Tests for scripts/cinematic_check.py."""

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "cinematic_check.py"
sys.path.insert(0, str(REPO / "scripts"))
import panel_spec  # noqa: E402


def png_bytes(width, height):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    raw = (b"\x00" + bytes([128]) * (width * 3)) * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


def review_record():
    return {
        "panel": "p01",
        "page": 1,
        "script_shot": "Wide. TEST FIXTURE ONLY.",
        "shot": "wide",
        "angle": "eye level",
        "lens": "35mm",
        "proportions": "pass",
        "anatomy_notes": "TEST FIXTURE ONLY true.",
        "camera_notes": "matches the declared wide shot",
        "reviewer": "Buffy",
        "date": "2026-12-24",
        "result": "pass",
    }


class TestCinematicCheck(unittest.TestCase):
    def make_repo(self, record=None, prose="Wide. TEST FIXTURE ONLY."):
        temp = tempfile.TemporaryDirectory(prefix="cinematic-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "spec").mkdir()
        (root / "spec" / "cinematic_rules.json").write_text(
            (REPO / "spec" / "cinematic_rules.json").read_text(
                encoding="utf-8"
            ),
            encoding="utf-8",
        )
        script = (
            "## Page 1\n### Panel 1\n"
            f"- Shot / framing: {prose}\n"
            "- Action: TEST FIXTURE ONLY.\n"
            "- Caption:\n"
            "- Art notes: TEST FIXTURE ONLY.\n"
        )
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(script, encoding="utf-8")
        (root / "docs" / "art-review").mkdir(parents=True)
        records = [] if record is None else [record]
        (root / "docs" / "art-review" / "issue-01.json").write_text(
            json.dumps({"issue": "issue-01", "records": records}),
            encoding="utf-8",
        )
        (root / "panels" / "issue-01").mkdir(parents=True)
        width, height = panel_spec.panel_pixel_size(1)
        (root / "panels" / "issue-01" / "issue-01_p01_inks.png").write_bytes(
            png_bytes(width, height)
        )
        return root

    @staticmethod
    def run_check(root, args=()):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_clean_fixture_passes(self):
        root = self.make_repo(review_record())
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout, "ok (1 panels, 1 records, 0 problems)\n"
        )
        self.assertEqual(result.stderr, "")

    def test_missing_review_record_is_refused(self):
        root = self.make_repo(None)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error: p01: no review record", result.stdout)

    def test_prose_must_name_declared_shot(self):
        root = self.make_repo(review_record(), prose="Close. TEST FIXTURE ONLY.")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: p01: Shot / framing prose does not name declared shot 'wide'",
            result.stdout,
        )

    def test_wrong_panel_size_is_refused(self):
        root = self.make_repo(review_record())
        (root / "panels" / "issue-01" / "issue-01_p01_inks.png").write_bytes(
            png_bytes(64, 64)
        )
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error: p01: panel image is 64 x 64 pixels", result.stdout)

    def test_empty_repo_prints_ok_line(self):
        temp = tempfile.TemporaryDirectory(prefix="cinematic-empty-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout, "ok (0 panels, 0 records, 0 problems)\n"
        )

    def test_drawn_panel_needs_pass_while_undrawn_panel_stays_draft(self):
        record = review_record()
        record["result"] = "unset"
        root = self.make_repo(record)
        image = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
        data = image.read_bytes()
        image.unlink()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        image.write_bytes(data)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error: p01: result is 'unset', not pass", result.stdout)


if __name__ == "__main__":
    unittest.main()
