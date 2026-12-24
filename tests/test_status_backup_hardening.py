"""Adversarial hardening tests for write_status and backup_roundtrip_check."""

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
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[1]
WRITE_STATUS = REPO / "scripts" / "write_status.py"
ROUNDTRIP = REPO / "scripts" / "backup_roundtrip_check.py"
BACKUP = REPO / "scripts" / "book_backup.py"
RESTORE = REPO / "scripts" / "book_restore.py"

VALID_SCRIPT = (
    "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT\n\n"
    "Status: script\n"
    "Page count: 1\n"
    "Canon references (character and faction IDs): none\n"
    "Game tie-in (class, ability, level), if any:\n\n"
    "## Page 1\n"
    "### Panel 1\n"
    "- Caption: TEST FIXTURE ONLY fake caption.\n"
)

CANON_ROLES = {
    "roles": {"founder": {"title": "Owner", "perms": ["*"]}},
    "members": {"KingVacua": {"role": "founder"}},
}


def snapshot(root, skip=()):
    """Record files, links and folders without following symlinks."""
    snap = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if any(rel == item or rel.startswith(item + "/") for item in skip):
            continue
        if path.is_symlink():
            snap[rel] = ("link", os.readlink(path))
        elif path.is_file():
            info = path.lstat()
            data = path.read_bytes() if info.st_size <= 1_000_000 else None
            snap[rel] = ("file", info.st_size, info.st_mtime_ns, data)
        else:
            snap[rel] = ("dir",)
    return snap


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BaseCase(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def run_script(self, script, cwd, *args, env=None, timeout=60):
        full_env = os.environ.copy()
        full_env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env:
            full_env.update(env)
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd,
            env=full_env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )

    def assert_plain_error(self, result, forbidden=(), needle=None):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "", combined)
        self.assertNotIn("Traceback", combined)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn("usage", combined.lower())
        for value in forbidden:
            if value:
                self.assertNotIn(str(value), combined)
        if needle is not None:
            self.assertIn(needle, result.stdout)

    def assert_plain_fail(self, result, forbidden=(), needles=()):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "", combined)
        self.assertNotIn("Traceback", combined)
        self.assertNotIn("Traceback", result.stdout)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("FAIL: "), result.stdout)
        for value in forbidden:
            if value:
                self.assertNotIn(str(value), combined)
        for needle in needles:
            self.assertIn(needle, result.stdout)


