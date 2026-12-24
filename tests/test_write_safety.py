"""Tests for scripts/safe_write.py and scripts/check_write_safety.py."""

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import safe_write  # noqa: E402


class TestSafeWrite(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "repo"
        self.root.mkdir()

    def assert_no_temps(self, folder):
        leftovers = [
            path.name
            for path in folder.iterdir()
            if path.name.endswith(".tmp")
        ]
        self.assertEqual(leftovers, [])

    def test_helper_happy_path_text_and_bytes(self):
        (self.root / "notes").mkdir()
        safe_write.write_text(self.root, "notes/a.txt", "hello\n")
        self.assertEqual(
            (self.root / "notes" / "a.txt").read_text(encoding="utf-8"),
            "hello\n",
        )
        self.assert_no_temps(self.root / "notes")
        old = self.root / "notes" / "a.txt"
        old.chmod(0o640)
        safe_write.write_text(self.root, "notes/a.txt", "new\n")
        self.assertEqual(old.read_text(encoding="utf-8"), "new\n")
        self.assertEqual(stat.S_IMODE(old.stat().st_mode), 0o640)
        safe_write.write_bytes(
            self.root, "notes/a.bin", b"\x00\xff", mode=0o644,
            preserve_mode=False
        )
        self.assertEqual((self.root / "notes" / "a.bin").read_bytes(), b"\x00\xff")
        self.assertEqual(
            stat.S_IMODE((self.root / "notes" / "a.bin").stat().st_mode),
            0o644,
        )
        self.assert_no_temps(self.root / "notes")

    def test_temp_cleaned_on_replace_and_fsync_failure(self):
        folder = self.root / "out"
        folder.mkdir()
        target = folder / "data.txt"
        target.write_text("old\n", encoding="utf-8")
        with mock.patch.object(
            safe_write.os, "replace", side_effect=OSError("disk full")
        ):
            with self.assertRaises(safe_write.SafeWriteError) as caught:
                safe_write.write_text(self.root, "out/data.txt", "new\n")
        self.assertIn("disk full", str(caught.exception))
        self.assertEqual(target.read_text(encoding="utf-8"), "old\n")
        self.assert_no_temps(folder)
        with mock.patch.object(
            safe_write.os, "fsync", side_effect=OSError("fsync failed")
        ):
            with self.assertRaises(safe_write.SafeWriteError) as caught:
                safe_write.write_text(self.root, "out/data.txt", "newer\n")
        self.assertIn("fsync failed", str(caught.exception))
        self.assertEqual(target.read_text(encoding="utf-8"), "old\n")
        self.assert_no_temps(folder)

    def test_symlink_target_refused(self):
        real = self.root / "real.txt"
        real.write_text("keep\n", encoding="utf-8")
        link = self.root / "link.txt"
        link.symlink_to(real)
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "link.txt", "changed\n")
        self.assertIn("symlink", str(caught.exception))
        self.assertEqual(real.read_text(encoding="utf-8"), "keep\n")
        self.assert_no_temps(self.root)

    def test_outside_repo_path_refused(self):
        outside = self.base / "outside.txt"
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, outside, "nope\n")
        self.assertIn("outside", str(caught.exception))
        self.assertFalse(outside.exists())
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "../escape.txt", "nope\n")
        self.assertIn("outside", str(caught.exception))
        self.assertFalse((self.base / "escape.txt").exists())

    def test_missing_folder_refused(self):
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "missing/data.txt", "nope\n")
        self.assertIn("folder does not exist", str(caught.exception))
        self.assertFalse((self.root / "missing").exists())

    def test_read_only_target_and_folder_refused(self):
        folder = self.root / "out"
        folder.mkdir()
        target = folder / "data.txt"
        target.write_text("old\n", encoding="utf-8")
        target.chmod(0o444)
        self.addCleanup(lambda: target.chmod(0o644))
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/data.txt", "new\n")
        self.assertIn("read-only", str(caught.exception))
        self.assertEqual(target.read_text(encoding="utf-8"), "old\n")
        target.chmod(0o644)
        folder.chmod(0o555)
        self.addCleanup(lambda: folder.chmod(0o755))
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/data.txt", "new\n")
        self.assertIn("permission denied", str(caught.exception))
        self.assert_no_temps(folder)

    def test_no_script_keeps_its_own_fsync_then_rename_copy(self):
        writer_patterns = (
            "os.replace",
            "os.rename",
            "NamedTemporaryFile",
            "mkstemp",
            "os.fsync",
            "os.fdatasync",
        )
        own = []
        for path in sorted(SCRIPTS.glob("*.py")):
            if path.name in ("safe_write.py", "check_write_safety.py"):
                continue
            text = path.read_text(encoding="utf-8")
            if any(token in text for token in writer_patterns):
                if "import safe_write" not in text:
                    own.append(path.name)
        self.assertEqual(own, [])
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "check_write_safety.py")],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("WRITE SAFETY: ok", result.stdout)
        self.assertIn("ship_status.py: uses shared safe_write helper", result.stdout)


if __name__ == "__main__":
    unittest.main()
