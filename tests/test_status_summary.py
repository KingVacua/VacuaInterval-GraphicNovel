"""Adversarial tests for scripts/book_summary.py and scripts/write_status.py."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
BOOK_SUMMARY = REPO / "scripts" / "book_summary.py"
WRITE_STATUS = REPO / "scripts" / "write_status.py"

SCRIPT_TEMPLATE = """# Issue: test

Status: script
Page count: 1
Canon references (character and faction IDs): {ref}
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. Fake test text, not story text and not canon.

## Page 1
### Panel 1
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

CANON_ROLES = {
    "roles": {
        "founder": {"title": "Owner", "perms": ["*"]},
        "writer": {"title": "Writer", "perms": ["lore.propose"]},
        "game_designer": {"title": "Game Designer", "perms": ["repo.read"]},
        "artist": {"title": "Visual Artist", "perms": ["style.propose"]},
        "guest": {"title": "Observer", "perms": ["repo.read"]},
    },
    "members": {"KingVacua": {"role": "founder"}},
}


class StatusSummaryBase(unittest.TestCase):
    def make_book_tree(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        (root / "panels").mkdir()
        (root / "lettering").mkdir()
        return root

    def add_script(self, root, folder, text=None, ref="none"):
        issue_dir = root / "script" / folder
        issue_dir.mkdir(parents=True, exist_ok=True)
        path = issue_dir / "script.md"
        if text is None:
            text = SCRIPT_TEMPLATE.format(ref=ref)
        path.write_text(text, encoding="utf-8")
        return path

    def run_book_summary(self, root, *args):
        return subprocess.run(
            [sys.executable, str(BOOK_SUMMARY), *args],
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
        self.assertFalse(lines[0].lstrip().startswith(("{" , "[")), combined)

    @staticmethod
    def file_snapshot(root):
        snap = {}
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                info = path.stat()
                snap[path.relative_to(root).as_posix()] = (
                    info.st_size,
                    info.st_mtime_ns,
                )
        return snap

    def make_full_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        root = base / "repo"
        shutil.copytree(
            REPO,
            root,
            ignore=shutil.ignore_patterns(
                ".git", "build", "__pycache__", "*.pyc"
            ),
        )
        for pattern in (
            "script/issue-*",
            "panels/issue-*",
            "lettering/issue-*.md",
        ):
            for path in root.glob(pattern):
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
        subprocess.run(
            ["git", "init", "-q"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        canon = base / "canon"
        (canon / "characters").mkdir(parents=True)
        (canon / "factions").mkdir()
        (canon / "characters" / "fixture.md").write_text(
            "# Fixture\n\nStatus: approved\nCanon ID: CHR-001\n",
            encoding="utf-8",
        )
        (canon / "roles.json").write_text(
            json.dumps(CANON_ROLES), encoding="utf-8"
        )
        canon_archive = base / "canon.zip"
        with zipfile.ZipFile(canon_archive, "w") as archive:
            for path in sorted(canon.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(canon).as_posix()
                    archive.write(path, f"VacuaInterval-Canon-main/{rel}")
        book_archive = base / "book.zip"
        with zipfile.ZipFile(book_archive, "w") as archive:
            archive.writestr("VacuaInterval-main/README.md", "placeholder\n")
        return base, root, canon_archive, book_archive

    def write_status_env(self, canon_archive, book_archive, **extra):
        env = os.environ.copy()
        for key in (
            "CANON_REPO_PATH",
            "CANON_CLONE",
            "CANON_PATH",
            "CANON_DIR",
            "CANON_LIVE_PATH",
            "STATUS_INCLUDE_TESTS",
        ):
            env.pop(key, None)
        env["CANON_ARCHIVE_URL"] = canon_archive.as_uri()
        env["VACUAINTERVAL_ARCHIVE_URL"] = book_archive.as_uri()
        env.update(extra)
        return env

    def run_write_status(self, root, *args, env=None):
        return subprocess.run(
            [sys.executable, str(WRITE_STATUS), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def load_write_status_module(self):
        spec = importlib.util.spec_from_file_location(
            "write_status_under_test", WRITE_STATUS
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def make_small_status_root(self):
        root = self.make_book_tree()
        (root / "docs").mkdir()
        shutil.copyfile(REPO / "roles.json", root / "roles.json")
        canon = root / "small-canon"
        (canon / "characters").mkdir(parents=True)
        (canon / "factions").mkdir()
        (canon / "characters" / "fixture.md").write_text(
            "# Fixture\n\nCanon ID: CHR-001\n", encoding="utf-8"
        )
        (canon / "roles.json").write_text(
            json.dumps(CANON_ROLES), encoding="utf-8"
        )
        return root, canon


class TestBookSummaryHardening(StatusSummaryBase):
    def test_odd_folders_summarize_without_traceback(self):
        root = self.make_book_tree()
        self.add_script(root, "issue café")
        self.add_script(root, "issue-2")
        self.add_script(root, "issue-10")
        extra = root / "script" / "issue-2" / "notes.txt"
        extra.write_text("keep me\n", encoding="utf-8")
        (root / "script" / "issue-04").write_text(
            "a file named like an issue folder\n", encoding="utf-8"
        )
        (root / "script" / "issue-07").mkdir()
        panels = root / "panels" / "issue-07"
        panels.mkdir(parents=True)
        (panels / "issue-07_p01_inks.png").write_bytes(b"placeholder")

        result = self.run_book_summary(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.strip(), "")
        self.assertNotIn("Traceback", result.stdout)
        self.assertEqual(
            result.stdout.strip(),
            "Summary: 3 issues, 3 pages, 3 panels scripted, "
            "0 panels with art, 0 panels with lettering.",
        )
        self.assertEqual(extra.read_text(encoding="utf-8"), "keep me\n")

        notes_only = root / "script" / "issue-07" / "notes.txt"
        notes_only.write_text("keep\n", encoding="utf-8")
        broken = self.run_book_summary(root)
        self.assertEqual(broken.returncode, 1)
        self.assertNotIn("Traceback", broken.stdout + broken.stderr)
        self.assertEqual(len(broken.stdout.strip().splitlines()), 1)
        self.assertIn("script/issue-07", broken.stdout)
        self.assertEqual(notes_only.read_text(encoding="utf-8"), "keep\n")

    def test_numeric_order_issue_2_before_issue_10(self):
        root = self.make_book_tree()
        bad = SCRIPT_TEMPLATE.replace("Page count: 1", "Page count: 99")
        self.add_script(root, "issue-10", text=bad.format(ref="none"))
        self.add_script(root, "issue-2", text=bad.format(ref="none"))
        result = self.run_book_summary(root)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        first_line = result.stdout.strip().splitlines()[0]
        self.assertIn("script/issue-2/script.md", first_line)
        self.assertNotIn("issue-10", first_line)

    def test_500_issues_summarize_quickly_and_stably(self):
        root = self.make_book_tree()
        script = SCRIPT_TEMPLATE.format(ref="none")
        for number in range(1, 501):
            self.add_script(root, f"issue-{number:02d}", text=script)
        started = time.monotonic()
        first = self.run_book_summary(root)
        elapsed = time.monotonic() - started
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(first.stderr.strip(), "")
        self.assertNotIn("Traceback", first.stdout)
        self.assertEqual(
            first.stdout.strip(),
            "Summary: 500 issues, 500 pages, 500 panels scripted, "
            "0 panels with art, 0 panels with lettering.",
        )
        self.assertLess(elapsed, 5.0, f"500 issues took {elapsed:.2f}s")
        second = self.run_book_summary(root)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(first.stdout, second.stdout)

    def test_broken_scripts_report_folder_and_continue_summary(self):
        root = self.make_book_tree()
        self.add_script(root, "issue-01")
        outside = root.parent / "outside-script.md"
        outside.write_text(
            SCRIPT_TEMPLATE.format(ref="CHR-999"), encoding="utf-8"
        )
        (root / "script" / "issue-02").mkdir()
        (root / "script" / "issue-02" / "script.md").symlink_to(outside)
        bad_utf8 = root / "script" / "issue-03"
        bad_utf8.mkdir()
        (bad_utf8 / "script.md").write_bytes(
            b"\xff\xfe# bad\nPage count: 1\n"
        )
        malformed = SCRIPT_TEMPLATE.replace(
            "Canon references (character and faction IDs): {ref}",
            "Canon references (character and faction IDs) CHR-001",
        )
        self.add_script(root, "issue-04", text=malformed.format(ref="none"))
        self.add_script(root, "issue-05")
        before = self.file_snapshot(root)
        outside_before = (outside.read_bytes(), outside.stat().st_mtime_ns)

        result = self.run_book_summary(root)
        self.assertEqual(result.returncode, 1)
        combined = result.stdout + result.stderr
        self.assertNotIn("Traceback", combined)
        self.assertEqual(result.stderr.strip(), "")
        lines = result.stdout.splitlines()
        self.assertEqual(
            lines[-1],
            "Summary: 3 issues, 3 pages, 3 panels scripted, "
            "0 panels with art, 0 panels with lettering.",
        )
        error_lines = [line for line in lines if line.startswith("Error: ")]
        for folder in ("issue-02", "issue-03", "issue-04"):
            matches = [
                line for line in error_lines if f"script/{folder}/" in line
            ]
            self.assertEqual(len(matches), 1, result.stdout)
        self.assertIn("symlink", " ".join(error_lines))
        self.assertIn("UTF-8", " ".join(error_lines))
        self.assertIn("malformed", " ".join(error_lines))
        self.assertEqual(self.file_snapshot(root), before)
        self.assertEqual(
            (outside.read_bytes(), outside.stat().st_mtime_ns),
            outside_before,
        )

    def test_bad_arguments_plain_one_line(self):
        root = self.make_book_tree()
        before = self.file_snapshot(root)
        for args in (
            ("--bogus",),
            ("-x",),
            ("extra",),
            ("--json",),
            ("--help", "--bogus"),
            ("1",),
        ):
            with self.subTest(args=args):
                result = self.run_book_summary(root, *args)
                self.assert_one_plain_error(result, "Error: ")
                self.assertNotIn(
                    "usage:", (result.stdout + result.stderr).lower()
                )
                self.assertNotIn("{", result.stdout)
                self.assertEqual(self.file_snapshot(root), before)
        help_result = self.run_book_summary(root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage:", help_result.stdout)


class TestWriteStatusHardening(StatusSummaryBase):
    def test_messy_tree_problems_stability_repeat_and_isolated_writes(self):
        base, root, canon_archive, book_archive = self.make_full_repo()
        self.add_script(root, "issue café")
        self.add_script(root, "issue-2")
        self.add_script(root, "issue-10", ref="CHR-999")
        self.add_script(root, "issue-04")
        extra = root / "script" / "issue-04" / "notes.txt"
        extra.write_text("keep notes\n", encoding="utf-8")
        (root / "script" / "issue-07").mkdir()
        panels = root / "panels" / "issue-07"
        panels.mkdir(parents=True)
        (panels / "issue-07_p01_inks.png").write_bytes(b"placeholder")
        (root / "script" / "issue-06").write_text(
            "a file named like an issue folder\n", encoding="utf-8"
        )
        malformed = SCRIPT_TEMPLATE.replace(
            "Canon references (character and faction IDs): {ref}",
            "Canon references (character and faction IDs) CHR-001",
        )
        self.add_script(root, "issue-08", text=malformed.format(ref="none"))
        bad_utf8 = root / "script" / "issue-09"
        bad_utf8.mkdir()
        (bad_utf8 / "script.md").write_bytes(
            b"\xff\xfe# bad\nPage count: 1\n"
        )
        outside = base / "outside-script.md"
        outside.write_text(
            SCRIPT_TEMPLATE.format(ref="CHR-999"), encoding="utf-8"
        )
        (root / "script" / "issue-05").mkdir()
        (root / "script" / "issue-05" / "script.md").symlink_to(outside)
        for rel, text in (
            ("story-bible/keep.md", "# Story sentinel\n"),
            ("roles.json", (REPO / "roles.json").read_text(encoding="utf-8")),
        ):
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        subprocess.run(
            ["git", "add", "-A"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        env = self.write_status_env(canon_archive, book_archive)
        outside_before = (outside.read_bytes(), outside.stat().st_mtime_ns)
        before = self.file_snapshot(root)

        first = self.run_write_status(root, env=env)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(first.stderr.strip(), "")
        self.assertNotIn("Traceback", first.stdout)
        self.assertIn("Wrote ", first.stdout)
        after = self.file_snapshot(root)
        self.assertEqual(
            set(after) - set(before),
            set(),
            f"new files: {sorted(set(after) - set(before))}",
        )
        changed = sorted(
            rel
            for rel in before
            if rel in after and before[rel] != after[rel]
        )
        self.assertEqual(changed, ["docs/STATUS.md"])
        for rel in before:
            if rel != "docs/STATUS.md":
                self.assertEqual(after[rel], before[rel], rel)
        self.assertEqual(
            (outside.read_bytes(), outside.stat().st_mtime_ns),
            outside_before,
        )

        status_path = root / "docs" / "STATUS.md"
        text = status_path.read_text(encoding="utf-8")
        self.assertIn(
            "Issues: 5 issues, 5 pages, 5 panels scripted.", text
        )
        headings = [
            line
            for line in text.splitlines()
            if line.startswith("#")
        ]
        self.assertEqual(
            headings,
            [
                "# Book Status",
                "## Canon entries",
                "## Book",
                "## Proposals",
                "## Checks",
                "## Next steps",
            ],
        )
        for folder in ("issue-05", "issue-08", "issue-09"):
            self.assertIn(f"script/{folder}/", text)
        self.assertIn("issue issue-10", text)
        self.assertIn("symlink", text)
        self.assertIn("UTF-8", text)
        self.assertIn("malformed", text)
        self.assertIn("CHR-999", text)

        first_bytes = status_path.read_bytes()
        fixed_mtime = 1_600_000_000_000_000_000
        os.utime(status_path, ns=(fixed_mtime, fixed_mtime))
        before_repeat = self.file_snapshot(root)
        second = self.run_write_status(root, env=env)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("Unchanged ", second.stdout)
        self.assertEqual(status_path.read_bytes(), first_bytes)
        self.assertEqual(status_path.stat().st_mtime_ns, fixed_mtime)
        self.assertEqual(self.file_snapshot(root), before_repeat)

        summary_one = self.run_book_summary(root)
        summary_two = self.run_book_summary(root)
        self.assertEqual(summary_one.returncode, 1)
        self.assertEqual(summary_one.stdout, summary_two.stdout)
        self.assertEqual(summary_one.stderr, summary_two.stderr)
        self.assertNotIn("Traceback", summary_one.stdout)
        self.assertIn(
            "Summary: 5 issues, 5 pages, 5 panels scripted, "
            "0 panels with art, 0 panels with lettering.",
            summary_one.stdout,
        )
        for folder in ("issue-05", "issue-08", "issue-09"):
            self.assertIn(f"script/{folder}/", summary_one.stdout)
        self.assertEqual(self.file_snapshot(root), before_repeat)
        self.assertEqual(
            (outside.read_bytes(), outside.stat().st_mtime_ns),
            outside_before,
        )

    def test_atomic_failures_leave_old_status_whole(self):
        module = self.load_write_status_module()
        root, canon = self.make_small_status_root()
        docs = root / "docs"
        status = docs / "STATUS.md"
        status.write_text("old status\n", encoding="utf-8")

        def run_main(extra=()):
            out = io.StringIO()
            argv = [
                "write_status.py",
                "--root",
                str(root),
                "--canon",
                str(canon),
                *extra,
            ]
            with mock.patch.object(
                module, "run_checks", return_value=([], [])
            ), mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
                code = module.main()
            return code, out.getvalue()

        status.chmod(0o444)
        try:
            code, out = run_main()
            self.assertEqual(code, 1)
            self.assertEqual(len(out.strip().splitlines()), 1, out)
            self.assertIn("Error: cannot write", out)
            self.assertNotIn("Traceback", out)
            self.assertEqual(status.read_text(encoding="utf-8"), "old status\n")
            self.assertEqual(
                sorted(path.name for path in docs.iterdir()),
                ["STATUS.md"],
            )
        finally:
            status.chmod(0o644)

        docs.chmod(0o555)
        try:
            code, out = run_main()
            self.assertEqual(code, 1)
            self.assertEqual(len(out.strip().splitlines()), 1, out)
            self.assertIn("Error: cannot write", out)
            self.assertEqual(status.read_text(encoding="utf-8"), "old status\n")
            self.assertEqual(
                sorted(path.name for path in docs.iterdir()),
                ["STATUS.md"],
            )
        finally:
            docs.chmod(0o755)

        with mock.patch.object(
            module.os, "replace", side_effect=OSError("disk full")
        ):
            code, out = run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertIn("Error: cannot write", out)
        self.assertIn("disk full", out)
        self.assertEqual(status.read_text(encoding="utf-8"), "old status\n")
        self.assertEqual(
            sorted(path.name for path in docs.iterdir()),
            ["STATUS.md"],
        )

    def test_repeat_unchanged_and_custom_output_only_documented_path(self):
        module = self.load_write_status_module()
        root, canon = self.make_small_status_root()
        docs = root / "docs"
        status = docs / "STATUS.md"
        status.write_text("old status\n", encoding="utf-8")
        fixed_mtime = 1_600_000_000_000_000_000
        os.utime(status, ns=(fixed_mtime, fixed_mtime))

        def run_main(extra=()):
            out = io.StringIO()
            argv = [
                "write_status.py",
                "--root",
                str(root),
                "--canon",
                str(canon),
                *extra,
            ]
            with mock.patch.object(
                module, "run_checks", return_value=([], [])
            ), mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
                code = module.main()
            return code, out.getvalue()

        code, out = run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("Wrote ", out)
        first_bytes = status.read_bytes()
        first_mtime = status.stat().st_mtime_ns
        os.utime(status, ns=(fixed_mtime, fixed_mtime))
        before = self.file_snapshot(root)
        code, out = run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("Unchanged ", out)
        self.assertEqual(status.read_bytes(), first_bytes)
        self.assertEqual(status.stat().st_mtime_ns, fixed_mtime)
        self.assertEqual(self.file_snapshot(root), before)

        alt = root / "alt" / "OTHER.md"
        before_alt = self.file_snapshot(root)
        alt_mtime = status.stat().st_mtime_ns
        code, out = run_main(("--output", "alt/OTHER.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("Wrote ", out)
        self.assertTrue(alt.is_file())
        self.assertIn("## Next steps", alt.read_text(encoding="utf-8"))
        self.assertEqual(status.stat().st_mtime_ns, alt_mtime)
        after_alt = self.file_snapshot(root)
        self.assertEqual(
            set(after_alt) - set(before_alt), {"alt/OTHER.md"}
        )
        self.assertEqual(
            sorted(
                rel
                for rel in before_alt
                if rel in after_alt and before_alt[rel] != after_alt[rel]
            ),
            [],
        )
        self.assertNotEqual(first_mtime, 0)

    def test_bad_arguments_plain_one_line_no_write(self):
        root = self.make_book_tree()
        (root / "docs").mkdir()
        (root / "docs" / "STATUS.md").write_text(
            "old status\n", encoding="utf-8"
        )
        before = self.file_snapshot(root)
        env = os.environ.copy()
        for key in (
            "CANON_REPO_PATH",
            "CANON_CLONE",
            "CANON_PATH",
            "CANON_DIR",
            "CANON_LIVE_PATH",
            "STATUS_INCLUDE_TESTS",
        ):
            env.pop(key, None)
        for args in (
            ("--bogus",),
            ("--root",),
            ("--canon",),
            ("--output",),
            ("--json",),
            ("extra",),
            ("--root", str(root), "--bogus"),
        ):
            with self.subTest(args=args):
                result = self.run_write_status(root, *args, env=env)
                self.assert_one_plain_error(result, "Error: ")
                self.assertNotIn(
                    "usage:", (result.stdout + result.stderr).lower()
                )
                self.assertNotIn("{", result.stdout)
                self.assertEqual(self.file_snapshot(root), before)
        help_result = self.run_write_status(root, "--help", env=env)
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("usage:", help_result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
