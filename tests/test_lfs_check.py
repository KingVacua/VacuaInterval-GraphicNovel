"""Tests for scripts/lfs_check.py, its print_check hook and the rehearsal break."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "lfs_check.py"
PRINT_CHECK = REPO / "scripts" / "print_check.py"
REHEARSAL = REPO / "scripts" / "book_rehearsal.py"
CHECK_ALL = REPO / "scripts" / "check_all.py"
WIRING = REPO / "scripts" / "wiring_check.py"

POINTER = (
    b"version https://git-lfs.github.com/spec/v1\n"
    b"oid sha256:" + b"0" * 64 + b"\n"
    b"size 2063\n"
)

ALL_RULES = (
    "*.psd filter=lfs diff=lfs merge=lfs -text\n"
    "*.clip filter=lfs diff=lfs merge=lfs -text\n"
    "*.kra filter=lfs diff=lfs merge=lfs -text\n"
    "*.tif filter=lfs diff=lfs merge=lfs -text\n"
    "*.tiff filter=lfs diff=lfs merge=lfs -text\n"
    "*.png filter=lfs diff=lfs merge=lfs -text\n"
    "*.jpg filter=lfs diff=lfs merge=lfs -text\n"
    "*.jpeg filter=lfs diff=lfs merge=lfs -text\n"
    "*.pdf filter=lfs diff=lfs merge=lfs -text\n"
    "*.ai filter=lfs diff=lfs merge=lfs -text\n"
    "*.zip filter=lfs diff=lfs merge=lfs -text\n"
)

PICTURE = b"\x89PNG\r\n\x1a\n" + b"fake fixture picture bytes"
JPEG = b"\xff\xd8\xff\xc0" + b"fake fixture jpeg bytes"

GUARD_SOURCE = '''\
import socket


def _blocked(*args, **kwargs):
    raise OSError("network use is blocked")


socket.getaddrinfo = _blocked
socket.create_connection = _blocked
_original_socket = socket.socket


class _BlockedSocket(_original_socket):
    def connect(self, *args, **kwargs):
        raise OSError("network use is blocked")

    def connect_ex(self, *args, **kwargs):
        raise OSError("network use is blocked")


socket.socket = _BlockedSocket
'''


class TestLfsCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b64-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "repo"
        (self.root / "spec").mkdir(parents=True)
        shutil.copy2(
            REPO / "spec" / "print_rules.json",
            self.root / "spec" / "print_rules.json",
        )
        shutil.copy2(
            REPO / "spec" / "panel_rules.json",
            self.root / "spec" / "panel_rules.json",
        )
        (self.root / ".gitattributes").write_text(
            ALL_RULES, encoding="utf-8"
        )
        for name in ("panels", "pages", "lettering"):
            (self.root / name).mkdir()
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["TMPDIR"] = str(self.tmpdir)
        env["TEMP"] = str(self.tmpdir)
        env["TMP"] = str(self.tmpdir)
        return env

    def write_file(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def run_check(self, cwd=None, *args):
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=cwd or self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    @staticmethod
    def lines(result):
        return [line for line in result.stdout.splitlines() if line.strip()]

    def test_real_repo_clean_summary_and_no_network_calls(self):
        clean = self.base / "clean-repo"
        (clean / "spec").mkdir(parents=True)
        shutil.copy2(
            REPO / "spec" / "print_rules.json",
            clean / "spec" / "print_rules.json",
        )
        (clean / ".gitattributes").write_text(ALL_RULES, encoding="utf-8")
        for name in ("panels", "pages", "lettering"):
            (clean / name).mkdir()
        result = self.run_check(clean)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (0 files checked, 0 pointers found, 0 types not covered)",
            text,
        )
        self.assertNotIn("Warning:", result.stdout)
        self.assertNotIn("Error:", result.stdout)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        repo_result = self.run_check(REPO)
        repo_text = repo_result.stdout + repo_result.stderr
        self.assertEqual(repo_result.returncode, 0, repo_text)
        self.assertEqual(repo_result.stderr, "", repo_text)
        self.assertRegex(
            repo_result.stdout.strip(),
            r"^ok \(\d+ files checked, 0 pointers found, 0 types not covered\)$",
            repo_text,
        )
        self.assertNotIn("Warning:", repo_result.stdout)
        self.assertNotIn("Error:", repo_result.stdout)
        self.assertNotIn("Traceback", repo_text)
        self.assertNotIn("network use is blocked", repo_text)

    def test_pointer_is_refused_with_exact_line(self):
        self.write_file(
            "panels/issue-01/issue-01_p01_inks.png", POINTER
        )
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "Error: panels/issue-01/issue-01_p01_inks.png is an LFS "
            "pointer, not a picture. Run git lfs pull.",
            text,
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)

    def test_real_picture_passes_with_summary(self):
        self.write_file("pages/issue-01/page-01.png", PICTURE)
        self.write_file("panels/issue-01/issue-01_p01_inks.png", PICTURE)
        self.write_file("lettering/fonts/body.woff2", b"wOF2fixture")
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (3 files checked, 0 pointers found, 0 types not covered)",
            text,
        )
        self.assertNotIn("Warning:", result.stdout)
        self.assertNotIn("network use is blocked", text)

    def test_uncovered_picture_type_warns_and_passes(self):
        (self.root / ".gitattributes").write_text(
            "*.png filter=lfs diff=lfs merge=lfs -text\n"
            "*.jpg filter=lfs diff=lfs merge=lfs -text\n",
            encoding="utf-8",
        )
        self.write_file("pages/issue-01/page-01.jpeg", JPEG)
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            self.lines(result),
            [
                "Warning: picture type .jpeg is not covered by "
                ".gitattributes.",
                "ok (1 files checked, 0 pointers found, 1 types not covered)",
            ],
            text,
        )

    def test_oversized_uncovered_picture_warns_and_passes(self):
        (self.root / ".gitattributes").write_text(
            "*.png filter=lfs diff=lfs merge=lfs -text\n"
            "*.jpg filter=lfs diff=lfs merge=lfs -text\n"
            "*.jpeg filter=lfs diff=lfs merge=lfs -text\n",
            encoding="utf-8",
        )
        rules = json.loads(
            (self.root / "spec" / "print_rules.json").read_text(
                encoding="utf-8"
            )
        )
        cap_mb = rules["size_cap"]["file_mb"]
        path = self.write_file("panels/issue-01/issue-01_p01_inks.gif", b"GIF89a")
        with path.open("r+b") as handle:
            handle.truncate(int(cap_mb * 1024 * 1024) + 1)
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertEqual(lines[0], "Warning: picture type .gif is not covered by .gitattributes.", text)
        self.assertTrue(
            lines[1].startswith(
                "Warning: panels/issue-01/issue-01_p01_inks.gif has no LFS "
                "rule and is "
            ),
            text,
        )
        self.assertIn(f"over the {cap_mb:g} MB cap.", lines[1])
        self.assertEqual(
            lines[-1],
            "ok (1 files checked, 0 pointers found, 1 types not covered)",
            text,
        )
        self.assertEqual(len(lines), 3, text)

    def test_empty_or_missing_folders_ok_zero_counts(self):
        (self.root / "spec" / "print_rules.json").unlink()
        (self.root / "spec" / "panel_rules.json").unlink()
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (0 files checked, 0 pointers found, 0 types not covered)",
            text,
        )
        for name in ("panels", "pages", "lettering"):
            shutil.rmtree(self.root / name)
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (0 files checked, 0 pointers found, 0 types not covered)",
            text,
        )

    def test_symlink_fails_with_one_plain_line(self):
        outside = self.base / "outside.png"
        outside.write_bytes(PICTURE)
        link = self.root / "panels" / "bad.png"
        link.symlink_to(outside)
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 1, text)
        self.assertEqual(
            lines[0],
            "Error: panels/bad.png: path is a symlink; refusing to read "
            "outside the repo",
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)

    def test_unreadable_file_fails_with_one_plain_line(self):
        path = self.write_file("panels/bad.png", PICTURE)
        path.chmod(0)
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 1, text)
        self.assertEqual(
            lines[0],
            "Error: panels/bad.png: cannot read: permission denied",
        )
        self.assertNotIn("Traceback", text)

    def test_bad_input_and_help_are_plain(self):
        help_result = self.run_check(self.root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertEqual(help_result.stderr, "")
        self.assertIn("Usage: python scripts/lfs_check.py", help_result.stdout)
        bad_arg = self.run_check(self.root, "--bogus")
        text = bad_arg.stdout + bad_arg.stderr
        self.assertEqual(bad_arg.returncode, 1, text)
        self.assertEqual(bad_arg.stderr, "", text)
        lines = self.lines(bad_arg)
        self.assertEqual(len(lines), 1, text)
        self.assertTrue(lines[0].startswith("Error: "), text)
        (self.root / ".gitattributes").unlink()
        missing = self.run_check()
        text = missing.stdout + missing.stderr
        self.assertEqual(missing.returncode, 1, text)
        self.assertEqual(missing.stderr, "", text)
        lines = self.lines(missing)
        self.assertEqual(len(lines), 1, text)
        self.assertEqual(lines[0], "Error: .gitattributes is missing")

    def test_print_check_shows_lfs_line_for_pointer(self):
        self.write_file("pages/page-01.png", POINTER)
        result = subprocess.run(
            [
                sys.executable,
                str(PRINT_CHECK),
                "pages/page-01.png",
            ],
            cwd=self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "Error: pages/page-01.png is an LFS pointer, not a picture. "
            "Run git lfs pull.",
            text,
        )
        self.assertNotIn("not a readable image", result.stdout)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)

    def test_book_rehearsal_lfs_break_is_caught_by_lfs_step(self):
        env = self.env()
        env["CANON_ARCHIVE_URL"] = "https://example.invalid/canon.zip"
        result = subprocess.run(
            [sys.executable, str(REHEARSAL), "--break", "lfs"],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL lfs check", result.stdout)
        self.assertIn(
            "Error: pages/issue-01/page-01.png is an LFS pointer, not a "
            "picture. Run git lfs pull.",
            result.stdout,
        )
        self.assertIn(
            "CAUGHT: break 'lfs' refused by lfs check", result.stdout
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_gate_stays_at_15_checks_and_lfs_is_a_helper(self):
        spec = importlib.util.spec_from_file_location(
            "lfs_check_all_under_test", CHECK_ALL
        )
        module = importlib.util.module_from_spec(spec)
        old = os.getcwd()
        try:
            os.chdir(REPO)
            spec.loader.exec_module(module)
            checks = module.build_checks()
        finally:
            os.chdir(old)
        self.assertEqual(len(checks), 15)
        flat = [
            " ".join(command)
            for command in [command for _name, command in checks]
            + [
                extra
                for commands in module.EXTRA_RULES.values()
                for extra in commands
            ]
        ]
        self.assertFalse(
            any("lfs_check.py" in command for command in flat), flat
        )
        wiring_spec = importlib.util.spec_from_file_location(
            "lfs_wiring_under_test", WIRING
        )
        wiring = importlib.util.module_from_spec(wiring_spec)
        wiring_spec.loader.exec_module(wiring)
        self.assertIn("lfs_check.py", wiring.NON_CHECK_SCRIPTS)


if __name__ == "__main__":
    unittest.main()