class WriteStatusCase(BaseCase):
    def make_status_tree(self, base):
        root = base / "root"
        for folder in ("script", "panels", "lettering", "docs"):
            (root / folder).mkdir(parents=True)
        (root / "roles.json").write_text(
            (REPO / "roles.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        canon = base / "canon"
        (canon / "characters").mkdir(parents=True)
        (canon / "factions").mkdir()
        (canon / "roles.json").write_text(
            json.dumps(CANON_ROLES), encoding="utf-8"
        )
        return root, canon

    def status_env(self):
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
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["CANON_ARCHIVE_URL"] = "file:///nonexistent-canon.zip"
        env["VACUAINTERVAL_ARCHIVE_URL"] = "file:///nonexistent-book.zip"
        return env

    def run_status(self, root, *args, timeout=30):
        return self.run_script(
            WRITE_STATUS,
            root,
            *args,
            env=self.status_env(),
            timeout=timeout,
        )

    def run_module(self, module, root, canon, extra=()):
        out = io.StringIO()
        err = io.StringIO()
        argv = [
            "write_status.py",
            "--root",
            str(root),
            "--canon",
            str(canon),
            *extra,
        ]
        with mock.patch.object(
            module, "run_checks", return_value=(["repo integrity"], [])
        ), mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = module.main()
        return code, out.getvalue(), err.getvalue()

    def add_issue(self, root, folder, text=VALID_SCRIPT):
        issue = root / "script" / folder
        issue.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            (issue / "script.md").write_bytes(text)
        else:
            (issue / "script.md").write_text(text, encoding="utf-8")
        return issue

    def test_bad_arguments_and_status_paths_fail_plainly_without_writes(self):
        cases = (
            (("--bogus",), "Error:", "bogus"),
            (("--help", "--bogus"), "Error:", None),
            (("extra",), "Error:", None),
            (("--root",), "Error:", None),
            (("--output",), "Error:", None),
            (("--canon",), "Error:", None),
            (("--root", ""), "Error:", "root"),
            (("--output", ""), "Error:", "output"),
            (("--canon", ""), "Error:", "canon"),
            (("--output", "bad\nname"), "Error:", "control"),
            (("--output", "a" * 5000), "Error:", "too long"),
            (("--root", "missing-root"), "Error:", "missing-root"),
            (("--root", "roles.json"), "Error:", "roles.json"),
            (("--output", "../escape.md"), "Error:", "escape.md"),
            (("--output", "absolute-escape.md"), "Error:", "escape.md"),
            (("--output", "linkdir/inside.md"), "Error:", "inside.md"),
            (("--output", "docs/LINK.md"), "Error:", "LINK.md"),
            (("--output", "docs/LINK2.md"), "Error:", "LINK2.md"),
            (
                ("--output", "script/issue-01/script.md"),
                "Error:",
                "script.md",
            ),
        )
        for args, prefix, needle in cases:
            with self.subTest(args=args):
                base = self.make_temp()
                root, _canon = self.make_status_tree(base)
                status = root / "docs" / "STATUS.md"
                status.write_text("old status\n", encoding="utf-8")
                script = self.add_issue(root, "issue-01")
                outside = base / "target.md"
                outside.write_text("TARGET OLD\n", encoding="utf-8")
                inside_target = root / "docs" / "REAL.md"
                inside_target.write_text("INSIDE OLD\n", encoding="utf-8")
                (root / "docs" / "LINK.md").symlink_to(outside)
                (root / "docs" / "LINK2.md").symlink_to(inside_target)
                if args == ("--output", "linkdir/inside.md"):
                    (root / "linkdir").symlink_to(base, target_is_directory=True)
                elif args == ("--output", "absolute-escape.md"):
                    args = ("--output", str(base / "escape.md"))
                    needle = "escape.md"
                before = snapshot(root)
                result = self.run_status(root, *args)
                self.assertTrue(result.stdout.startswith(prefix), result.stdout)
                self.assert_plain_error(
                    result,
                    forbidden=(root, base),
                    needle=needle,
                )
                self.assertEqual(status.read_text(encoding="utf-8"), "old status\n")
                self.assertEqual(script.joinpath("script.md").read_text(encoding="utf-8"), VALID_SCRIPT)
                self.assertEqual(outside.read_text(encoding="utf-8"), "TARGET OLD\n")
                self.assertEqual(
                    inside_target.read_text(encoding="utf-8"), "INSIDE OLD\n"
                )
                self.assertFalse((base / "escape.md").exists())
                self.assertFalse((base / "inside.md").exists())
                self.assertFalse((base / "bad\nname").exists())
                self.assertFalse((root / "bad\nname").exists())
                self.assertEqual(snapshot(root), before)

        base = self.make_temp()
        root, _canon = self.make_status_tree(base)
        before = snapshot(root)
        for help_arg in ("--help", "-h"):
            with self.subTest(help=help_arg):
                result = self.run_status(root, help_arg)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                self.assertIn("usage", result.stdout.lower())
                self.assertNotIn(str(root), result.stdout)
                self.assertEqual(snapshot(root), before)

    def test_oversized_invalid_creates_unicode_and_codec_inputs_are_plain(self):
        module = load_module(WRITE_STATUS, "write_status_b42_inputs")

        def check_case(name, setup, needles, forbid=()):
            with self.subTest(case=name):
                base = self.make_temp()
                root, canon = self.make_status_tree(base)
                setup(root, base)
                before = snapshot(root, skip=("docs/STATUS.md",))
                code, out, err = self.run_module(module, root, canon)
                combined = out + err
                self.assertEqual(code, 0, combined)
                self.assertEqual(err, "", combined)
                self.assertNotIn("Traceback", combined)
                status = root / "docs" / "STATUS.md"
                self.assertTrue(status.is_file())
                text = status.read_text(encoding="utf-8")
                for needle in needles:
                    self.assertIn(needle, text)
                for bad in forbid:
                    self.assertNotIn(bad, text)
                for char in text:
                    self.assertNotIn(char, "\x00\x01\x1b\x7f")
                self.assertEqual(
                    snapshot(root, skip=("docs/STATUS.md",)), before
                )

        check_case(
            "invalid-utf8",
            lambda root, base: self.add_issue(
                root, "issue-01", b"# Issue 01: T\n\xff\xfe\n"
            ),
            ("script/issue-01", "UTF-8"),
        )
        def oversized(root, base):
            issue = root / "script" / "issue-02"
            issue.mkdir(parents=True)
            with open(issue / "script.md", "wb") as handle:
                handle.write(VALID_SCRIPT.encode("utf-8"))
                handle.truncate(8 * 1024 * 1024 + 1)
        check_case("oversized-script", oversized, ("script/issue-02", "too large"))

        def missing_script(root, base):
            folder = root / "script" / "issue-03"
            folder.mkdir()
            (folder / "notes.txt").write_text("keep\n", encoding="utf-8")
        check_case(
            "missing-script",
            missing_script,
            ("script/issue-03", "missing required file"),
        )

        def script_is_dir(root, base):
            folder = root / "script" / "issue-04"
            folder.mkdir()
            (folder / "script.md").mkdir()
        check_case(
            "script-is-directory",
            script_is_dir,
            ("script/issue-04", "not a regular file"),
        )

        def control_folder(root, base):
            self.add_issue(root, "issue-\x1b[31mred\nline")
        check_case(
            "control-folder",
            control_folder,
            ("control characters", "script/issue-?"),
            forbid=("\x1b",),
        )

        def surrogate_folder(root, base):
            raw = os.fsencode(str(root / "script")) + b"/issue-\xff"
            os.mkdir(raw)
            with open(raw + b"/script.md", "wb") as handle:
                handle.write(VALID_SCRIPT.encode("utf-8"))
        check_case(
            "surrogate-folder",
            surrogate_folder,
            ("not valid UTF-8", "script/issue-?"),
        )

        def unicode_folder(root, base):
            self.add_issue(
                root,
                "issue-caf\u00e9",
                VALID_SCRIPT.replace("fake caption.", "caf\u00e9 \u2014 ok."),
            )
        check_case("unicode-text", unicode_folder, ("issue-caf\u00e9",))

        def bad_roles(root, base):
            (root / "roles.json").write_text(
                json.dumps(
                    {
                        "roles": {"writer": {"title": 7, "perms": "x"}},
                        "members": [],
                    }
                ),
                encoding="utf-8",
            )
        check_case(
            "wrong-type-roles",
            bad_roles,
            ("Roles are still empty in the book",),
        )

        def symlink_lettering(root, base):
            self.add_issue(root, "issue-05")
            art = root / "panels" / "issue-05"
            art.mkdir(parents=True)
            (art / "issue-05_p01_inks.png").write_bytes(b"placeholder")
            outside = base / "outside-lettering.md"
            outside.write_text(
                "# Lettering: issue-05\n\n## Page 1\n### Panel 1\n"
                "- Balloons: fake.\n",
                encoding="utf-8",
            )
            outside_before = snapshot(base, skip=("root", "canon")).get(
                "outside-lettering.md"
            )
            (root / "lettering" / "issue-05.md").symlink_to(outside)
            self.addCleanup(
                lambda: self.assertEqual(
                    snapshot(base, skip=("root", "canon")).get(
                        "outside-lettering.md"
                    ),
                    outside_before,
                )
            )
        check_case(
            "symlink-lettering",
            symlink_lettering,
            ("without lettering",),
            forbid=("not final: finish review",),
        )

    def test_failed_replace_keeps_old_status_and_leaves_no_temp(self):
        module = load_module(WRITE_STATUS, "write_status_b42_atomic")
        base = self.make_temp()
        root, canon = self.make_status_tree(base)
        status = root / "docs" / "STATUS.md"
        status.write_text("old status\n", encoding="utf-8")
        out = io.StringIO()
        err = io.StringIO()
        argv = [
            "write_status.py",
            "--root",
            str(root),
            "--canon",
            str(canon),
        ]
        with mock.patch.object(
            module, "run_checks", return_value=(["repo integrity"], [])
        ), mock.patch.object(
            module.os, "replace", side_effect=OSError("disk full")
        ), mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = module.main()
        text = out.getvalue()
        combined = text + err.getvalue()
        self.assertEqual(code, 1, combined)
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("Traceback", combined)
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, text)
        self.assertTrue(lines[0].startswith("Error: "), text)
        self.assertIn("cannot write docs/STATUS.md", lines[0])
        self.assertIn("disk full", lines[0])
        self.assertNotIn(str(root), combined)
        self.assertNotIn(str(base), combined)
        self.assertEqual(status.read_text(encoding="utf-8"), "old status\n")
        self.assertEqual(
            sorted(path.name for path in (root / "docs").iterdir()),
            ["STATUS.md"],
        )


class BackupRoundtripCase(BaseCase):
    def make_repo(self, base):
        repo = base / "repo"
        (repo / "scripts").mkdir(parents=True)
        (repo / "scripts" / "backup_roundtrip_check.py").write_bytes(
            ROUNDTRIP.read_bytes()
        )
        for name in ("book_backup.py", "book_restore.py", "safe_write.py"):
            (repo / "scripts" / name).write_bytes(
                (REPO / "scripts" / name).read_bytes()
            )
        (repo / "roles.json").write_text(
            (REPO / "roles.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        issue = repo / "script" / "issue-01"
        issue.mkdir(parents=True)
        (issue / "script.md").write_text(
            VALID_SCRIPT, encoding="utf-8"
        )
        (repo / "lettering").mkdir()
        (repo / "lettering" / "issue-01.md").write_text(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            "- Balloons: TEST FIXTURE ONLY.\n",
            encoding="utf-8",
        )
        return repo

    def run_roundtrip(self, repo, *args, env=None, timeout=30):
        full_env = os.environ.copy()
        full_env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env:
            full_env.update(env)
        return subprocess.run(
            [
                sys.executable,
                str(repo / "scripts" / "backup_roundtrip_check.py"),
                *args,
            ],
            cwd=repo,
            env=full_env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )

    def wrap_child(self, repo, name, payload):
        real_name = name.replace(".py", "_real.py")
        script = repo / "scripts" / name
        real = repo / "scripts" / real_name
        script.rename(real)
        script.write_text(
            "import subprocess, sys\n"
            "from pathlib import Path\n"
            f"real = Path(__file__).with_name('{real_name}')\n"
            "run = subprocess.run([sys.executable, str(real), *sys.argv[1:]])\n"
            f"sys.stdout.buffer.write({payload!r})\n"
            "sys.stdout.flush()\n"
            "sys.exit(run.returncode)\n",
            encoding="utf-8",
        )

    def test_bad_arguments_fail_plainly_and_help_works(self):
        base = self.make_temp()
        repo = self.make_repo(base)
        before = snapshot(repo)
        cases = (
            ("--bogus",),
            ("--help", "--bogus"),
            ("extra",),
            ("bad\narg",),
            ("9" * 5000,),
        )
        for args in cases:
            with self.subTest(args=args):
                result = self.run_roundtrip(repo, *args)
                self.assert_plain_error(
                    result, forbidden=(repo, base), needle=None
                )
                self.assertEqual(snapshot(repo), before)
        for help_arg in ("--help", "-h"):
            with self.subTest(help=help_arg):
                result = self.run_roundtrip(repo, help_arg)
                self.assertEqual(
                    result.returncode, 0, result.stdout + result.stderr
                )
                self.assertEqual(result.stderr, "")
                self.assertIn("usage", result.stdout.lower())
                self.assertNotIn(str(repo), result.stdout)
                self.assertEqual(snapshot(repo), before)

    def test_roundtrip_is_deterministic_and_never_touches_real_content(self):
        base = self.make_temp()
        repo = self.make_repo(base)
        outside = base / "outside.md"
        outside.write_text("OUTSIDE\n", encoding="utf-8")
        (repo / "script" / "issue-01" / "link.md").symlink_to(outside)
        (repo / "story-bible").mkdir()
        story = repo / "story-bible" / "keep.md"
        story.write_text("# TEST FIXTURE ONLY story placeholder\n", encoding="utf-8")
        story.chmod(0o444)
        self.addCleanup(story.chmod, 0o644)
        before = snapshot(repo)
        outside_before = (outside.read_bytes(), outside.stat().st_mtime_ns)
        outputs = []
        for seed in ("0", "12345"):
            result = self.run_roundtrip(
                repo, env={"PYTHONHASHSEED": seed}, timeout=30
            )
            self.assertEqual(
                result.returncode, 0, result.stdout + result.stderr
            )
            self.assertEqual(result.stderr, "")
            self.assertEqual(
                result.stdout, "PASS: backup round trip is identical\n"
            )
            outputs.append((result.returncode, result.stdout, result.stderr))
            self.assertEqual(snapshot(repo), before)
            self.assertEqual(
                (outside.read_bytes(), outside.stat().st_mtime_ns),
                outside_before,
            )
        self.assertEqual(outputs[0], outputs[1])

    def test_missing_or_unusable_scripts_fail_plain_one_line(self):
        cases = (
            ("missing-backup", "book_backup.py", "missing"),
            ("dir-backup", "book_backup.py", "dir"),
            ("unreadable-backup", "book_backup.py", "mode0"),
            ("missing-restore", "book_restore.py", "missing"),
            ("dir-restore", "book_restore.py", "dir"),
        )
        for label, name, kind in cases:
            with self.subTest(case=label):
                base = self.make_temp()
                repo = self.make_repo(base)
                target = repo / "scripts" / name
                if kind == "missing":
                    target.unlink()
                elif kind == "dir":
                    target.unlink()
                    target.mkdir()
                else:
                    target.chmod(0)
                    self.addCleanup(target.chmod, 0o644)
                result = self.run_roundtrip(repo, timeout=20)
                self.assert_plain_fail(
                    result,
                    forbidden=(repo, base),
                    needles=(name,),
                )

    def test_timeout_and_silent_nonzero_exit_are_plain(self):
        base = self.make_temp()
        repo = self.make_repo(base)
        (repo / "scripts" / "book_backup.py").write_text(
            "import time\ntime.sleep(3)\n", encoding="utf-8"
        )
        started = time.monotonic()
        result = self.run_roundtrip(
            repo,
            env={"BACKUP_ROUNDTRIP_TIMEOUT": "0.2"},
            timeout=10,
        )
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.5, f"took {elapsed:.2f}s")
        self.assert_plain_fail(
            result,
            forbidden=(repo, base),
            needles=("timed out", "0.2"),
        )

        base = self.make_temp()
        repo = self.make_repo(base)
        (repo / "scripts" / "book_backup.py").write_text(
            "import sys\nsys.exit(3)\n", encoding="utf-8"
        )
        result = self.run_roundtrip(repo, timeout=20)
        self.assert_plain_fail(
            result,
            forbidden=(repo, base),
            needles=("exit 3", "no output"),
        )

        base = self.make_temp()
        repo = self.make_repo(base)
        (repo / "scripts" / "book_restore.py").write_text(
            "import sys\nsys.exit(4)\n", encoding="utf-8"
        )
        result = self.run_roundtrip(repo, timeout=20)
        self.assert_plain_fail(
            result,
            forbidden=(repo, base),
            needles=("exit 4", "no output"),
        )

    def test_garbage_output_fails_plain_one_line(self):
        cases = (
            ("backup-control", "book_backup.py", b"ok\x00bad\n", "backup zip"),
            ("backup-bad-utf8", "book_backup.py", b"bad\xff\xfe\n", "backup zip"),
            ("restore-control", "book_restore.py", b"ok\x00bad\n", "restore zip"),
        )
        for label, name, payload, tool in cases:
            with self.subTest(case=label):
                base = self.make_temp()
                repo = self.make_repo(base)
                self.wrap_child(repo, name, payload)
                result = self.run_roundtrip(repo, timeout=20)
                self.assert_plain_fail(
                    result,
                    forbidden=(repo, base),
                    needles=("garbage output", tool),
                )

    def test_symlink_roles_content_and_archive_are_refused_or_skipped(self):
        base = self.make_temp()
        repo = self.make_repo(base)
        real_roles = base / "real-roles.json"
        shutil.move(repo / "roles.json", real_roles)
        (repo / "roles.json").symlink_to(real_roles)
        before = (real_roles.read_bytes(), real_roles.stat().st_mtime_ns)
        result = self.run_roundtrip(repo, timeout=20)
        self.assert_plain_fail(
            result,
            forbidden=(repo, base),
            needles=("roles.json", "symlink"),
        )
        self.assertEqual(
            (real_roles.read_bytes(), real_roles.stat().st_mtime_ns), before
        )

        base = self.make_temp()
        repo = self.make_repo(base)
        script = repo / "scripts" / "book_backup.py"
        real = repo / "scripts" / "book_backup_real.py"
        script.rename(real)
        script.write_text(
            "import os, subprocess, sys\n"
            "from pathlib import Path\n"
            "real = Path(__file__).with_name('book_backup_real.py')\n"
            "run = subprocess.run([sys.executable, str(real), *sys.argv[1:]])\n"
            "if run.returncode != 0:\n"
            "    sys.exit(run.returncode)\n"
            "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
            "target = out.with_name(out.name + '.outside')\n"
            "os.replace(out, target)\n"
            "out.symlink_to(target)\n",
            encoding="utf-8",
        )
        result = self.run_roundtrip(repo, timeout=20)
        self.assert_plain_fail(
            result,
            forbidden=(repo, base),
            needles=("archive", "symlink"),
        )

        base = self.make_temp()
        repo = self.make_repo(base)
        outside = base / "outside-content"
        outside.mkdir()
        (outside / "evil.md").write_text("OUTSIDE\n", encoding="utf-8")
        shutil.rmtree(repo / "script")
        (repo / "script").symlink_to(outside, target_is_directory=True)
        module = load_module(ROUNDTRIP, "backup_roundtrip_b42_list")
        files = module.list_book_files(repo)
        self.assertNotIn("script/evil.md", files)
        self.assertIn("lettering/issue-01.md", files)
        self.assertIn("roles.json", files)

    def test_oversized_backup_files_fail_plainly_before_copy(self):
        base = self.make_temp()
        repo = self.make_repo(base)
        (repo / "roles.json").write_text(
            '{"roles":{},"members":{}}', encoding="utf-8"
        )
        module = load_module(ROUNDTRIP, "backup_roundtrip_b42_size")
        dest = base / "copied"
        dest.mkdir()
        with mock.patch.object(
            module, "MAX_BACKUP_FILE_BYTES", 100, create=True
        ):
            with self.assertRaises(Exception) as caught:
                module.copy_book(repo, dest)
        text = str(caught.exception)
        self.assertIn("too large", text)
        self.assertIn("script/issue-01/script.md", text)
        self.assertNotIn(str(repo), text)
        self.assertNotIn(str(base), text)

        base = self.make_temp()
        repo = self.make_repo(base)
        (repo / "script" / "issue-01" / "a.md").write_text(
            "12345678", encoding="utf-8"
        )
        (repo / "script" / "issue-01" / "b.md").write_text(
            "12345678", encoding="utf-8"
        )
        module = load_module(ROUNDTRIP, "backup_roundtrip_b42_total")
        dest = base / "copied"
        dest.mkdir()
        with mock.patch.object(
            module, "MAX_BACKUP_FILE_BYTES", 100, create=True
        ), mock.patch.object(
            module, "MAX_BACKUP_TOTAL_BYTES", 10, create=True
        ):
            with self.assertRaises(Exception) as caught:
                module.copy_book(repo, dest)
        text = str(caught.exception)
        self.assertIn("too large", text)
        self.assertNotIn(str(repo), text)
        self.assertNotIn(str(base), text)


if __name__ == "__main__":
    unittest.main()
