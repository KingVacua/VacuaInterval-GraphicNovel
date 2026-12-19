"""Adversarial hardening tests for the doc truth and canon source guards.

Each test uses a temp repository, temp archives or a local temp HTTP server.
No real network is used.
"""

import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
CANON_REF = SCRIPTS / "canon_ref_check.py"
CANON_SOURCES = SCRIPTS / "canon_sources_check.py"
DOC_TRUTH = SCRIPTS / "doc_truth_check.py"

ENV_KEYS = (
    "ACTOR",
    "GITHUB_ACTOR",
    "BASE_SHA",
    "CHECK_ALL_ACTOR",
    "DOC_TRUTH_COMMAND_TIMEOUT",
    "CANON_ARCHIVE_URL",
    "VACUAINTERVAL_ARCHIVE_URL",
    "PYTHONHASHSEED",
    "PYTHONDONTWRITEBYTECODE",
)

BOOK_PATHS = (
    "canon/BRAIN.md",
    "canon/BOOK-VACUA-TRUSTED-INJECTIONS.md",
    "projects/BOOK-VACUA/WORKING-BIBLE.md",
    "projects/BOOK-VACUA/LIVING-WORLD-AND-DIVINITY-ADDENDUM.md",
    "projects/BOOK-VACUA/THREE-PRESENCES-ADDENDUM.md",
    "projects/BOOK-VACUA/FITTER-AND-CHARACTER-ECOSYSTEM-ADDENDUM-20261118.md",
    "projects/BOOK-VACUA/BLACK-ARMY-AND-VHAEROK-ADDENDUM-20261121.md",
    "projects/BOOK-VACUA/HELENA-ARC-RECOVERY-20261031.md",
    "projects/BOOK-VACUA/HILT-LORE-RECOVERY.md",
    "projects/BOOK-VACUA/NEPHRA-RECOVERY-20261031.md",
    "projects/BOOK-VACUA/RHORIC-DEVELOPMENT-AND-ESCAPE-20261031.md",
    "projects/BOOK-VACUA/WORLD-INTEGRATION-20261031.md",
    "projects/BOOK-VACUA/WORKING-BIBLE-HILT-CONFLICT.md",
    "contexts/BOOK-VACUA/INDEX.md",
)

CANON_PATHS = (
    "README.md",
    "BOUNDARIES.md",
    "characters/_TEMPLATE.md",
    "factions/README.md",
    "CANON-CHANGELOG.md",
    "roles.json",
)

REF_SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 1
Canon references (character and faction IDs): {refs}
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Page 1
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""


def make_zip(prefix, files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for rel, content in files.items():
            archive.writestr(f"{prefix}/{rel}", content)
    return data.getvalue()


def make_raw_zip(entries):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for entry in entries:
            name, content = entry[0], entry[1]
            if len(entry) == 3:
                info = zipfile.ZipInfo(name)
                info.external_attr = entry[2]
                archive.writestr(info, content)
            else:
                archive.writestr(name, content)
    return data.getvalue()


def symlink_dir_entry(name, target="outside"):
    info_attr = (stat.S_IFLNK | 0o777) << 16
    return (name, target, info_attr)


class FixtureCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b43-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.outside = self.base / "outside"
        self.outside.mkdir()

    def run_script(self, script, cwd, args=(), env_extra=None):
        env = os.environ.copy()
        for key in ENV_KEYS:
            env.pop(key, None)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def assert_plain_error(self, result, needle=None):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(result.stderr.strip(), "", combined)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, combined)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])
        self.assertNotIn("usage:", combined.lower())
        if needle is not None:
            self.assertIn(needle, lines[0])

    def assert_plain_problem(self, result, needle=None):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(result.stderr.strip(), "", combined)
        self.assertNotIn("usage:", combined.lower())
        lines = result.stdout.strip().splitlines()
        self.assertTrue(
            lines
            and (
                lines[0].startswith("Error:")
                or lines[0].startswith("1 problem(s):")
            ),
            combined,
        )
        if needle is not None:
            self.assertIn(needle, result.stdout)

    def write_zip(self, name, content):
        path = self.base / name
        path.write_bytes(content)
        return path


