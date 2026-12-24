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

    def test_symlink_parent_folder_and_bad_path_attacks(self):
        out = self.root / "out"
        out.mkdir()
        real = self.base / "real"
        real.mkdir()
        (out / "linkdir").symlink_to(real, target_is_directory=True)
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/linkdir/a.txt", "new\n")
        self.assertEqual(
            str(caught.exception),
            "cannot write out/linkdir/a.txt: path is a symlink; "
            "refusing to write through it",
        )
        self.assertFalse((real / "a.txt").exists())

        (out / "sub").mkdir()
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/sub", "new\n")
        self.assertEqual(
            str(caught.exception),
            "cannot write out/sub: path is not a regular file",
        )
        self.assertTrue((out / "sub").is_dir())

        (out / "dangle").symlink_to(self.root / "missing")
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/dangle", "new\n")
        self.assertEqual(
            str(caught.exception),
            "cannot write out/dangle: path is a symlink; "
            "refusing to write through it",
        )
        self.assertTrue((out / "dangle").is_symlink())

        notes = out / "notes"
        notes.write_text("old\n", encoding="utf-8")
        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/../out/notes", "new\n")
        self.assertEqual(
            str(caught.exception),
            "cannot write out/../out/notes: path contains '..'",
        )
        self.assertEqual(notes.read_text(encoding="utf-8"), "old\n")

        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/../../escape", "new\n")
        self.assertEqual(
            str(caught.exception),
            "cannot write out/../../escape: "
            "path is outside the repository",
        )
        self.assertFalse((self.base / "escape").exists())

        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "", "new\n")
        self.assertEqual(
            str(caught.exception),
            "cannot write <empty>: path is empty",
        )

        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_text(self.root, "out/bad\x00name.txt", "new\n")
        self.assertEqual(
            str(caught.exception),
            "cannot write out/bad\\0name.txt: path contains a null byte",
        )
        self.assert_no_temps(out)

    def test_full_disk_and_halfway_copy_keep_old_file_and_clean_temp(self):
        folder = self.root / "out"
        folder.mkdir()
        target = folder / "data.txt"
        target.write_text("old\n", encoding="utf-8")
        for label, patcher in (
            (
                "fsync",
                mock.patch.object(
                    safe_write.os,
                    "fsync",
                    side_effect=OSError(28, "No space left on device"),
                ),
            ),
            (
                "replace",
                mock.patch.object(
                    safe_write.os,
                    "replace",
                    side_effect=OSError(28, "No space left on device"),
                ),
            ),
        ):
            with self.subTest(label=label):
                with patcher:
                    with self.assertRaises(
                        safe_write.SafeWriteError
                    ) as caught:
                        safe_write.write_text(
                            self.root, "out/data.txt", "new\n"
                        )
                self.assertEqual(
                    str(caught.exception),
                    "cannot write out/data.txt: No space left on device",
                )
                self.assertEqual(
                    target.read_text(encoding="utf-8"), "old\n"
                )
                self.assert_no_temps(folder)

        def failing_copy(temp_path):
            with open(temp_path, "wb") as handle:
                handle.write(b"partial")
            raise RuntimeError("copy failed")

        with self.assertRaises(safe_write.SafeWriteError) as caught:
            safe_write.write_with(self.root, "out/data.txt", failing_copy)
        self.assertEqual(
            str(caught.exception),
            "cannot write out/data.txt: copy failed",
        )
        self.assertEqual(target.read_text(encoding="utf-8"), "old\n")
        self.assert_no_temps(folder)

    def test_byte_cap_refused_before_write_and_second_writer_wins(self):
        folder = self.root / "out"
        folder.mkdir()
        with mock.patch.object(
            safe_write,
            "_new_temp",
            side_effect=AssertionError("temp was created"),
        ):
            with self.assertRaises(safe_write.SafeWriteError) as caught:
                safe_write.write_bytes(
                    self.root,
                    "out/big.bin",
                    b"0123456789",
                    max_bytes=9,
                )
        self.assertEqual(
            str(caught.exception),
            "cannot write out/big.bin: file is too large: 10 bytes; "
            "cap is 9 bytes",
        )
        self.assertFalse((folder / "big.bin").exists())
        self.assert_no_temps(folder)

        target = folder / "winner.txt"
        safe_write.write_text(self.root, "out/winner.txt", "first\n")
        safe_write.write_text(self.root, "out/winner.txt", "second\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "second\n")
        self.assert_no_temps(folder)

    def test_existing_temp_regular_file_folder_and_symlink_refused(self):
        for label, reason in (
            ("regular", "temp path already exists"),
            ("folder", "temp path is not a regular file"),
            ("symlink", "temp path is a symlink; refusing to write through it"),
        ):
            with self.subTest(label=label):
                folder = self.root / label
                folder.mkdir()
                target = folder / "data.txt"
                target.write_text("old\n", encoding="utf-8")
                temp = folder / ".data.txt.tmp"
                if label == "regular":
                    temp.write_text("keep\n", encoding="utf-8")
                elif label == "folder":
                    temp.mkdir()
                else:
                    outside = self.base / "outside-target.txt"
                    outside.write_text("outside\n", encoding="utf-8")
                    temp.symlink_to(outside)
                with self.assertRaises(safe_write.SafeWriteError) as caught:
                    safe_write.write_text(
                        self.root, f"{label}/data.txt", "new\n"
                    )
                self.assertEqual(
                    str(caught.exception),
                    f"cannot write {label}/data.txt: {reason}",
                )
                self.assertEqual(
                    target.read_text(encoding="utf-8"), "old\n"
                )
                self.assertEqual(
                    sorted(path.name for path in folder.iterdir()),
                    [".data.txt.tmp", "data.txt"],
                )
                if label == "regular":
                    self.assertEqual(
                        temp.read_text(encoding="utf-8"), "keep\n"
                    )
                elif label == "folder":
                    self.assertTrue(temp.is_dir())
                else:
                    self.assertTrue(temp.is_symlink())
                    self.assertEqual(
                        outside.read_text(encoding="utf-8"), "outside\n"
                    )

    def test_scanner_catches_fake_writer_using_open_or_replace(self):
        cases = (
            (
                "open",
                "def save(path):\n"
                "    with open(path, 'w') as handle:\n"
                "        handle.write('x')\n",
            ),
            (
                "replace",
                "import os\n"
                "def save(temp, path):\n"
                "    os.replace(temp, path)\n",
            ),
        )
        for label, code in cases:
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    (root / "scripts").mkdir()
                    (root / "scripts" / "book_summary.py").write_text(
                        code, encoding="utf-8"
                    )
                    result = subprocess.run(
                        [sys.executable, str(SCRIPTS / "check_write_safety.py")],
                        cwd=root,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(
                        result.returncode, 1, result.stdout + result.stderr
                    )
                    self.assertEqual(result.stderr, "")
                    self.assertIn(
                        "book_summary.py: writes its own way", result.stdout
                    )
                    self.assertIn(
                        "WRITE SAFETY: scripts still write their own way: "
                        "book_summary.py",
                        result.stdout,
                    )


if __name__ == "__main__":
    unittest.main()
