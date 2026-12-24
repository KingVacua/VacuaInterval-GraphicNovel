"""Tests for scripts/new_issue.py, the issue folder scaffolder."""

import contextlib
import importlib.util
import io
import os
import shutil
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
NEW_ISSUE = SCRIPTS / "new_issue.py"
ISSUE_CHECK = SCRIPTS / "issue_script_check.py"
LETTERING_CHECK = SCRIPTS / "lettering_check.py"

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

EXPECTED_SCRIPT = """## Logline

## Pages

## Panel beats

## Lettering notes

## Continuity
"""


class TestNewIssue(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(self.guard) + (
            os.pathsep + existing if existing else ""
        )
        return env

    def make_repo(self):
        root = self.base / "repo"
        (root / "script").mkdir(parents=True)
        (root / "lettering").mkdir()
        return root

    def run_tool(self, root, *args):
        return subprocess.run(
            [sys.executable, str(NEW_ISSUE), *args],
            cwd=root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def tree_snapshot(root):
        files = {}
        dirs = set()
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root).as_posix()
            if path.is_dir():
                dirs.add(rel)
            elif path.is_file():
                info = path.stat()
                files[rel] = (info.st_size, info.st_mtime_ns)
        return files, dirs

    @staticmethod
    def load_module():
        spec = importlib.util.spec_from_file_location(
            "new_issue_under_test", NEW_ISSUE
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_creates_script_and_lettering_with_expected_lines(self):
        root = self.make_repo()
        result = self.run_tool(root, "issue-02")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.stdout.strip().splitlines(),
            [
                "Created script/issue-02/script.md",
                "Created lettering/issue-02.md",
                "NEW ISSUE: issue-02 ready: 2 files written",
            ],
        )
        script = root / "script" / "issue-02" / "script.md"
        self.assertEqual(script.read_text(encoding="utf-8"), EXPECTED_SCRIPT)
        lettering = root / "lettering" / "issue-02.md"
        text = lettering.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Lettering: issue-02\n"))
        self.assertIn("<!-- ## Page 1 -->", text)
        self.assertIn("<!-- ### Panel 1 -->", text)
        self.assertIn("<!-- - Balloons:", text)
        self.assertEqual(
            [path.name for path in (root / "script" / "issue-02").iterdir()],
            ["script.md"],
        )
        self.assertFalse(any(root.rglob("*.tmp")))

    def test_generated_issue_passes_issue_script_and_lettering_checks(self):
        root = self.make_repo()
        (root / "spec").mkdir()
        shutil.copyfile(
            REPO / "spec" / "panel_rules.json",
            root / "spec" / "panel_rules.json",
        )
        result = self.run_tool(root, "issue-03")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        issue_check = subprocess.run(
            [sys.executable, str(ISSUE_CHECK)],
            cwd=root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            issue_check.returncode, 0, issue_check.stdout + issue_check.stderr
        )
        self.assertIn("OK: issue scripts passed all checks", issue_check.stdout)
        lettering_check = subprocess.run(
            [sys.executable, str(LETTERING_CHECK)],
            cwd=root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            lettering_check.returncode,
            0,
            lettering_check.stdout + lettering_check.stderr,
        )
        self.assertIn(
            "OK: lettering passed all checks", lettering_check.stdout
        )

    def test_bad_names_refused_exact_line_and_nothing_written(self):
        root = self.make_repo()
        before = self.tree_snapshot(root)
        cases = (
            (),
            ("issue-02", "extra"),
            ("1",),
            ("issue-",),
            ("issue-01x",),
            ("Issue-01",),
            ("../issue-01",),
            ("script/issue-01",),
            ("issue-01/extra",),
            ("..",),
            ("9" * 300,),
        )
        result = self.run_tool(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.strip(), "Error: issue name must look like issue-01"
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.tree_snapshot(root), before)
        module = self.load_module()
        module.ROOT = root
        for args in cases + (("issue-01\x00",),):
            with self.subTest(args=args):
                stdout = io.StringIO()
                with mock.patch.object(
                    sys, "argv", ["new_issue.py", *args]
                ), contextlib.redirect_stdout(stdout):
                    with self.assertRaises(SystemExit) as caught:
                        module.main()
                self.assertEqual(caught.exception.code, 1)
                self.assertEqual(
                    stdout.getvalue().strip(),
                    "Error: issue name must look like issue-01",
                )
                self.assertEqual(self.tree_snapshot(root), before)

        help_result = self.run_tool(root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage:", help_result.stdout)

    def test_existing_issue_folder_or_lettering_file_refused(self):
        root = self.make_repo()
        existing = root / "script" / "issue-01"
        existing.mkdir()
        script_file = existing / "script.md"
        script_file.write_text("original\n", encoding="utf-8")
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "issue-01")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout.strip(),
            "Error: script/issue-01 already exists; refusing to overwrite",
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(script_file.read_text(encoding="utf-8"), "original\n")
        self.assertEqual(self.tree_snapshot(root), before)

        outside = root / "outside"
        outside.mkdir()
        link_target = root / "script" / "issue-02"
        link_target.symlink_to(outside, target_is_directory=True)
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "issue-02")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout.strip(),
            "Error: script/issue-02 already exists; refusing to overwrite",
        )
        self.assertTrue(link_target.is_symlink())
        self.assertEqual(self.tree_snapshot(root), before)

        lettering = root / "lettering" / "issue-04.md"
        lettering.write_text("# keep\n", encoding="utf-8")
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "issue-04")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout.strip(),
            "Error: lettering/issue-04.md already exists; "
            "refusing to overwrite",
        )
        self.assertEqual(lettering.read_text(encoding="utf-8"), "# keep\n")
        self.assertFalse((root / "script" / "issue-04").exists())
        self.assertEqual(self.tree_snapshot(root), before)

    def test_write_failure_rolls_back_and_uses_safe_write(self):
        root = self.make_repo()
        before = self.tree_snapshot(root)
        module = self.load_module()
        module.ROOT = root
        real_write = module.write_text

        def fail_on_lettering(path_root, target, text, **kwargs):
            if "lettering" in Path(target).parts:
                raise module.SafeWriteError(
                    Path(target).as_posix(), "disk full"
                )
            return real_write(path_root, target, text, **kwargs)

        stdout = io.StringIO()
        with mock.patch.object(
            module, "write_text", side_effect=fail_on_lettering
        ), mock.patch.object(
            sys, "argv", ["new_issue.py", "issue-05"]
        ), contextlib.redirect_stdout(stdout):
            with self.assertRaises(SystemExit) as caught:
                module.main()
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(
            stdout.getvalue().strip(),
            "Error: cannot write lettering/issue-05.md: disk full",
        )
        self.assertFalse((root / "lettering" / "issue-05.md").exists())
        self.assertFalse((root / "script" / "issue-05").exists())
        self.assertEqual(self.tree_snapshot(root), before)

    def test_socket_guard_blocks_a_real_socket_attempt(self):
        code = (
            "import socket\n"
            "try:\n"
            "    socket.getaddrinfo('example.invalid', 80)\n"
            "except OSError as exc:\n"
            "    print(exc)\n"
            "    raise SystemExit(7)\n"
            "raise SystemExit(0)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=self.base,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertIn("network use is blocked", result.stdout)


if __name__ == "__main__":
    unittest.main()
