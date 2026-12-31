"""Adversarial hardening tests for the check runner scripts.

Each test uses a small temp repository or temp copy only. No network.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
CHECK_ALL = SCRIPTS / "check_all.py"
CI_CHECK = SCRIPTS / "ci_check.py"
DOC_TRUTH = SCRIPTS / "doc_truth_check.py"
ISSUE_SCRIPT = SCRIPTS / "issue_script_check.py"
ROLES_CHECK = SCRIPTS / "roles_check.py"

ENV_KEYS = (
    "ACTOR",
    "GITHUB_ACTOR",
    "BASE_SHA",
    "CHECK_ALL_ACTOR",
    "CHECK_ALL_RULE_TIMEOUT",
    "DOC_TRUTH_COMMAND_TIMEOUT",
    "PYTHONDONTWRITEBYTECODE",
)

RULE_SCRIPTS = (
    "ci_check.py",
    "wiring_check.py",
    "issue_script_check.py",
    "canon_ref_check.py",
    "canon_sources_check.py",
    "lettering_check.py",
    "art_check.py",
    "roles_check.py",
    "build_preview.py",
    "book_summary.py",
    "readiness.py",
    "issue_status.py",
    "backup_roundtrip_check.py",
    "doc_truth_check.py",
    "print_check.py",
    "spec_drift_check.py",
    "page_plan_check.py",
    "continuity_check.py",
    "book_rehearsal.py",
    "lfs_check.py",
    "ship_status.py",
    "art_sizes.py",
    "art_review.py",
    "art_queue.py",
    "art_drift.py",
    "art_intake.py",
    "art_record_fault_scan.py",
    "art_repair_queue.py",
    "art_decisions_report.py",
    "art_character_check.py",
    "art_answer_sheet.py",
    "preflight.py",
    "check_write_safety.py",
)

GOOD_SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 1
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Page 1
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.
- Caption: Placeholder caption.
- Dialogue (CHARACTER): Placeholder line.
- SFX:
- Art notes: Placeholder note.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""


def sample_roles():
    return {
        "roles": {
            "founder": {"title": "Owner", "perms": ["*"]},
            "editor": {"title": "Editor", "perms": ["*"]},
            "writer": {
                "title": "Writer",
                "perms": ["script.write", "outline.write", "repo.pr"],
            },
            "penciller": {"title": "Penciller", "perms": ["panels.write"]},
            "inker": {"title": "Inker", "perms": ["panels.write"]},
            "colorist": {"title": "Colorist", "perms": ["panels.write"]},
            "letterer": {"title": "Letterer", "perms": ["lettering.write"]},
            "guest": {"title": "Observer", "perms": ["repo.read"]},
        },
        "members": {
            "KingVacua": {"role": "founder"},
            "Ada": {"role": "editor"},
            "Alex": {"role": "writer"},
            "Dana": {"role": "penciller"},
            "Ian": {"role": "inker"},
            "Cara": {"role": "colorist"},
            "Lee": {"role": "letterer"},
            "Gus": {"role": "guest"},
        },
    }


def unreadable(path):
    path.chmod(0)
    return path


def oversized(path, limit=8 * 1024 * 1024):
    path.write_bytes(b"x")
    with open(path, "r+b") as handle:
        handle.truncate(limit + 1)
    return path


class FixtureCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b40-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.outside = self.base / "outside"
        self.outside.mkdir()

    def run_script(
        self, script, cwd, args=(), env_extra=None, seed=None, timeout=30
    ):
        env = os.environ.copy()
        for key in ENV_KEYS:
            env.pop(key, None)
        if env_extra:
            env.update(env_extra)
        if seed is not None:
            env["PYTHONHASHSEED"] = str(seed)
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )

    def assert_one_plain_error(self, result, needles=()):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(result.stderr.strip(), "", combined)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, combined)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])
        self.assertNotIn("usage:", combined.lower())
        for needle in needles:
            self.assertIn(needle, lines[0])

    def assert_no_traceback(self, result):
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def new_dir(self, prefix):
        return Path(tempfile.mkdtemp(dir=self.base, prefix=prefix + "-"))

    def make_check_all_repo(self):
        root = self.new_dir("runner")
        (root / "scripts").mkdir(parents=True)
        (root / "tests").mkdir()
        for name in RULE_SCRIPTS:
            (root / "scripts" / name).write_text(
                "print('OK')\n", encoding="utf-8"
            )
        (root / "tests" / "test_ok.py").write_text(
            "import unittest\n\n"
            "class TestOk(unittest.TestCase):\n"
            "    def test_ok(self):\n"
            "        pass\n",
            encoding="utf-8",
        )
        return root

    @staticmethod
    def set_rule(root, name, content):
        (root / "scripts" / name).write_text(content, encoding="utf-8")

    def make_git_repo(self):
        root = self.new_dir("gitrepo")
        subprocess.run(
            ["git", "init", "-q"], cwd=root, check=True, capture_output=True
        )
        (root / "roles.json").write_text(
            json.dumps(sample_roles()), encoding="utf-8"
        )
        (root / ".gitattributes").write_text(
            "*.png filter=lfs diff=lfs merge=lfs -text\n"
        )
        (root / "README.md").write_text("# Test\n", encoding="utf-8")
        self.git(root, "add", "-A")
        return root

    @staticmethod
    def git(root, *args):
        subprocess.run(
            ["git", *args],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )

    def make_issue_repo(self):
        root = self.new_dir("issuerepo")
        (root / "script").mkdir(parents=True)
        (root / "script" / "README.md").write_text("# Scripts\n", encoding="utf-8")
        return root

    @staticmethod
    def add_issue(root, text=GOOD_SCRIPT, name="issue-01"):
        issue = root / "script" / name
        issue.mkdir(parents=True, exist_ok=True)
        (issue / "script.md").write_text(text, encoding="utf-8")
        return issue

    def make_doc_repo(self):
        root = self.new_dir("docrepo")
        (root / "docs").mkdir(parents=True)
        (root / "scripts").mkdir()
        (root / "tests").mkdir()
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / "docs" / "GUIDE.md").write_text("# Guide\n", encoding="utf-8")
        (root / "scripts" / "tool.py").write_text(
            "import sys\n"
            "if '--help' in sys.argv:\n"
            "    print('usage: tool')\n"
            "    raise SystemExit(0)\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        (root / "scripts" / "check_all.py").write_text(
            "def build_checks():\n"
            "    return [('one', []), ('two', []), ('three', [])]\n",
            encoding="utf-8",
        )
        (root / "tests" / "test_sample.py").write_text(
            "import unittest\n\n"
            "class TestSample(unittest.TestCase):\n"
            "    def test_a(self):\n"
            "        pass\n"
            "    def test_b(self):\n"
            "        pass\n",
            encoding="utf-8",
        )
        (root / ".github" / "workflows" / "ci.yml").write_text(
            "name: ci\n", encoding="utf-8"
        )
        (root / "README.md").write_text(
            "# Test Repo\n\n"
            "See `docs/GUIDE.md`.\n\n"
            "Run `python scripts/tool.py`.\n\n"
            "This repo has 2 tests and runs 3 checks. "
            "See `.github/workflows/ci.yml`.\n",
            encoding="utf-8",
        )
        return root

    def make_roles_repo(self, roles=None, raw=None):
        root = self.new_dir("rolesrepo")
        path = root / "roles.json"
        if raw is not None:
            path.write_text(raw, encoding="utf-8")
        else:
            path.write_text(
                json.dumps(sample_roles() if roles is None else roles),
                encoding="utf-8",
            )
        return root

    @staticmethod
    def snapshot(root):
        data = {}
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                data[rel] = ("link",
                os.readlink(path))
            elif path.is_dir():
                data[rel] = ("dir", stat.S_IMODE(path.stat().st_mode))
            elif path.is_file():
                data[rel] = (
                    "file",
                    path.read_bytes(),
                    stat.S_IMODE(path.stat().st_mode),
                )
        return data


class TestCheckAllHardening(FixtureCase):
    def test_bad_arguments_one_plain_error_and_help_is_plain(self):
        root = self.make_check_all_repo()
        for args in (
            ("--bogus",),
            ("--help", "--bogus"),
            ("extra",),
            ("--timeout", "1"),
        ):
            with self.subTest(args=args):
                result = self.run_script(CHECK_ALL, root, args=args)
                expected = "bogus" if "--bogus" in args else args[0]
                self.assert_one_plain_error(result, (expected,))
        help_result = self.run_script(CHECK_ALL, root, args=("--help",))
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage", help_result.stdout)
        self.assert_no_traceback(help_result)

    def test_crashing_timeout_garbage_and_silent_nonzero_rules_are_plain(self):
        cases = (
            (
                "crash",
                "raise RuntimeError('boom')\n",
                None,
                ("crash", "lettering", "runtimeerror", "boom"),
            ),
            ("timeout", "import time\ntime.sleep(5)\n", "1", ("timeout", "lettering")),
            (
                "garbage",
                "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe\\x00bad\\n')\n",
                None,
                ("garbage", "lettering"),
            ),
            ("garbage text", "print('\\x01\\x02bad')\n", None, ("garbage", "lettering")),
            ("nonzero no finding", "import sys\nsys.exit(1)\n", None, ("finding", "lettering")),
        )
        for label, content, timeout, needles in cases:
            with self.subTest(label=label):
                root = self.make_check_all_repo()
                self.set_rule(root, "lettering_check.py", content)
                env = {"CHECK_ALL_RULE_TIMEOUT": timeout} if timeout else None
                result = self.run_script(CHECK_ALL, root, env_extra=env, timeout=10)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assert_no_traceback(result)
                self.assertIn("FAIL lettering", result.stdout)
                self.assertIn("PASS repo integrity", result.stdout)
                self.assertIn("PASS tests", result.stdout)
                self.assertIn("FAILED: 1 check(s) failed: lettering", result.stdout)
                error_lines = [
                    line for line in result.stdout.splitlines()
                    if line.strip().startswith("Error:")
                ]
                self.assertEqual(len(error_lines), 1, result.stdout)
                for needle in needles:
                    self.assertIn(needle, error_lines[0].lower())
                self.assertNotIn("\xff", result.stdout)

    def test_missing_and_syntax_broken_rule_scripts_are_plain_and_continue(self):
        for label, mutate, needle in (
            ("missing", lambda p: p.unlink(), "missing"),
            ("syntax", lambda p: p.write_text("def broken(\n", encoding="utf-8"), "syntax"),
            (
                "symlink",
                lambda p: (
                    p.unlink(),
                    p.symlink_to(self.outside / "evil.py"),
                ),
                "symlink",
            ),
            ("oversized", lambda p: oversized(p), "too large"),
            ("unreadable", lambda p: unreadable(p), "permission denied"),
        ):
            with self.subTest(label=label):
                root = self.make_check_all_repo()
                target = root / "scripts" / "lettering_check.py"
                if label == "symlink":
                    (self.outside / "evil.py").write_text(
                        "print('OK')\n", encoding="utf-8"
                    )
                mutate(target)
                result = self.run_script(CHECK_ALL, root)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assert_no_traceback(result)
                self.assertIn("FAIL lettering", result.stdout)
                self.assertIn("PASS repo integrity", result.stdout)
                self.assertIn("PASS tests", result.stdout)
                self.assertIn(needle, result.stdout.lower())
                error_lines = [
                    line for line in result.stdout.splitlines()
                    if line.strip().startswith("Error:")
                ]
                self.assertEqual(len(error_lines), 1, result.stdout)

    def test_rules_run_on_temp_copy_and_never_write_into_repo(self):
        root = self.make_check_all_repo()
        self.set_rule(
            root,
            "lettering_check.py",
            "from pathlib import Path\n"
            "Path('leak.txt').write_text('written')\n"
            "print('OK')\n",
        )
        before = self.snapshot(root)
        result = self.run_script(CHECK_ALL, root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK: all 15 checks passed", result.stdout)
        self.assertEqual(before, self.snapshot(root))
        self.assertFalse((root / "leak.txt").exists())
        self.assertFalse(any(root.rglob("__pycache__")))

    def test_bad_roles_json_inputs_fail_plainly(self):
        for label in ("symlink", "oversized", "invalid utf8", "wrong type"):
            with self.subTest(label=label):
                root = self.make_check_all_repo()
                roles = root / "roles.json"
                if label == "symlink":
                    (self.outside / "roles.json").write_text(
                        json.dumps(sample_roles()), encoding="utf-8"
                    )
                    roles.symlink_to(self.outside / "roles.json")
                elif label == "oversized":
                    oversized(roles)
                elif label == "invalid utf8":
                    roles.write_bytes(b"\xff\xfe")
                else:
                    roles.mkdir()
                result = self.run_script(CHECK_ALL, root)
                self.assert_one_plain_error(result, ("roles.json",))

    def test_output_is_deterministic_across_hash_seeds(self):
        root = self.make_check_all_repo()
        self.set_rule(root, "lettering_check.py", "raise RuntimeError('boom')\n")
        first = self.run_script(CHECK_ALL, root, seed=0)
        second = self.run_script(CHECK_ALL, root, seed=12345)
        self.assertEqual(first.returncode, 1)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.stderr, second.stderr)


class TestCiCheckHardening(FixtureCase):
    def test_bad_arguments_one_plain_error_and_help(self):
        root = self.make_git_repo()
        for args in (("--bogus",), ("extra",), ("--help", "--bogus")):
            with self.subTest(args=args):
                result = self.run_script(CI_CHECK, root, args=args)
                self.assert_one_plain_error(result)
        help_result = self.run_script(CI_CHECK, root, args=("--help",))
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("usage", help_result.stdout.lower())

    def test_missing_git_repository_fails_plainly(self):
        root = self.base / "nogit"
        root.mkdir()
        result = self.run_script(CI_CHECK, root)
        self.assert_one_plain_error(result, ("git",))

    def test_roles_json_bad_inputs_fail_plainly(self):
        for label in (
            "missing",
            "symlink",
            "oversized",
            "unreadable",
            "wrong type",
            "invalid utf8",
            "invalid json",
        ):
            with self.subTest(label=label):
                root = self.make_git_repo()
                roles = root / "roles.json"
                if label == "missing":
                    roles.unlink()
                elif label == "symlink":
                    target = self.outside / "roles.json"
                    target.write_text(json.dumps(sample_roles()), encoding="utf-8")
                    roles.unlink()
                    roles.symlink_to(target)
                elif label == "oversized":
                    oversized(roles)
                elif label == "unreadable":
                    unreadable(roles)
                elif label == "wrong type":
                    roles.unlink()
                    roles.mkdir()
                elif label == "invalid utf8":
                    roles.write_bytes(b"\xff\xfe")
                else:
                    roles.write_text("{bad", encoding="utf-8")
                result = self.run_script(CI_CHECK, root)
                self.assert_one_plain_error(result, ("roles.json",))

    def test_tracked_file_faults_fail_plainly_and_other_files_checked(self):
        cases = ("missing", "symlink", "unreadable", "invalid utf8", "oversized")
        for label in cases:
            with self.subTest(label=label):
                root = self.make_git_repo()
                readme = root / "README.md"
                if label == "missing":
                    readme.unlink()
                elif label == "symlink":
                    target = self.outside / "README.md"
                    target.write_text("# Outside\n", encoding="utf-8")
                    readme.unlink()
                    readme.symlink_to(target)
                elif label == "unreadable":
                    unreadable(readme)
                elif label == "invalid utf8":
                    readme.write_bytes(b"\xff\xfe")
                else:
                    with open(readme, "r+b") as handle:
                        handle.truncate(5 * 1024 * 1024 + 1)
                (root / "conflict.md").write_text(
                    "<<<<<<< HEAD\n", encoding="utf-8"
                )
                self.git(root, "add", "conflict.md")
                result = self.run_script(CI_CHECK, root)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assert_no_traceback(result)
                self.assertIn("README.md", result.stdout)
                self.assertIn("unresolved merge conflict markers", result.stdout)
                self.assertTrue(
                    any(
                        line.startswith("Error:")
                        for line in result.stdout.splitlines()
                    ),
                    result.stdout,
                )

    def test_real_faults_still_fail_and_valid_binary_is_allowed(self):
        root = self.make_git_repo()
        (root / "panels").mkdir()
        (root / "panels" / "issue-01_p01_inks.png").write_bytes(b"\xff\xfe\x00")
        (root / "script" / "issue-01").mkdir(parents=True)
        (root / "script" / "issue-01" / "script.md").write_text(
            "# Issue 01: Broken\n\nStatus: script\n", encoding="utf-8"
        )
        self.git(root, "add", "-A")
        result = self.run_script(CI_CHECK, root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing required section '## Summary'", result.stdout)
        self.assert_no_traceback(result)

    def test_deterministic_and_read_only(self):
        root = self.make_git_repo()
        (root / "conflict.md").write_text("<<<<<<< HEAD\n", encoding="utf-8")
        self.git(root, "add", "conflict.md")
        before = self.snapshot(root)
        first = self.run_script(CI_CHECK, root, seed=0)
        second = self.run_script(CI_CHECK, root, seed=12345)
        self.assertEqual(first.returncode, 1)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.stderr, second.stderr)
        self.assertEqual(before, self.snapshot(root))


class TestIssueScriptHardening(FixtureCase):
    def test_bad_arguments_one_plain_error_and_help(self):
        root = self.make_issue_repo()
        for args in (
            ("--help", "--bogus"),
            ("a", "b"),
            ("-x",),
            ("../outside",),
        ):
            with self.subTest(args=args):
                result = self.run_script(ISSUE_SCRIPT, root, args=args)
                self.assert_one_plain_error(result)
        help_result = self.run_script(ISSUE_SCRIPT, root, args=("--help",))
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("usage", help_result.stdout.lower())

    def test_script_root_bad_inputs_fail_plainly(self):
        for label in ("missing", "file", "symlink", "unreadable"):
            with self.subTest(label=label):
                root = self.make_issue_repo()
                script_dir = root / "script"
                if label == "missing":
                    for child in sorted(script_dir.rglob("*"), reverse=True):
                        if child.is_file():
                            child.unlink()
                    script_dir.rmdir()
                    needle = "missing"
                elif label == "file":
                    for child in sorted(script_dir.rglob("*"), reverse=True):
                        if child.is_file():
                            child.unlink()
                    script_dir.rmdir()
                    script_dir.write_text("not a folder\n", encoding="utf-8")
                    needle = "not a folder"
                elif label == "symlink":
                    for child in sorted(script_dir.rglob("*"), reverse=True):
                        if child.is_file():
                            child.unlink()
                    script_dir.rmdir()
                    target = self.outside / "script"
                    target.mkdir()
                    (target / "issue-01").mkdir()
                    (target / "issue-01" / "script.md").write_text(
                        GOOD_SCRIPT, encoding="utf-8"
                    )
                    script_dir.symlink_to(target)
                    needle = "symlink"
                else:
                    unreadable(script_dir)
                    needle = "permission denied"
                result = self.run_script(ISSUE_SCRIPT, root)
                self.assert_one_plain_error(result, (needle,))
                self.assertIn("script", result.stdout)

    def test_issue_script_bad_inputs_fail_plainly(self):
        mutations = (
            ("empty", lambda p: p.write_bytes(b""), "empty"),
            ("invalid utf8", lambda p: p.write_bytes(b"\xff\xfe"), "UTF-8"),
            (
                "symlink",
                lambda p: (p.unlink(), p.symlink_to(self.outside / "script.md")),
                "symlink",
            ),
            ("wrong type", lambda p: (p.unlink(), p.mkdir()), "regular file"),
            ("unreadable", lambda p: unreadable(p), "permission denied"),
            ("oversized", lambda p: oversized(p), "too large"),
            (
                "huge number",
                lambda p: p.write_text(
                    GOOD_SCRIPT.replace("## Page 1", "## Page " + "9" * 5000),
                    encoding="utf-8",
                ),
                "page",
            ),
        )
        for label, mutate, needle in mutations:
            with self.subTest(label=label):
                root = self.make_issue_repo()
                issue = self.add_issue(root)
                mutate(issue / "script.md")
                result = self.run_script(ISSUE_SCRIPT, root)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assert_no_traceback(result)
                self.assertIn("issue-01", result.stdout)
                self.assertIn(needle, result.stdout)
                self.assertTrue(
                    any(
                        line.startswith("Error:")
                        for line in result.stdout.splitlines()
                    )
                    or "problem(s):" in result.stdout,
                    result.stdout,
                )

    def test_missing_issue_script_and_symlinked_issue_folder_are_plain(self):
        root = self.make_issue_repo()
        issue = root / "script" / "issue-01"
        issue.mkdir()
        (issue / "notes.md").write_text("# Notes\n", encoding="utf-8")
        result = self.run_script(ISSUE_SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assert_no_traceback(result)
        self.assertIn("script/issue-01", result.stdout)
        self.assertIn("missing required file 'script.md'", result.stdout)

        root = self.make_issue_repo()
        target = self.outside / "issue-01"
        target.mkdir()
        (target / "script.md").write_text(GOOD_SCRIPT, encoding="utf-8")
        (root / "script" / "issue-01").symlink_to(target)
        result = self.run_script(ISSUE_SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assert_no_traceback(result)
        self.assertIn("script/issue-01", result.stdout)
        self.assertIn("symlink", result.stdout)

    def test_one_bad_issue_does_not_hide_another_fault(self):
        root = self.make_issue_repo()
        self.add_issue(root, text="", name="issue-01")
        self.add_issue(
            root,
            text=GOOD_SCRIPT.replace("## Summary\n", ""),
            name="issue-02",
        )
        result = self.run_script(ISSUE_SCRIPT, root)
        self.assertEqual(result.returncode, 1)
        self.assert_no_traceback(result)
        self.assertIn("script/issue-01/script.md", result.stdout)
        self.assertIn("script/issue-02/script.md", result.stdout)
        self.assertIn("missing required section '## Summary'", result.stdout)

    def test_valid_unicode_script_passes_and_is_read_only(self):
        root = self.make_issue_repo()
        self.add_issue(
            root,
            text=GOOD_SCRIPT.replace(
                "Placeholder caption.", "Café — 世界 caption."
            ),
        )
        before = self.snapshot(root)
        first = self.run_script(ISSUE_SCRIPT, root, seed=0)
        second = self.run_script(ISSUE_SCRIPT, root, seed=12345)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(before, self.snapshot(root))
        self.assertFalse(any(root.rglob("__pycache__")))


class TestDocTruthHardening(FixtureCase):
    def test_bad_arguments_one_plain_error_and_help(self):
        root = self.make_doc_repo()
        for args in (
            ("--bogus",),
            ("--root",),
            ("--root", ""),
            ("--root", "../outside"),
            ("--help", "--bogus"),
            ("extra",),
        ):
            with self.subTest(args=args):
                result = self.run_script(DOC_TRUTH, root, args=args)
                self.assert_one_plain_error(result)
        help_result = self.run_script(DOC_TRUTH, root, args=("--help",))
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("usage", help_result.stdout.lower())

    def test_bad_root_inputs_fail_plainly(self):
        root = self.make_doc_repo()
        missing = self.base / "missing-root"
        file_root = self.base / "file-root"
        file_root.write_text("x", encoding="utf-8")
        link_root = self.base / "link-root"
        link_root.symlink_to(root)
        for path, needle in (
            (missing, "missing-root"),
            (file_root, "file-root"),
            (link_root, "symlink"),
        ):
            with self.subTest(path=path.name):
                result = self.run_script(DOC_TRUTH, root, args=("--root", str(path)))
                self.assert_one_plain_error(result, (needle,))

    def test_bad_doc_workflow_and_test_inputs_fail_plainly(self):
        for label, mutate, named in (
            ("doc symlink", lambda r: self._replace_link(r / "docs" / "GUIDE.md"), "docs/GUIDE.md"),
            ("doc oversized", lambda r: oversized(r / "docs" / "GUIDE.md"), "docs/GUIDE.md"),
            ("doc unreadable", lambda r: unreadable(r / "docs" / "GUIDE.md"), "docs/GUIDE.md"),
            ("doc invalid utf8", lambda r: (r / "docs" / "GUIDE.md").write_bytes(b"\xff\xfe"), "docs/GUIDE.md"),
            ("doc wrong type", lambda r: self._replace_dir(r / "docs" / "GUIDE.md"), "docs/GUIDE.md"),
            ("workflow symlink", lambda r: self._replace_link(r / ".github" / "workflows" / "ci.yml"), ".github/workflows/ci.yml"),
            ("test invalid utf8", lambda r: (r / "tests" / "test_bad.py").write_bytes(b"\xff\xfe"), "tests/test_bad.py"),
        ):
            with self.subTest(label=label):
                root = self.make_doc_repo()
                mutate(root)
                result = self.run_script(DOC_TRUTH, root)
                self.assert_one_plain_error(result, (named,))

    def _replace_link(self, path, target=None):
        if target is None:
            target = self.outside / path.name
            target.write_text("# Outside\n", encoding="utf-8")
        if path.exists() or path.is_symlink():
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()
        path.symlink_to(target)

    def _replace_dir(self, path):
        if path.is_symlink() or path.is_file():
            path.unlink()
        path.mkdir()

    def test_rule_script_faults_are_one_plain_finding_and_others_still_run(self):
        cases = (
            (
                "missing",
                lambda r: (r / "scripts" / "tool.py").unlink(),
                "missing",
            ),
            (
                "syntax",
                lambda r: (r / "scripts" / "tool.py").write_text(
                    "def broken(\n", encoding="utf-8"
                ),
                "syntax",
            ),
            (
                "crash",
                lambda r: (r / "scripts" / "tool.py").write_text(
                    "raise RuntimeError('boom')\n", encoding="utf-8"
                ),
                "crash",
            ),
            (
                "garbage",
                lambda r: (r / "scripts" / "tool.py").write_text(
                    "import sys\n"
                    "sys.stdout.buffer.write(b'\\xff\\xfe\\x00bad')\n",
                    encoding="utf-8",
                ),
                "garbage",
            ),
            (
                "nonzero no output",
                lambda r: (r / "scripts" / "tool.py").write_text(
                    "import sys\nsys.exit(1)\n", encoding="utf-8"
                ),
                "exit 1",
            ),
            (
                "timeout",
                lambda r: (r / "scripts" / "tool.py").write_text(
                    "import time\ntime.sleep(5)\n", encoding="utf-8"
                ),
                "timed out",
            ),
            (
                "symlink",
                lambda r: self._replace_link(r / "scripts" / "tool.py"),
                "symlink",
            ),
            (
                "oversized",
                lambda r: oversized(r / "scripts" / "tool.py"),
                "too large",
            ),
        )
        for label, mutate, needle in cases:
            with self.subTest(label=label):
                root = self.make_doc_repo()
                mutate(root)
                (root / "docs" / "GUIDE.md").write_text(
                    "See `docs/MISSING.md`.\n", encoding="utf-8"
                )
                result = self.run_script(
                    DOC_TRUTH,
                    root,
                    env_extra={"DOC_TRUTH_COMMAND_TIMEOUT": "0.2"},
                    timeout=10,
                )
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assert_no_traceback(result)
                self.assertIn("scripts/tool.py", result.stdout)
                self.assertIn(needle, result.stdout.lower())
                self.assertIn("docs/MISSING.md", result.stdout)
                self.assertNotIn("usage: tool", result.stderr.lower())

    def test_bad_check_all_script_fails_without_traceback(self):
        for label, mutate, needle in (
            ("syntax", lambda r: (r / "scripts" / "check_all.py").write_text(
                "def broken(\n", encoding="utf-8"), "syntax"),
            ("symlink", lambda r: self._replace_link(r / "scripts" / "check_all.py"), "symlink"),
        ):
            with self.subTest(label=label):
                root = self.make_doc_repo()
                mutate(root)
                result = self.run_script(DOC_TRUTH, root)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assert_no_traceback(result)
                self.assertIn("scripts/check_all.py", result.stdout)
                self.assertIn(needle, result.stdout.lower())

    def test_read_only_never_writes_bytecode(self):
        root = self.make_doc_repo()
        (root / "scripts" / "helper.py").write_text(
            "VALUE = 1\n", encoding="utf-8"
        )
        (root / "scripts" / "tool.py").write_text(
            "import sys\n"
            "import helper\n"
            "if '--help' in sys.argv:\n"
            "    print('usage: tool')\n"
            "    raise SystemExit(0)\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        before = self.snapshot(root)
        result = self.run_script(DOC_TRUTH, root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK: doc truth passed all checks", result.stdout)
        self.assertEqual(before, self.snapshot(root))
        self.assertFalse(any(root.rglob("__pycache__")))

    def test_deterministic_output_across_hash_seeds(self):
        root = self.make_doc_repo()
        (root / "docs" / "GUIDE.md").write_text(
            "See `docs/MISSING.md`.\n", encoding="utf-8"
        )
        first = self.run_script(DOC_TRUTH, root, seed=0)
        second = self.run_script(DOC_TRUTH, root, seed=12345)
        self.assertEqual(first.returncode, 1)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.stderr, second.stderr)


class TestRolesCheckHardening(FixtureCase):
    @staticmethod
    def run_roles(root, *args, env_extra=None, seed=None):
        env = os.environ.copy()
        for key in ENV_KEYS:
            env.pop(key, None)
        if env_extra:
            env.update(env_extra)
        if seed is not None:
            env["PYTHONHASHSEED"] = str(seed)
        return subprocess.run(
            [sys.executable, str(ROLES_CHECK), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_bad_arguments_one_plain_error_and_help(self):
        root = self.make_roles_repo()
        for args in (
            ("--bogus",),
            ("--actor", "Alex", "--bogus"),
            ("--actor",),
            ("--actor", "Alex", "--files-from"),
            ("--help", "--bogus"),
        ):
            with self.subTest(args=args):
                result = self.run_roles(root, *args)
                self.assert_one_plain_error(result)
        help_result = self.run_roles(root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("usage", help_result.stdout.lower())

    def test_roles_json_bad_inputs_fail_one_plain_error(self):
        bad_shapes = (
            ("top list", "[]"),
            (
                "duplicate key",
                '{"roles": {}, "roles": {}, "members": {}}',
            ),
            (
                "unhashable member role",
                '{"roles": {"founder": {"perms": ["*"]}}, '
                '"members": {"KingVacua": {"role": []}}}',
            ),
            (
                "bad perms entry",
                '{"roles": {"founder": {"perms": ["*", 3]}}, "members": {}}',
            ),
        )
        for label in (
            "missing",
            "symlink",
            "oversized",
            "unreadable",
            "wrong type",
            "invalid utf8",
            "invalid json",
        ):
            with self.subTest(label=label):
                root = self.make_roles_repo()
                if label == "missing":
                    (root / "roles.json").unlink()
                    needle = "missing"
                elif label == "symlink":
                    target = self.outside / "roles.json"
                    target.write_text(json.dumps(sample_roles()), encoding="utf-8")
                    path = root / "roles.json"
                    path.unlink()
                    path.symlink_to(target)
                    needle = "symlink"
                elif label == "oversized":
                    oversized(root / "roles.json")
                    needle = "too large"
                elif label == "unreadable":
                    unreadable(root / "roles.json")
                    needle = "permission denied"
                elif label == "wrong type":
                    path = root / "roles.json"
                    path.unlink()
                    path.mkdir()
                    needle = "regular file"
                elif label == "invalid utf8":
                    (root / "roles.json").write_bytes(b"\xff\xfe")
                    needle = "UTF-8"
                else:
                    (root / "roles.json").write_text("{bad", encoding="utf-8")
                    needle = "invalid JSON"
                result = self.run_roles(
                    root, "--actor", "KingVacua", "script/issue-01/script.md"
                )
                self.assert_one_plain_error(result, ("roles.json", needle))
        for label, raw in bad_shapes:
            with self.subTest(label=label):
                root = self.make_roles_repo(raw=raw)
                result = self.run_roles(
                    root, "--actor", "KingVacua", "script/issue-01/script.md"
                )
                self.assert_one_plain_error(result, ("roles.json",))

    def test_files_from_and_root_bad_inputs_fail_plainly(self):
        for label in (
            "symlink",
            "oversized",
            "unreadable",
            "wrong type",
            "invalid utf8",
            "missing",
            "traversal",
        ):
            with self.subTest(label=label):
                root = self.make_roles_repo()
                listing = root / "changed.txt"
                if label == "symlink":
                    target = self.outside / "changed.txt"
                    target.write_text("docs/NOTES.md\n", encoding="utf-8")
                    listing.symlink_to(target)
                    needle = "changed.txt"
                elif label == "oversized":
                    oversized(listing)
                    needle = "changed.txt"
                elif label == "unreadable":
                    listing.write_text("docs/NOTES.md\n", encoding="utf-8")
                    unreadable(listing)
                    needle = "changed.txt"
                elif label == "wrong type":
                    listing.mkdir()
                    needle = "changed.txt"
                elif label == "invalid utf8":
                    listing.write_bytes(b"\xff\xfe")
                    needle = "UTF-8"
                elif label == "missing":
                    needle = "changed.txt"
                else:
                    needle = "invalid path"
                value = "../outside.txt" if label == "traversal" else "changed.txt"
                result = self.run_roles(
                    root,
                    "--actor",
                    "KingVacua",
                    "--files-from",
                    value,
                )
                self.assert_one_plain_error(result, (needle,))
        root = self.make_roles_repo()
        file_root = root / "file-root"
        file_root.write_text("x", encoding="utf-8")
        link_root = root / "link-root"
        link_root.symlink_to(root)
        for value, needle in (
            ("missing-root", "missing-root"),
            ("file-root", "file-root"),
            ("link-root", "symlink"),
            ("../outside", "invalid path"),
        ):
            with self.subTest(root=value):
                result = self.run_roles(
                    root,
                    "--actor",
                    "KingVacua",
                    "--root",
                    value,
                    "script/issue-01/script.md",
                )
                self.assert_one_plain_error(result, (needle,))

    def test_actor_and_git_inputs_fail_plainly(self):
        root = self.make_roles_repo()
        result = self.run_roles(root, "script/issue-01/script.md")
        self.assert_one_plain_error(result, ("actor",))
        result = self.run_roles(
            root, "--actor", "../bad", "script/issue-01/script.md"
        )
        self.assert_one_plain_error(result, ("actor",))
        (root / "script" / "issue-01").mkdir(parents=True)
        (root / "script" / "issue-01" / "script.md").write_text(
            GOOD_SCRIPT, encoding="utf-8"
        )
        result = self.run_roles(root, "--actor", "Alex")
        self.assert_one_plain_error(result, ("git",))

    def test_real_permission_fault_reported_and_valid_change_passes(self):
        root = self.make_roles_repo()
        good = self.run_roles(root, "--actor", "Alex", "script/issue-01/script.md")
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        bad = self.run_roles(root, "--actor", "Dana", "script/issue-01/script.md")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("may not change it", bad.stdout)
        self.assertIn("script/issue-01/script.md", bad.stdout)
        self.assert_no_traceback(bad)

    def test_deterministic_and_read_only(self):
        root = self.make_roles_repo()
        before = self.snapshot(root)
        first = self.run_roles(
            root, "--actor", "Dana", "script/issue-01/script.md", seed=0
        )
        second = self.run_roles(
            root, "--actor", "Dana", "script/issue-01/script.md", seed=12345
        )
        self.assertEqual(first.returncode, 1)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.stderr, second.stderr)
        self.assertEqual(before, self.snapshot(root))
        self.assertFalse(any(root.rglob("__pycache__")))


if __name__ == "__main__":
    unittest.main()
