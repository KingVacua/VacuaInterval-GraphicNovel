"""Tests for scripts/book_rehearsal.py, the end-to-end book rehearsal."""

import concurrent.futures
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REHEARSAL = REPO / "scripts" / "book_rehearsal.py"
REHEARSAL_NAME = "book_rehearsal_under_test"

STEPS = (
    "continuity check",
    "page plan",
    "script check",
    "panel spec",
    "dialogue budget",
    "lfs check",
    "print check",
    "lettering check",
    "spec drift",
    "canon reference check",
    "issue ready",
    "epub access",
    "pdf",
    "handoff",
)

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


def load_rehearsal_module():
    spec = importlib.util.spec_from_file_location(REHEARSAL_NAME, REHEARSAL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestBookRehearsal(unittest.TestCase):
    rehearsal_cache = {}

    def setUp(self):
        if (
            os.environ.get("CHECK_AUDIT_CHILD") == "1"
            or os.environ.get("FIRST_ISSUE_E2E_CHILD") == "1"
        ):
            self.skipTest("nested end-to-end run")
        temp = tempfile.TemporaryDirectory(prefix="b56-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        shutil.copytree(
            REPO / "scripts",
            self.repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", self.repo / "spec")
        shutil.copy2(REPO / "roles.json", self.repo / "roles.json")
        shutil.copy2(REPO / "README.md", self.repo / "README.md")
        shutil.copy2(
            REPO / ".gitattributes", self.repo / ".gitattributes"
        )
        (self.repo / "docs").mkdir()
        shutil.copy2(
            REPO / "docs" / "CANON-BASELINE.json",
            self.repo / "docs" / "CANON-BASELINE.json",
        )
        (self.repo / "script").mkdir()
        shutil.copy2(
            REPO / "script" / "_ISSUE_TEMPLATE.md",
            self.repo / "script" / "_ISSUE_TEMPLATE.md",
        )
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()
        self.module = load_rehearsal_module()
        self.last_tmp_removed = False

    def env(self):
        env = os.environ.copy()
        env["TMPDIR"] = str(self.tmpdir)
        env["TEMP"] = str(self.tmpdir)
        env["TMP"] = str(self.tmpdir)
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        # Any real canon fetch would go to a bogus address, and sockets are
        # blocked by the guard. The rehearsal must use its local fixture.
        env["CANON_ARCHIVE_URL"] = "https://example.invalid/canon.zip"
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            env[key] = "http://127.0.0.1:9"
        env.pop("NO_PROXY", None)
        env.pop("no_proxy", None)
        return env

    def run_rehearsal_raw(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(self.repo / "scripts" / "book_rehearsal.py"), *args],
            cwd=self.repo,
            env=env or self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def run_rehearsal(self, *args, env=None, cache=True):
        key = tuple(args)
        if cache and env is None and key in self.rehearsal_cache:
            code, stdout, stderr, tmp_removed = self.rehearsal_cache[key]
            self.last_tmp_removed = tmp_removed
            return subprocess.CompletedProcess(
                [str(self.repo / "scripts" / "book_rehearsal.py"), *args],
                code,
                stdout,
                stderr,
            )
        result = self.run_rehearsal_raw(*args, env=env)
        self.last_tmp_removed = not list(self.tmpdir.iterdir())
        if cache and env is None:
            self.rehearsal_cache[key] = (
                result.returncode,
                result.stdout,
                result.stderr,
                self.last_tmp_removed,
            )
        return result

    def assert_tmp_removed(self):
        self.assertEqual(list(self.tmpdir.iterdir()), [])
        self.assertTrue(self.last_tmp_removed)

    def test_clean_issue_passes_every_step_and_removes_temp_folder(self):
        result = self.run_rehearsal()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        expected = []
        for step in STEPS:
            expected.append(f"PASS {step}")
            if step == "epub access":
                expected.append("ok (5 images, 6 chapters checked)")
            elif step == "pdf":
                expected.append(
                    "ok (4 pages, 4 matched pages, 0 problems)"
                )
            elif step == "handoff":
                expected.append(
                    "ok (3 files, 11 note lines, 0 problems)"
                )
        self.assertEqual(lines[:-1], expected, result.stdout)
        self.assertRegex(
            lines[-1],
            r"^OK: book rehearsal passed all 14 steps in [0-9]+\.[0-9] seconds$",
        )
        self.assertNotIn("FAIL", result.stdout)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assertNotIn("example.invalid", result.stdout)
        self.assert_tmp_removed()

    def test_each_break_is_caught_by_its_own_step(self):
        self.assertTrue(self.module.BREAKS)
        self.assertIn("empty-repo", self.module.BREAKS)
        names = [
            name for name in self.module.BREAKS if name != "empty-repo"
        ]

        def run_one(name):
            return name, self.run_rehearsal_raw("--break", name)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(names)) as pool:
            results = dict(pool.map(run_one, names))
        self.last_tmp_removed = not list(self.tmpdir.iterdir())
        for name, result in results.items():
            self.rehearsal_cache[("--break", name)] = (
                result.returncode,
                result.stdout,
                result.stderr,
                self.last_tmp_removed,
            )
        for name, info in self.module.BREAKS.items():
            if name == "empty-repo":
                continue
            with self.subTest(case=name):
                result = results[name]
                text = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, text)
                self.assertEqual(result.stderr, "", text)
                self.assertIn(f"FAIL {info['step']}", result.stdout)
                self.assertIn(
                    f"CAUGHT: break '{name}' refused by {info['step']}",
                    result.stdout,
                )
                self.assertIn(info["needle"], result.stdout)
                self.assertNotIn("Traceback", text)
                self.assertNotIn("network use is blocked", text)
                self.assert_tmp_removed()

    def test_continuity_break_names_duplicate_and_role_gap(self):
        info = self.module.BREAKS["continuity"]
        self.assertEqual(info["step"], "continuity check")
        self.assertEqual(
            info["needle"],
            "Error: TestAlpha also appears as Test-Alpha in "
            "script/issue-02/script.md:9. Pick one spelling.",
        )
        result = self.run_rehearsal("--break", "continuity")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL continuity check", result.stdout)
        self.assertIn(
            "CAUGHT: break 'continuity' refused by continuity check",
            result.stdout,
        )
        self.assertIn(info["needle"], result.stdout)
        self.assertIn(
            "Warning: TestPilot has no role in script/issue-02/script.md. "
            "Other issues give it pilot.",
            result.stdout,
        )
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_page_proof_break_names_page_and_panel(self):
        info = self.module.BREAKS["page-proof"]
        self.assertEqual(info["step"], "page proof")
        self.assertEqual(
            info["needle"],
            "Error: script/issue-01/script.md: Page 1 Panel 2 has no "
            "size: shape 'no size' is not in spec/panel_rules.json.",
        )
        result = self.run_rehearsal("--break", "page-proof")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL page proof", result.stdout)
        self.assertIn(
            "CAUGHT: break 'page-proof' refused by page proof",
            result.stdout,
        )
        self.assertIn(info["needle"], result.stdout)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assert_tmp_removed()

    def test_spec_drift_break_is_caught_by_spec_drift_step(self):
        spec_drift = self.module.BREAKS["spec-drift"]
        self.assertEqual(spec_drift["step"], "spec drift")
        self.assertIn(
            "spec/panel_rules.json version 2 does not match "
            "spec/print_rules.json version 1",
            spec_drift["needle"],
        )
        result = self.run_rehearsal("--break", "spec-drift")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL spec drift", result.stdout)
        self.assertIn(
            "CAUGHT: break 'spec-drift' refused by spec drift",
            result.stdout,
        )
        self.assertIn(spec_drift["needle"], result.stdout)
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_new_breaks_cover_pages_and_baseline_names(self):
        missing_page = self.module.BREAKS["missing-page"]
        self.assertEqual(missing_page["step"], "issue ready")
        self.assertIn(
            "pages: not ready: 3/4 page images: page count differs",
            missing_page["needle"],
        )
        unknown_canon = self.module.BREAKS["unknown-canon-name"]
        self.assertEqual(unknown_canon["step"], "issue ready")
        self.assertIn(
            "canon: not ready: canon name 'fixture' is missing from "
            "docs/CANON-BASELINE.json",
            unknown_canon["needle"],
        )

    def test_page_plan_break_names_the_repeated_page(self):
        info = self.module.BREAKS["page-plan"]
        self.assertEqual(info["step"], "page plan")
        self.assertEqual(info["needle"], "page 1 is repeated.")
        result = self.run_rehearsal("--break", "page-plan")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL page plan", result.stdout)
        self.assertIn(
            "CAUGHT: break 'page-plan' refused by page plan",
            result.stdout,
        )
        self.assertIn("page 1 is repeated.", result.stdout)
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_epub_access_break_names_the_image_without_alt(self):
        info = self.module.BREAKS["epub-access"]
        self.assertEqual(info["step"], "epub access")
        self.assertEqual(
            info["needle"], "OEBPS/images/panel-001.png has no alt text."
        )
        result = self.run_rehearsal("--break", "epub-access")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL epub access", result.stdout)
        self.assertIn(
            "CAUGHT: break 'epub-access' refused by epub access",
            result.stdout,
        )
        self.assertIn(info["needle"], result.stdout)
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_page_art_break_names_the_page_without_art(self):
        info = self.module.BREAKS["page-art"]
        self.assertEqual(info["step"], "epub access")
        self.assertEqual(info["needle"], "page 1 has no art in the EPUB.")
        result = self.run_rehearsal("--break", "page-art")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL epub access", result.stdout)
        self.assertIn(
            "CAUGHT: break 'page-art' refused by epub access",
            result.stdout,
        )
        self.assertIn(info["needle"], result.stdout)
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_break_not_caught_exits_nonzero(self):
        (self.repo / "scripts" / "lettering_check.py").write_text(
            "print('OK: lettering passed all checks')\nraise SystemExit(0)\n",
            encoding="utf-8",
        )
        result = self.run_rehearsal("--break", "lettering", cache=False)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("CAUGHT:", result.stdout)
        self.assertIn(
            "Error: break 'lettering' was not caught by lettering check",
            result.stdout,
        )
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_clean_run_fails_nonzero_when_a_step_fails(self):
        (self.repo / "spec" / "panel_rules.json").unlink()
        result = self.run_rehearsal(cache=False)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL panel spec", result.stdout)
        self.assertIn(
            "FAILED: first failure caught by panel spec", result.stdout
        )
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_empty_repo_break_reports_plain_state_in_digest_and_page_plan(self):
        info = self.module.BREAKS["empty-repo"]
        self.assertEqual(info["step"], "empty state")
        self.assertIn("No pages yet.", info["needle"])
        result = self.run_rehearsal("--break", "empty-repo")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("PASS empty state page plan", result.stdout)
        self.assertIn("PAGE_PLAN pages=0 panels=0", result.stdout)
        self.assertIn("PASS empty state digest", result.stdout)
        self.assertIn("No pages yet.", result.stdout)
        self.assertIn("No script yet.", result.stdout)
        self.assertIn("Pages with art: 0", result.stdout)
        self.assertIn("Pages without art: 0", result.stdout)
        self.assertIn("Panels without a script id: 0", result.stdout)
        self.assertNotIn("Error:", result.stdout)
        self.assertIn(
            "OK: break 'empty-repo' reported the empty state in digest "
            "and page plan",
            result.stdout,
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assert_tmp_removed()

    def test_empty_repo_accepts_changed_planner_wording_with_same_counts(
        self,
    ):
        planner = self.repo / "scripts" / "page_plan_check.py"
        source = planner.read_text(encoding="utf-8")
        old = 'print(f"ok ({total_pages} pages, {total_panels} panels checked)")'
        new = 'print(f"OK: {total_pages} pages and {total_panels} panels")'
        self.assertIn(old, source)
        planner.write_text(source.replace(old, new), encoding="utf-8")
        result = self.run_rehearsal("--break", "empty-repo", cache=False)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("PASS empty state page plan", result.stdout)
        self.assertIn("PAGE_PLAN pages=0 panels=0", result.stdout)
        self.assertNotIn("ok (0 pages, 0 panels checked)", result.stdout)
        self.assertIn(
            "OK: break 'empty-repo' reported the empty state in digest "
            "and page plan",
            result.stdout,
        )
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_empty_repo_rejects_wrong_page_plan_counts(self):
        planner = self.repo / "scripts" / "page_plan_check.py"
        source = planner.read_text(encoding="utf-8")
        old = (
            'print(f"{PLAN_MARKER_TAG} pages={total_pages} '
            'panels={total_panels}")'
        )
        new = 'print("PAGE_PLAN pages=0 panels=1")'
        self.assertIn(old, source)
        planner.write_text(source.replace(old, new), encoding="utf-8")
        result = self.run_rehearsal("--break", "empty-repo", cache=False)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL empty state page plan", result.stdout)
        self.assertIn("PAGE_PLAN pages=0 panels=1", result.stdout)
        self.assertNotIn("PASS empty state page plan", result.stdout)
        self.assertNotIn("OK: break 'empty-repo'", result.stdout)
        self.assertIn("Error: break 'empty-repo' did not report", result.stdout)
        self.assertNotIn("Traceback", text)
        self.assert_tmp_removed()

    def test_handoff_break_removes_checklist_and_names_it(self):
        info = self.module.BREAKS["handoff"]
        self.assertEqual(info["step"], "handoff")
        self.assertEqual(
            info["needle"],
            "Error: build/handoff/issue-01: note names missing file: "
            "checklist.txt",
        )
        result = self.run_rehearsal("--break", "handoff")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL handoff", result.stdout)
        self.assertIn(
            "CAUGHT: break 'handoff' refused by handoff", result.stdout
        )
        self.assertIn(info["needle"], result.stdout)
        errors = [
            line.strip()
            for line in result.stdout.splitlines()
            if line.strip().startswith("Error:")
        ]
        self.assertEqual(errors, [info["needle"]], result.stdout)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assert_tmp_removed()

    def test_publish_break_shows_issue_ready_catches_missing_bleed(self):
        info = self.module.BREAKS["publish"]
        self.assertEqual(info["step"], "publish check")
        result = self.run_rehearsal("--break", "publish")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn("FAIL publish check", result.stdout)
        self.assertIn("issue ready: FAIL:", result.stdout)
        self.assertIn("no bleed area", result.stdout)
        self.assertIn(info["needle"], result.stdout)
        self.assertIn(
            "CAUGHT: break 'publish' refused by publish check at step "
            "issue ready",
            result.stdout,
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assert_tmp_removed()

    def test_break_alias_matches_step_name(self):
        self.assertEqual(self.module.canonical_break("lettering check"), "lettering")
        self.assertEqual(self.module.canonical_break("panel spec"), "panel-spec")
        self.assertEqual(self.module.canonical_break("handoff" ), "handoff")
        self.assertEqual(self.module.canonical_break("print-handoff"), "handoff")
        self.assertIsNone(self.module.canonical_break("not-a-step"))

    def test_help_and_bad_arguments_are_plain(self):
        help_result = self.run_rehearsal("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertEqual(help_result.stderr, "")
        self.assertIn("Usage: python scripts/book_rehearsal.py", help_result.stdout)
        for name in self.module.BREAKS:
            self.assertIn(name, help_result.stdout)
        bad_cases = (
            ("--bogus",),
            ("--break",),
            ("--break", ""),
            ("--break", "not-a-step"),
            ("extra",),
            ("--break", "lettering", "--break", "canon"),
        )
        for args in bad_cases:
            with self.subTest(args=args):
                result = self.run_rehearsal(*args)
                text = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, text)
                self.assertEqual(result.stderr, "", text)
                lines = [line for line in result.stdout.splitlines() if line.strip()]
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertTrue(lines[0].startswith("Error: "), result.stdout)
                self.assertNotIn("Traceback", text)
                self.assertNotIn("PASS ", result.stdout)
                self.assertNotIn("FAIL ", result.stdout)

    def test_network_guard_blocks_a_real_socket_attempt(self):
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
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertIn("network use is blocked", result.stdout)


if __name__ == "__main__":
    unittest.main()
