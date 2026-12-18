"""Tests for scripts/new_issue.py, the issue folder scaffolder."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
NEW_ISSUE = REPO / "scripts" / "new_issue.py"
ISSUE_CHECK = REPO / "scripts" / "issue_script_check.py"
ISSUE_STATUS = REPO / "scripts" / "issue_status.py"
TEMPLATE = REPO / "script" / "_ISSUE_TEMPLATE.md"


class TestNewIssue(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        shutil.copyfile(TEMPLATE, root / "script" / "_ISSUE_TEMPLATE.md")
        return root

    @staticmethod
    def run_tool(root, *args):
        return subprocess.run(
            [sys.executable, str(NEW_ISSUE), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_one_plain_error(self, result, needle):
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, combined)
        self.assertNotIn("Traceback", combined)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, combined)
        self.assertIn(needle, lines[0])
        self.assertEqual(result.stderr.strip(), "", combined)
        self.assertFalse(lines[0].lstrip().startswith(("{", "[")), combined)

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
    def expected_script(label):
        return (
            f"# Issue {label}: Title\n\n"
            "Status:\n"
            "Page count:\n"
            "Canon references (character and faction IDs):\n"
            "Game tie-in (class, ability, level), if any:\n\n"
            "## Summary\n\n"
            "## Continuity checks\n"
            "- [ ] Characters match Canon files\n"
            "- [ ] Timeline matches Canon timeline\n"
            "- [ ] New canon facts logged in CANON-CHANGELOG.md\n"
        )

    @staticmethod
    def load_new_issue_module():
        spec = importlib.util.spec_from_file_location(
            "new_issue_under_test", NEW_ISSUE
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_new_folder_passes_checker(self):
        root = self.make_repo()
        result = self.run_tool(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        script_file = root / "script" / "issue-01" / "script.md"
        self.assertTrue(script_file.is_file())
        text = script_file.read_text(encoding="utf-8")
        self.assertIn("# Issue 01", text)
        self.assertIn("## Summary", text)
        self.assertIn("## Continuity checks", text)
        self.assertNotIn("## Page", text)
        check = subprocess.run(
            [sys.executable, str(ISSUE_CHECK)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("passed all checks", check.stdout)

    def test_existing_number_refused(self):
        root = self.make_repo()
        first = self.run_tool(root, "1")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        script_file = root / "script" / "issue-01" / "script.md"
        original = script_file.read_text(encoding="utf-8")
        second = self.run_tool(root, "1")
        self.assertEqual(second.returncode, 1)
        self.assertIn("already exists", second.stdout)
        self.assertIn("script/issue-01", second.stdout)
        self.assertIn("refusing to overwrite", second.stdout)
        self.assertEqual(script_file.read_text(encoding="utf-8"), original)

    def test_existing_empty_folder_refused(self):
        root = self.make_repo()
        (root / "script" / "issue-02").mkdir()
        result = self.run_tool(root, "2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("already exists", result.stdout)
        self.assertIn("script/issue-02", result.stdout)
        self.assertFalse((root / "script" / "issue-02" / "script.md").exists())

    def test_bad_number_refused(self):
        root = self.make_repo()
        for bad in (
            "abc",
            "1.5",
            "-1",
            "-x",
            "0",
            "..",
            "../outside",
            "1/2",
            "issue/01",
            "..\\outside",
        ):
            result = self.run_tool(root, bad)
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("whole number", result.stdout, bad)
        self.assertEqual(list((root / "script").glob("issue-*")), [])

    def test_bad_number_writes_nothing_outside(self):
        root = self.make_repo()
        before = sorted(p.name for p in root.iterdir())
        result = self.run_tool(root, "../outside-issue")
        self.assertEqual(result.returncode, 1)
        self.assertIn("whole number", result.stdout)
        self.assertEqual(sorted(p.name for p in root.iterdir()), before)

    def test_two_digit_folder_name(self):
        root = self.make_repo()
        result = self.run_tool(root, "7")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((root / "script" / "issue-07" / "script.md").is_file())


    def test_bad_names_refused_one_plain_line_and_no_folder(self):
        root = self.make_repo()
        cases = (
            "../escape",
            "a/b",
            "..",
            ".",
            "issue-",
            " 1",
            "1 ",
            " 1 ",
            " ",
            "",
            "issue café",
            "café",
            "1 2",
            "bad\nname",
            "1\n2",
            "bad\tname",
            "bad\x01name",
            "9" * 300,
            "9" * 5000,
            "a" * 300,
        )
        for bad in cases:
            with self.subTest(bad=bad[:30]):
                before = self.tree_snapshot(root)
                result = self.run_tool(root, bad)
                self.assert_one_plain_error(result, "Error: ")
                self.assertNotIn("usage:", result.stdout + result.stderr)
                if any(ch in bad for ch in ("\n", "\t", "\x01")):
                    self.assertNotIn(bad, result.stdout)
                self.assertEqual(self.tree_snapshot(root), before)

    def test_existing_folder_file_or_symlink_refused(self):
        root = self.make_repo()
        (root / "script" / "issue-01").mkdir()
        existing_script = root / "script" / "issue-01" / "script.md"
        existing_script.write_text("original\n", encoding="utf-8")
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "1")
        self.assert_one_plain_error(
            result, "script/issue-01 already exists"
        )
        self.assertIn("refusing to overwrite", result.stdout)
        self.assertEqual(existing_script.read_text(encoding="utf-8"), "original\n")
        self.assertEqual(self.tree_snapshot(root), before)

        file_target = root / "script" / "issue-02"
        file_target.write_text("file\n", encoding="utf-8")
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "2")
        self.assert_one_plain_error(
            result, "script/issue-02 already exists"
        )
        self.assertEqual(file_target.read_text(encoding="utf-8"), "file\n")
        self.assertEqual(self.tree_snapshot(root), before)

        outside = root / "outside"
        outside.mkdir()
        outside_script = outside / "script.md"
        outside_script.write_text("untouched\n", encoding="utf-8")
        link_target = root / "script" / "issue-03"
        link_target.symlink_to(outside, target_is_directory=True)
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "3")
        self.assert_one_plain_error(
            result, "script/issue-03 already exists"
        )
        self.assertTrue(link_target.is_symlink())
        self.assertEqual(
            outside_script.read_text(encoding="utf-8"), "untouched\n"
        )
        self.assertFalse((outside / "issue-03").exists())
        self.assertEqual(self.tree_snapshot(root), before)

        dangling_dest = outside / "missing-dir"
        dangling = root / "script" / "issue-04"
        dangling.symlink_to(dangling_dest, target_is_directory=True)
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "4")
        self.assert_one_plain_error(
            result, "script/issue-04 already exists"
        )
        self.assertTrue(dangling.is_symlink())
        self.assertFalse(dangling_dest.exists())
        self.assertEqual(self.tree_snapshot(root), before)

        outside_file = outside / "file.txt"
        outside_file.write_text("keep\n", encoding="utf-8")
        file_link = root / "script" / "issue-05"
        file_link.symlink_to(outside_file)
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "5")
        self.assert_one_plain_error(
            result, "script/issue-05 already exists"
        )
        self.assertTrue(file_link.is_symlink())
        self.assertEqual(outside_file.read_text(encoding="utf-8"), "keep\n")
        self.assertEqual(self.tree_snapshot(root), before)

    def test_failed_write_leaves_nothing_behind(self):
        root = self.make_repo()
        template = root / "script" / "_ISSUE_TEMPLATE.md"
        template.unlink()
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "1")
        self.assert_one_plain_error(
            result, "script/_ISSUE_TEMPLATE.md is missing"
        )
        self.assertFalse((root / "script" / "issue-01").exists())
        self.assertEqual(self.tree_snapshot(root), before)

        root = self.make_repo()
        template = root / "script" / "_ISSUE_TEMPLATE.md"
        template.chmod(0o444)
        self.addCleanup(template.chmod, 0o644)
        result = self.run_tool(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        script_file = root / "script" / "issue-01" / "script.md"
        self.assertTrue(script_file.is_file())
        self.assertEqual(
            script_file.read_text(encoding="utf-8"),
            self.expected_script("01"),
        )
        self.assertEqual(
            [path.name for path in (root / "script" / "issue-01").iterdir()],
            ["script.md"],
        )

        if os.geteuid() != 0:
            root = self.make_repo()
            script_dir = root / "script"
            script_dir.chmod(0o555)
            try:
                before = self.tree_snapshot(root)
                result = self.run_tool(root, "2")
            finally:
                script_dir.chmod(0o755)
            self.assert_one_plain_error(result, "script/issue-02")
            self.assertFalse((root / "script" / "issue-02").exists())
            self.assertEqual(self.tree_snapshot(root), before)

        root = self.make_repo()
        template = root / "script" / "_ISSUE_TEMPLATE.md"
        template.write_bytes(b"\xff\xfe\x00bad")
        before = self.tree_snapshot(root)
        result = self.run_tool(root, "3")
        self.assert_one_plain_error(
            result, "cannot read script/_ISSUE_TEMPLATE.md"
        )
        self.assertFalse((root / "script" / "issue-03").exists())
        self.assertEqual(self.tree_snapshot(root), before)

        root = self.make_repo()
        module = self.load_new_issue_module()
        module.ROOT = root
        target_dir = root / "script" / "issue-04"
        target_file = target_dir / "script.md"
        original_open = Path.open

        def fake_open(path_self, mode="r", *args, **kwargs):
            if Path(path_self) == target_file and mode == "x":
                handle = original_open(path_self, "x", *args, **kwargs)

                class FailingHandle:
                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        if not handle.closed:
                            handle.close()
                        return False

                    def write(self, data):
                        handle.write("partial")
                        handle.close()
                        raise OSError("disk full")

                return FailingHandle()
            return original_open(path_self, mode, *args, **kwargs)

        stdout = io.StringIO()
        with mock.patch.object(Path, "open", fake_open), mock.patch.object(
            sys, "argv", ["new_issue.py", "4"]
        ), contextlib.redirect_stdout(stdout):
            with self.assertRaises(SystemExit) as caught:
                module.main()
        self.assertEqual(caught.exception.code, 1)
        lines = stdout.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 1, stdout.getvalue())
        self.assertTrue(lines[0].startswith("Error: "), lines[0])
        self.assertIn("script/issue-04", lines[0])
        self.assertFalse(target_dir.exists())

    def test_cli_bad_arguments_plain_one_line(self):
        root = self.make_repo()
        before = self.tree_snapshot(root)
        cases = (
            ((), "missing issue number"),
            (("1", "extra"), "unexpected argument 'extra'"),
            (("1", "2"), "unexpected argument '2'"),
            (("1", "--bogus"), "unexpected argument '--bogus'"),
            (("1", "--json"), "unexpected argument '--json'"),
            (("--bogus",), "whole number"),
            (("--json",), "whole number"),
        )
        for args, needle in cases:
            with self.subTest(args=args):
                result = self.run_tool(root, *args)
                self.assert_one_plain_error(result, needle)
                self.assertNotIn(
                    "usage:", (result.stdout + result.stderr).lower()
                )
                self.assertNotIn("{", result.stdout)
                self.assertEqual(self.tree_snapshot(root), before)
        help_result = self.run_tool(root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage:", help_result.stdout)

    def test_writes_only_new_folder_from_template_and_status_next(self):
        root = self.make_repo()
        shutil.copyfile(REPO / "roles.json", root / "roles.json")
        sentinels = {
            "story-bible/notes.md": "# Story notes\n",
            "panels/keep.txt": "keep panel\n",
            "lettering/keep.txt": "keep lettering\n",
            "canon/entry.md": "# Canon sentinel\n",
            "README.md": "# Book\n",
            "script/notes.txt": "keep script note\n",
        }
        for rel, text in sentinels.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        template_path = root / "script" / "_ISSUE_TEMPLATE.md"
        template_before = template_path.read_bytes()
        before_files, before_dirs = self.tree_snapshot(root)
        result = self.run_tool(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.strip(), "Created script/issue-01/script.md"
        )
        self.assertEqual(result.stderr.strip(), "")
        after_files, after_dirs = self.tree_snapshot(root)
        self.assertEqual(
            set(after_files) - set(before_files),
            {"script/issue-01/script.md"},
        )
        self.assertEqual(after_dirs - before_dirs, {"script/issue-01"})
        for rel, info in before_files.items():
            self.assertEqual(after_files[rel], info, rel)
        for rel, text in sentinels.items():
            self.assertEqual(
                (root / rel).read_text(encoding="utf-8"), text, rel
            )
        self.assertEqual(template_path.read_bytes(), template_before)
        script_file = root / "script" / "issue-01" / "script.md"
        content = script_file.read_text(encoding="utf-8")
        self.assertEqual(content, self.expected_script("01"))
        self.assertNotIn("## Page", content)
        self.assertNotIn("One paragraph.", content)

        status = subprocess.run(
            [sys.executable, str(ISSUE_STATUS), "--issue", "1"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertEqual(status.stderr.strip(), "")
        for line in (
            "Issue issue-01",
            "Script: OK.",
            "Pages: 0",
            "Panels: 0",
            "Next: add pages and panels to script/issue-01/script.md "
            "(see docs/FIRST-ISSUE.md).",
        ):
            self.assertIn(line, status.stdout, line)
        status_json = subprocess.run(
            [sys.executable, str(ISSUE_STATUS), "--issue", "1", "--json"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            status_json.returncode,
            0,
            status_json.stdout + status_json.stderr,
        )
        data = json.loads(status_json.stdout)
        self.assertEqual(
            data["next"],
            "add pages and panels to script/issue-01/script.md "
            "(see docs/FIRST-ISSUE.md).",
        )

    def test_numbering_with_other_folders_never_collides(self):
        root = self.make_repo()
        (root / "script" / "issue-10").mkdir()
        issue10 = root / "script" / "issue-10" / "script.md"
        issue10.write_text("keep issue 10\n", encoding="utf-8")
        (root / "script" / "notes").mkdir()
        notes = root / "script" / "notes" / "notes.txt"
        notes.write_text("keep notes\n", encoding="utf-8")
        (root / "script" / "issue-99x").mkdir()
        odd = root / "script" / "issue-99x" / "script.md"
        odd.write_text("keep issue 99x\n", encoding="utf-8")
        before = self.tree_snapshot(root)

        existing = self.run_tool(root, "10")
        self.assert_one_plain_error(
            existing, "script/issue-10 already exists"
        )
        self.assertEqual(self.tree_snapshot(root), before)

        created = self.run_tool(root, "11")
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        self.assertEqual(
            created.stdout.strip(), "Created script/issue-11/script.md"
        )
        issue11 = root / "script" / "issue-11" / "script.md"
        self.assertEqual(
            issue11.read_text(encoding="utf-8"), self.expected_script("11")
        )
        for path, text in (
            (issue10, "keep issue 10\n"),
            (notes, "keep notes\n"),
            (odd, "keep issue 99x\n"),
        ):
            self.assertEqual(path.read_text(encoding="utf-8"), text)

        again = self.run_tool(root, "11")
        self.assert_one_plain_error(
            again, "script/issue-11 already exists"
        )

        created99 = self.run_tool(root, "99")
        self.assertEqual(
            created99.returncode, 0, created99.stdout + created99.stderr
        )
        issue99 = root / "script" / "issue-99" / "script.md"
        self.assertEqual(
            issue99.read_text(encoding="utf-8"), self.expected_script("99")
        )
        self.assertEqual(odd.read_text(encoding="utf-8"), "keep issue 99x\n")
        self.assertTrue((root / "script" / "issue-99x").is_dir())

        created100 = self.run_tool(root, "100")
        self.assertEqual(
            created100.returncode, 0, created100.stdout + created100.stderr
        )
        issue100 = root / "script" / "issue-100" / "script.md"
        self.assertEqual(
            issue100.read_text(encoding="utf-8"), self.expected_script("100")
        )

        created01 = self.run_tool(root, "1")
        self.assertEqual(
            created01.returncode, 0, created01.stdout + created01.stderr
        )
        issue01 = root / "script" / "issue-01" / "script.md"
        self.assertEqual(
            issue01.read_text(encoding="utf-8"), self.expected_script("01")
        )
        self.assertEqual(issue10.read_text(encoding="utf-8"), "keep issue 10\n")


if __name__ == "__main__":
    unittest.main()