class TestDocTruthHardening(FixtureCase):
    def make_doc_repo(self):
        root = Path(tempfile.mkdtemp(dir=self.base, prefix="docrepo-"))
        (root / "docs").mkdir()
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

    def test_control_and_overlong_arguments_are_refused_plainly(self):
        root = self.make_doc_repo()
        for args in (
            ("--bad\n\x01flag",),
            ("--root", "bad\n\x01root"),
            ("--root", "a" * 5000),
        ):
            with self.subTest(args=args[:1]):
                result = self.run_script(DOC_TRUTH, root, args=args)
                self.assert_plain_error(result)
                self.assertLess(len(result.stdout), 300)
                self.assertNotIn("\x01", result.stdout)

    def test_long_single_component_root_path_fails_without_traceback(self):
        root = self.make_doc_repo()
        bad_root = str(self.base) + "/" + ("a" * 300)
        result = self.run_script(DOC_TRUTH, root, args=("--root", bad_root))
        self.assert_plain_error(result)
        self.assertNotIn(str(self.base), result.stdout)

    def test_unknown_absolute_path_and_duplicate_root_are_refused_plainly(self):
        root = self.make_doc_repo()
        secret = self.base / "secret-local-path"
        result = self.run_script(DOC_TRUTH, root, args=(str(secret),))
        self.assert_plain_error(result)
        self.assertNotIn(str(self.base), result.stdout)
        result = self.run_script(
            DOC_TRUTH, root, args=("--root", str(root), "--root", str(root))
        )
        self.assert_plain_error(result)

    def test_bad_root_errors_do_not_echo_local_paths(self):
        root = self.make_doc_repo()
        missing = self.base / "missing-root-local"
        result = self.run_script(DOC_TRUTH, root, args=("--root", str(missing)))
        self.assert_plain_error(result, "missing-root-local")
        self.assertNotIn(str(self.base), result.stdout)
        link = self.base / "link-parent"
        link.symlink_to(self.base)
        result = self.run_script(
            DOC_TRUTH, root, args=("--root", str(link / "docrepo"))
        )
        self.assert_plain_error(result, "symlink")
        self.assertNotIn(str(self.base), result.stdout)

    def test_unreadable_root_folder_is_refused(self):
        root = self.make_doc_repo()
        root.chmod(0)
        self.addCleanup(lambda: root.chmod(0o755))
        result = self.run_script(
            DOC_TRUTH, self.base, args=("--root", str(root))
        )
        self.assert_plain_error(result, "permission denied")

    def test_missing_cross_check_prints_one_skip_line_and_passes(self):
        root = self.make_doc_repo()
        result = self.run_script(DOC_TRUTH, root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(result.stdout.strip().splitlines()), 1, result.stdout)
        self.assertIn("OK: doc truth passed all checks", result.stdout)
        self.assertIn("docs/CROSS-CHECK.md", result.stdout)
        self.assertIn("skip", result.stdout.lower())

    def test_symlinked_cross_check_is_not_read_from_outside(self):
        root = self.make_doc_repo()
        target = self.outside / "CROSS-CHECK.md"
        target.write_text(
            "| Check | What break it catches |\n| --- | --- |\n",
            encoding="utf-8",
        )
        target.chmod(0)
        self.addCleanup(lambda: target.chmod(0o644))
        (root / "docs" / "CROSS-CHECK.md").symlink_to(target)
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "docs/CROSS-CHECK.md")
        self.assertIn("symlink", result.stdout)

    def test_missing_workflows_prints_one_skip_line_and_passes(self):
        root = self.make_doc_repo()
        shutil.rmtree(root / ".github")
        (root / "README.md").write_text(
            "# Test Repo\n\n"
            "See `docs/GUIDE.md`.\n\n"
            "Run `python scripts/tool.py`.\n\n"
            "This repo has 2 tests and runs 3 checks.\n",
            encoding="utf-8",
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(result.stdout.strip().splitlines()), 1, result.stdout)
        self.assertIn("OK: doc truth passed all checks", result.stdout)
        self.assertIn(".github/workflows", result.stdout)
        self.assertIn("skip", result.stdout.lower())

    def test_missing_or_symlinked_tests_folder_fails_plainly(self):
        root = self.make_doc_repo()
        shutil.rmtree(root / "tests")
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "tests")
        root = self.make_doc_repo()
        shutil.rmtree(root / "tests")
        (root / "tests").symlink_to(self.outside)
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "symlink")
        self.assertIn("tests", result.stdout)
        root = self.make_doc_repo()
        (self.outside / "test_outside.py").write_text(
            "def test_outside():\n    pass\n", encoding="utf-8"
        )
        (root / "tests" / "nested").symlink_to(self.outside)
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "symlink")
        self.assertIn("tests/nested", result.stdout)

    def test_doc_control_characters_and_long_lines_fail_plainly(self):
        root = self.make_doc_repo()
        (root / "README.md").write_text(
            "# Test\n\nSee `docs/GUIDE.md`.\n\x01bad control\n", encoding="utf-8"
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "README.md")
        self.assertNotIn("\x01", result.stdout)
        root = self.make_doc_repo()
        (root / "docs" / "GUIDE.md").write_text(
            "# Guide\n\n" + ("x" * 2001) + "\n", encoding="utf-8"
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "docs/GUIDE.md")

    def test_workflow_control_text_and_broken_github_symlink_fail_plainly(self):
        root = self.make_doc_repo()
        (root / ".github" / "workflows" / "ci.yml").write_text(
            "# comment \x01 bad\nname: ci\n", encoding="utf-8"
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, ".github/workflows/ci.yml")
        self.assertNotIn("\x01", result.stdout)
        root = self.make_doc_repo()
        shutil.rmtree(root / ".github")
        (root / ".github").symlink_to(self.base / "missing-github")
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "symlink")

    def test_workflow_directory_where_file_expected_fails_plainly(self):
        root = self.make_doc_repo()
        (root / ".github" / "workflows" / "ci.yml").unlink()
        (root / ".github" / "workflows" / "ci.yml").mkdir()
        (root / "README.md").write_text(
            "# Test\n\nSee `docs/GUIDE.md`.\n\n"
            "Run `python scripts/tool.py`.\n\n"
            "This repo has 2 tests and runs 3 checks.\n",
            encoding="utf-8",
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, ".github/workflows/ci.yml")

    def test_missing_or_invalid_check_all_fails_plainly(self):
        for label, change in (
            ("missing", lambda p: p.unlink()),
            ("no build_checks", lambda p: p.write_text(
                "VALUE = 1\n", encoding="utf-8")),
            ("empty checks", lambda p: p.write_text(
                "def build_checks():\n    return []\n", encoding="utf-8")),
        ):
            with self.subTest(label=label):
                root = self.make_doc_repo()
                change(root / "scripts" / "check_all.py")
                (root / "README.md").write_text(
                    "# Test\n\nSee `docs/GUIDE.md`.\n", encoding="utf-8"
                )
                result = self.run_script(DOC_TRUTH, root)
                self.assert_plain_problem(result, "scripts/check_all.py")

    def test_missing_check_all_does_not_read_symlinked_ci_file(self):
        root = self.make_doc_repo()
        (root / "scripts" / "check_all.py").unlink()
        (root / "README.md").write_text(
            "# Test\n\nSee `docs/GUIDE.md`.\n", encoding="utf-8"
        )
        target = self.outside / "ci-outside.yml"
        target.write_text("name: outside\n", encoding="utf-8")
        target.chmod(0)
        self.addCleanup(lambda: target.chmod(0o644))
        (root / ".github" / "workflows" / "ci.yml").unlink()
        (root / ".github" / "workflows" / "ci.yml").symlink_to(target)
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, ".github/workflows/ci.yml")
        self.assertIn("symlink", result.stdout)

    def test_unreadable_docs_subfolder_fails_plainly(self):
        root = self.make_doc_repo()
        secret = root / "docs" / "private"
        secret.mkdir()
        secret.chmod(0)
        self.addCleanup(lambda: secret.chmod(0o755))
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_error(result, "permission denied")
        self.assertIn("docs/private", result.stdout)

    def test_path_traversal_and_symlink_file_claims_fail_plainly(self):
        root = self.make_doc_repo()
        (self.base / "outside.md").write_text("# Outside\n", encoding="utf-8")
        (root / "README.md").write_text(
            "# Test\n\nSee `../outside.md`.\n", encoding="utf-8"
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_problem(result, "../outside.md")

        root = self.make_doc_repo()
        (self.outside / "roles.json").write_text("{}\n", encoding="utf-8")
        (root / "roles.json").symlink_to(self.outside / "roles.json")
        (root / "README.md").write_text(
            "# Test\n\nSee `roles.json`.\n", encoding="utf-8"
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_problem(result, "roles.json")
        self.assertIn("symlink", result.stdout)

        root = self.make_doc_repo()
        (self.outside / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
        (root / "scripts" / "helper.py").symlink_to(
            self.outside / "helper.py"
        )
        (root / "README.md").write_text(
            "# Test\n\nSee `helper.py`.\n", encoding="utf-8"
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_problem(result, "helper.py")
        self.assertIn("symlink", result.stdout)

    def test_bare_script_name_matching_a_directory_is_refused(self):
        root = self.make_doc_repo()
        (root / "scripts" / "helper.py").mkdir()
        (root / "README.md").write_text(
            "# Test\n\nSee `helper.py`.\n", encoding="utf-8"
        )
        result = self.run_script(DOC_TRUTH, root)
        self.assert_plain_problem(result, "helper.py")
        self.assertIn("not a regular file", result.stdout)

    def test_bad_check_all_checks_list_fails_plainly(self):
        for label, source, statement in (
            (
                "duplicate name",
                "def build_checks():\n"
                "    return [('one', []), ('one', [])]\n",
                "2 checks",
            ),
            (
                "wrong type",
                "def build_checks():\n    return [(1, []), ('two', [])]\n",
                "2 checks",
            ),
        ):
            with self.subTest(label=label):
                root = self.make_doc_repo()
                (root / "scripts" / "check_all.py").write_text(
                    source, encoding="utf-8"
                )
                (root / "README.md").write_text(
                    f"# Test\n\nSee `docs/GUIDE.md`.\n\n"
                    f"This repo has 2 tests and runs {statement}.\n",
                    encoding="utf-8",
                )
                result = self.run_script(DOC_TRUTH, root)
                self.assert_plain_problem(result, "scripts/check_all.py")


class TestCanonRefHardening(FixtureCase):
    def make_ref_repo(self):
        root = self.base / "refrepo"
        issue = root / "script" / "issue-01"
        issue.mkdir(parents=True)
        (issue / "script.md").write_text(
            REF_SCRIPT.format(refs="CHR-001"), encoding="utf-8"
        )
        return root

    def make_ref_archive(self, entries=None):
        if entries is None:
            entries = [
                (
                    "VacuaInterval-Canon-main/characters/a.md",
                    "Canon ID: CHR-001\n",
                )
            ]
        path = self.write_zip("ref-canon.zip", make_raw_zip(entries))
        return path

    def run_ref(self, root, archive, args=(), url=None):
        env = {"CANON_ARCHIVE_URL": url or archive.as_uri()}
        return self.run_script(CANON_REF, root, args=args, env_extra=env)

    def test_bad_arguments_are_plain_bounded_and_hide_local_paths(self):
        root = self.make_ref_repo()
        archive = self.make_ref_archive()
        for args in (("--bad\n\x01flag",), ("a" * 5000,)):
            with self.subTest(args=args[0][:10]):
                result = self.run_ref(root, archive, args=args)
                self.assert_plain_error(result)
                self.assertLess(len(result.stdout), 300)
                self.assertNotIn("\x01", result.stdout)
        secret = self.base / "secret-local-path"
        result = self.run_ref(root, archive, args=(str(secret),))
        self.assert_plain_error(result)
        self.assertNotIn(str(self.base), result.stdout)

    def test_bad_and_truncated_urls_fail_plainly(self):
        root = self.make_ref_repo()
        archive = self.make_ref_archive()
        for bad_url in ("http://127.0.0.1:1/a\x01b", "http://[bad"):
            with self.subTest(url=bad_url):
                result = self.run_ref(root, archive, url=bad_url)
                self.assert_plain_error(result)
                self.assertNotIn("\x01", result.stdout)
        truncated = self.start_truncated_server()
        try:
            url = f"http://127.0.0.1:{truncated.server_address[1]}/canon.zip"
            result = self.run_ref(root, archive, url=url)
            self.assert_plain_error(result)
        finally:
            truncated.shutdown()
            truncated.server_close()

    @staticmethod
    def start_truncated_server():
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", "100000")
                self.end_headers()
                self.wfile.write(b"PK\x03\x04truncated")
                self.wfile.flush()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server

    def test_archive_rejects_symlink_and_traversal_directories(self):
        root = self.make_ref_repo()
        valid = (
            "VacuaInterval-Canon-main/characters/a.md",
            "Canon ID: CHR-001\n",
        )
        cases = (
            (
                "symlink directory",
                [
                    valid,
                    symlink_dir_entry(
                        "VacuaInterval-Canon-main/evil/"
                    ),
                ],
                "symlink",
            ),
            (
                "traversal directory",
                [valid, ("VacuaInterval-Canon-main/../evil/", b"")],
                "unsafe",
            ),
            (
                "unsafe top level entry",
                [valid, ("../outside.md", "x")],
                "unsafe",
            ),
        )
        for label, entries, needle in cases:
            with self.subTest(label=label):
                archive = self.write_zip(
                    f"{label.replace(' ', '-')}.zip",
                    make_raw_zip(entries),
                )
                result = self.run_ref(root, archive)
                self.assert_plain_error(result, needle)

    def test_duplicate_canon_ids_across_files_fail_plainly(self):
        root = self.make_ref_repo()
        archive = self.make_ref_archive(
            [
                (
                    "VacuaInterval-Canon-main/characters/a.md",
                    "Canon ID: CHR-001\n",
                ),
                (
                    "VacuaInterval-Canon-main/characters/b.md",
                    "Canon ID: CHR-001\n",
                ),
            ]
        )
        result = self.run_ref(root, archive)
        self.assert_plain_error(result, "duplicated")
        self.assertIn("CHR-001", result.stdout)

    def test_oversized_entry_outside_target_folders_fails_plainly(self):
        root = self.make_ref_repo()
        archive = self.make_ref_archive(
            [
                (
                    "VacuaInterval-Canon-main/characters/a.md",
                    "Canon ID: CHR-001\n",
                ),
                (
                    "VacuaInterval-Canon-main/docs/extra/huge.md",
                    b"x" * (8 * 1024 * 1024 + 1),
                ),
            ]
        )
        result = self.run_ref(root, archive)
        self.assert_plain_error(result, "too large")

    def test_control_character_issue_folder_name_fails_plainly(self):
        root = self.base / "controlref"
        issue = root / "script" / "issue-\x0101"
        issue.mkdir(parents=True)
        (issue / "script.md").write_text(
            REF_SCRIPT.format(refs="CHR-001"), encoding="utf-8"
        )
        archive = self.make_ref_archive()
        result = self.run_ref(root, archive)
        self.assert_plain_error(result, "control")
        self.assertNotIn("\x01", result.stdout)


class TestCanonSourcesHardening(FixtureCase):
    def make_sources_archives(self, book_files=None, canon_files=None):
        if book_files is None:
            book_files = {path: "placeholder\n" for path in BOOK_PATHS}
        if canon_files is None:
            canon_files = {path: "placeholder\n" for path in CANON_PATHS}
        book = self.write_zip(
            "book.zip", make_zip("VacuaInterval-main", book_files)
        )
        canon = self.write_zip(
            "canon.zip",
            make_zip("VacuaInterval-Canon-main", canon_files),
        )
        return book, canon

    def run_sources(self, book, canon, args=(), book_url=None, canon_url=None):
        env = {
            "VACUAINTERVAL_ARCHIVE_URL": book_url or book.as_uri(),
            "CANON_ARCHIVE_URL": canon_url or canon.as_uri(),
        }
        return self.run_script(
            CANON_SOURCES, self.base, args=args, env_extra=env
        )

    def test_bad_arguments_are_plain_bounded_and_hide_local_paths(self):
        book, canon = self.make_sources_archives()
        for args in (("--bad\n\x01flag",), ("a" * 5000,)):
            with self.subTest(args=args[0][:10]):
                result = self.run_sources(book, canon, args=args)
                self.assert_plain_error(result)
                self.assertLess(len(result.stdout), 300)
                self.assertNotIn("\x01", result.stdout)
        secret = self.base / "secret-local-path"
        result = self.run_sources(book, canon, args=(str(secret),))
        self.assert_plain_error(result)
        self.assertNotIn(str(self.base), result.stdout)

    def test_bad_and_truncated_urls_fail_plainly(self):
        book, canon = self.make_sources_archives()
        for bad_url in ("http://127.0.0.1:1/a\x01b", "http://[bad"):
            with self.subTest(url=bad_url):
                result = self.run_sources(
                    book, canon, book_url=bad_url
                )
                self.assert_plain_error(result)
                self.assertNotIn("\x01", result.stdout)
        truncated = TestCanonRefHardening.start_truncated_server()
        try:
            url = f"http://127.0.0.1:{truncated.server_address[1]}/book.zip"
            result = self.run_sources(book, canon, book_url=url)
            self.assert_plain_error(result)
        finally:
            truncated.shutdown()
            truncated.server_close()

    def test_archive_rejects_symlink_directories_and_top_level_traversal(self):
        book_files = {path: "placeholder\n" for path in BOOK_PATHS}
        canon_files = {path: "placeholder\n" for path in CANON_PATHS}
        book = self.write_zip(
            "book-zip.zip", make_zip("VacuaInterval-main", book_files)
        )
        # Symlink directory entry with a trailing slash used to be skipped.
        canonical = make_raw_zip(
            [
                (f"VacuaInterval-Canon-main/{path}", "placeholder\n")
                for path in CANON_PATHS
            ]
            + [
                symlink_dir_entry(
                    "VacuaInterval-Canon-main/evil/"
                )
            ]
        )
        canon = self.write_zip("canon-symdir.zip", canonical)
        result = self.run_sources(book, canon)
        self.assert_plain_error(result, "symlink")
        # A top level traversal entry may not satisfy a required path.
        for label, malicious in (
            ("parent", "../README.md"),
            ("dot", "./README.md"),
        ):
            with self.subTest(label=label):
                entries = []
                for path in CANON_PATHS:
                    if path == "README.md":
                        entries.append(
                            (f"VacuaInterval-Canon-main/{malicious}", "placeholder\n")
                        )
                    else:
                        entries.append(
                            (f"VacuaInterval-Canon-main/{path}", "placeholder\n")
                        )
                canon = self.write_zip(
                    f"canon-{label}.zip", make_raw_zip(entries)
                )
                result = self.run_sources(book, canon)
                self.assert_plain_error(result, "unsafe")


if __name__ == "__main__":
    unittest.main()
