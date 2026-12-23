"""Tests for scripts/ship_status.py and scripts/art_sizes.py.

Every test runs the tools in a throwaway repository under a socket guard.
No network is allowed.
"""

import contextlib
import errno
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]


def load_helper_module():
    helper_path = REPO / "tests" / "test_publish_check.py"
    spec = importlib.util.spec_from_file_location(
        "b79_publish_test_helpers", helper_path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HELPERS = load_helper_module()
GUARD_SOURCE = HELPERS.GUARD_SOURCE


class ShipStatusCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b79-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.make_repo(self.repo, with_issue=True)
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()
        self.canon_archive = self.base / "fixture-canon.zip"
        with zipfile.ZipFile(self.canon_archive, "w") as archive:
            archive.writestr(
                "VacuaInterval-Canon-main/README.md", "# Fixture canon\n"
            )
            archive.writestr(
                "VacuaInterval-Canon-main/characters/fixture.md",
                "# Fixture\n\nCanon ID: CHR-901\n",
            )

    def make_repo(self, repo, with_issue=True):
        repo.mkdir(parents=True)
        shutil.copytree(
            REPO / "scripts",
            repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", repo / "spec")
        shutil.copy2(REPO / "roles.json", repo / "roles.json")
        shutil.copy2(REPO / "README.md", repo / "README.md")
        shutil.copy2(REPO / ".gitattributes", repo / ".gitattributes")
        (repo / "docs").mkdir()
        shutil.copy2(
            REPO / "docs" / "CANON-BASELINE.json",
            repo / "docs" / "CANON-BASELINE.json",
        )
        (repo / "script").mkdir()
        shutil.copy2(
            REPO / "script" / "_ISSUE_TEMPLATE.md",
            repo / "script" / "_ISSUE_TEMPLATE.md",
        )
        if not with_issue:
            return
        issue_dir = repo / "script" / "issue-01"
        issue_dir.mkdir(parents=True)
        (issue_dir / "script.md").write_text(
            HELPERS.FAKE_SCRIPT, encoding="utf-8"
        )
        (repo / "lettering").mkdir()
        (repo / "lettering" / "issue-01.md").write_text(
            HELPERS.FAKE_LETTERING, encoding="utf-8"
        )
        pages = repo / "pages" / "issue-01"
        pages.mkdir(parents=True)
        data = HELPERS.page_png()
        for index in range(1, 5):
            (pages / f"page-{index:02d}.png").write_bytes(data)
        panels = repo / "panels" / "issue-01"
        panels.mkdir(parents=True)
        panel_data = HELPERS.panel_png()
        for index in range(1, 6):
            (panels / f"issue-01_p{index:02d}_inks.png").write_bytes(
                panel_data
            )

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
        env["CANON_ARCHIVE_URL"] = self.canon_archive.as_uri()
        for key in (
            "http_proxy",
            "https_proxy",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
        ):
            env[key] = "http://127.0.0.1:9"
        env.pop("NO_PROXY", None)
        env.pop("no_proxy", None)
        return env

    def run_tool(self, script, *args, repo=None, timeout=180):
        target_repo = repo or self.repo
        return subprocess.run(
            [sys.executable, str(target_repo / "scripts" / script), *args],
            cwd=target_repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )

    def assert_one_error_line(self, result, expected):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(lines, [expected], text)
        self.assertNotIn("Traceback", text)

    def break_page_and_lettering(self, repo=None):
        repo = repo or self.repo
        page = repo / "pages" / "issue-01" / "page-01.png"
        page.write_bytes(HELPERS.trim_page_png())
        lettering = repo / "lettering" / "issue-01.md"
        text = lettering.read_text(encoding="utf-8")
        lettering.write_text(
            text.replace(
                "TEST FIXTURE ONLY fake line two.",
                " ".join(["aaaaaaaaaa"] * 17),
                1,
            ),
            encoding="utf-8",
        )

    def load_rule_modules(self):
        scripts = str(REPO / "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        spec = importlib.util.spec_from_file_location(
            "b79_print_check", REPO / "scripts" / "print_check.py"
        )
        print_check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(print_check)
        spec = importlib.util.spec_from_file_location(
            "b79_page_proof", REPO / "scripts" / "page_proof.py"
        )
        page_proof = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(page_proof)
        return print_check, page_proof

    def test_ready_issue_reports_ready_and_writes_art_sizes(self):
        before = sorted(
            path.relative_to(self.repo).as_posix()
            for path in self.repo.rglob("*")
            if path.is_file()
        )
        result = self.run_tool("ship_status.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        report = (self.repo / "build" / "ship-status.md").read_text(
            encoding="utf-8"
        )
        self.assertEqual(report, "SHIP: issue-01 ready\n")
        self.assertTrue(
            (self.repo / "build" / "publish" / "issue-01" / "ship-note.txt").is_file()
        )
        self.assertNotIn("network use is blocked", result.stdout)
        result = self.run_tool("art_sizes.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        art = (self.repo / "build" / "art-sizes" / "issue-01.md").read_text(
            encoding="utf-8"
        )
        for needle in (
            "Page 1: with bleed 2063 x 3132 pixels; without bleed "
            "1988 x 3057 pixels; safe-margin box 1916 x 2985 pixels.",
            "Panel 1 (p01): panel image 1632 x 1224 pixels;",
            "Panel 2 (p02): panel image 1632 x 1224 pixels;",
            "Panel 1 (p03): panel image 3384 x 2538 pixels;",
        ):
            self.assertIn(needle, art)
        after = sorted(
            path.relative_to(self.repo).as_posix()
            for path in self.repo.rglob("*")
            if path.is_file() and not path.relative_to(self.repo).parts[0] == "build"
        )
        self.assertEqual(before, after)
        leftovers = [
            path.name
            for path in (self.repo / "build").iterdir()
            if path.name.endswith(".tmp")
        ]
        self.assertEqual(leftovers, [])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_not_ready_lists_every_blocker_with_file_and_number(self):
        self.break_page_and_lettering()
        result = self.run_tool("ship_status.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        text = (self.repo / "build" / "ship-status.md").read_text(
            encoding="utf-8"
        )
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertEqual(lines[0], "SHIP: issue-01 not ready")
        self.assertIn(
            "issue-01: page-01.png is 1988 x 3057 pixels; needs at least "
            "2063 x 3132 pixels for 0.125 in bleed at 300 ppi",
            lines,
        )
        self.assertIn(
            "issue-01: lettering/issue-01.md: issue-01 page 1 panel 2: "
            "Balloons text needs 9 lines; the box holds 8 lines at 22 "
            "characters per line",
            lines,
        )
        blockers = lines[1:]
        self.assertGreaterEqual(len(blockers), 2)
        for line in blockers:
            self.assertTrue(line.startswith("issue-01: "), line)
            self.assertRegex(line, r"[0-9]")
            self.assertNotIn("Traceback", line)
        self.assertNotIn("network use is blocked", text)

    def test_empty_state_is_one_line(self):
        empty_repo = self.base / "empty-repo"
        self.make_repo(empty_repo, with_issue=False)
        result = self.run_tool("ship_status.py", repo=empty_repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        report = (empty_repo / "build" / "ship-status.md").read_text(
            encoding="utf-8"
        )
        self.assertEqual(report, "SHIP: no issues\n")
        result = self.run_tool("art_sizes.py", repo=empty_repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "OK: no issues to size")
        self.assertFalse((empty_repo / "build" / "art-sizes").exists())

    def test_pages_without_script_are_reported(self):
        shutil.rmtree(self.repo / "script" / "issue-01")
        page = self.repo / "pages" / "issue-01" / "page-01.png"
        page.write_bytes(HELPERS.trim_page_png())
        notes = self.repo / "script" / "issue-02"
        notes.mkdir()
        (notes / "notes.txt").write_text("draft\n", encoding="utf-8")
        result = self.run_tool("ship_status.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        text = (self.repo / "build" / "ship-status.md").read_text(
            encoding="utf-8"
        )
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertEqual(lines[0], "SHIP: issue-01 not ready")
        self.assertIn("issue-01: script/issue-01/script.md is not found", lines)
        self.assertIn(
            "issue-01: page-01.png is 1988 x 3057 pixels; needs at least "
            "2063 x 3132 pixels for 0.125 in bleed at 300 ppi",
            lines,
        )
        self.assertIn("SHIP: issue-02 not ready", lines)
        self.assertIn("issue-02: script/issue-02/script.md is not found", lines)
        self.assertNotIn("SHIP: no issues", text)

    def test_bad_issue_name_refuses_plainly(self):
        cases = (
            ("../x", "Error: ../x: path is outside the repository"),
            (
                "issue-01/sub",
                "Error: issue-01/sub: path is outside the repository",
            ),
            (
                "issue-99",
                "Error: unknown issue 'issue-99': "
                "script/issue-99/script.md is not found",
            ),
            ("--bogus", "Error: unknown option '--bogus'"),
        )
        for script in ("ship_status.py", "art_sizes.py"):
            for raw, expected in cases:
                with self.subTest(script=script, raw=raw):
                    result = self.run_tool(script, raw)
                    self.assert_one_error_line(result, expected)
                    self.assertFalse((self.repo / "build").exists())
        for script in ("ship_status.py", "art_sizes.py"):
            result = self.run_tool(script, "--issue", "")
            self.assert_one_error_line(
                result, "Error: --issue needs an issue name"
            )

    def test_unwritable_build_and_file_refuse_plainly(self):
        build = self.repo / "build"
        build.mkdir()
        os.chmod(build, 0o555)
        self.addCleanup(lambda: os.chmod(build, 0o755))
        for script in ("ship_status.py", "art_sizes.py"):
            result = self.run_tool(script, "issue-01")
            self.assert_one_error_line(
                result, "Error: cannot write build/: folder is read-only"
            )
        os.chmod(build, 0o755)
        report = build / "ship-status.md"
        report.write_text("old\n", encoding="utf-8")
        os.chmod(report, 0o444)
        self.addCleanup(lambda: os.chmod(report, 0o644))
        result = self.run_tool("ship_status.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/ship-status.md: file is read-only",
        )
        self.assertEqual(report.read_text(encoding="utf-8"), "old\n")
        os.chmod(report, 0o644)
        art_dir = build / "art-sizes"
        art_dir.mkdir()
        os.chmod(art_dir, 0o555)
        self.addCleanup(lambda: os.chmod(art_dir, 0o755))
        result = self.run_tool("art_sizes.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/art-sizes: folder is read-only",
        )

    def test_size_numbers_match_print_check_and_page_proof(self):
        result = self.run_tool("art_sizes.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        art = (self.repo / "build" / "art-sizes" / "issue-01.md").read_text(
            encoding="utf-8"
        )
        print_check, page_proof = self.load_rule_modules()
        old = os.getcwd()
        try:
            os.chdir(self.repo)
            print_rules = print_check.load_print_rules(self.repo)
            panel_rules = page_proof.load_panel_rules(self.repo)
            shown, _plan, proof_pages, model_print, model_panel = (
                page_proof.build_model(self.repo, "issue-01")
            )
        finally:
            os.chdir(old)
        limits = print_check.image_limits(print_rules)
        margin_in = page_proof.margin_inches(
            panel_rules, limits["trim_w_in"]
        )
        margin_px = print_check.required_pixels(margin_in, limits["ppi"])
        safe_w = limits["trim_w_px"] - 2 * margin_px
        safe_h = limits["trim_h_px"] - 2 * margin_px
        expected_page = (
            f"with bleed {limits['full_w_px']} x {limits['full_h_px']} pixels; "
            f"without bleed {limits['trim_w_px']} x {limits['trim_h_px']} "
            f"pixels; safe-margin box {safe_w} x {safe_h} pixels"
        )
        page_lines = [
            line for line in art.splitlines() if line.startswith("Page 1: ")
        ]
        self.assertEqual(len(page_lines), 1)
        self.assertIn(expected_page, page_lines[0])
        self.assertIn(shown, ("script/issue-01/script.md",))
        self.assertEqual(model_print, print_rules)
        self.assertEqual(model_panel, panel_rules)
        for page in proof_pages:
            for panel in page["panels"]:
                expected = (
                    f"Panel {panel['panel']} ("
                    f"{panel.get('script_id') or 'p%02d' % panel['panel']}): "
                    f"panel image {panel['width_px']} x "
                    f"{panel['height_px']} pixels;"
                )
                self.assertIn(expected, art)
        page = self.repo / "pages" / "issue-01" / "page-01.png"
        page.write_bytes(HELPERS.trim_page_png())
        result = self.run_tool("ship_status.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = (self.repo / "build" / "ship-status.md").read_text(
            encoding="utf-8"
        )
        expected_blocker = (
            f"issue-01: page-01.png is 1988 x 3057 pixels; needs at least "
            f"{limits['full_w_px']} x {limits['full_h_px']} pixels for "
            f"{print_check.fmt_number(limits['bleed_in'])} in bleed at "
            f"{print_check.fmt_number(limits['ppi'])} ppi"
        )
        self.assertIn(expected_blocker, report)

    def test_print_rule_change_changes_both_files(self):
        rules_path = self.repo / "spec" / "print_rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["required_ppi"] = 600
        rules_path.write_text(json.dumps(rules, indent=2) + "\n", encoding="utf-8")
        page = self.repo / "pages" / "issue-01" / "page-01.png"
        page.write_bytes(HELPERS.trim_page_png())
        result = self.run_tool("art_sizes.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        art = (self.repo / "build" / "art-sizes" / "issue-01.md").read_text(
            encoding="utf-8"
        )
        print_check, page_proof = self.load_rule_modules()
        old = os.getcwd()
        try:
            os.chdir(self.repo)
            print_rules = print_check.load_print_rules(self.repo)
        finally:
            os.chdir(old)
        limits = print_check.image_limits(print_rules)
        self.assertEqual((limits["full_w_px"], limits["full_h_px"]), (4125, 6263))
        self.assertEqual(
            (limits["trim_w_px"], limits["trim_h_px"]), (3975, 6113)
        )
        self.assertIn(
            "with bleed 4125 x 6263 pixels; without bleed 3975 x 6113 pixels;",
            art,
        )
        self.assertNotIn("2063 x 3132", art)
        self.assertNotIn("1988 x 3057", art)
        result = self.run_tool("ship_status.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = (self.repo / "build" / "ship-status.md").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "issue-01: page-01.png is 1988 x 3057 pixels; needs at least "
            "3975 x 6113 pixels for 6.625 x 10.187 in at 600 ppi",
            report,
        )
        self.assertIn(
            "issue-01: page-04.png is 2063 x 3132 pixels; needs at least "
            "3975 x 6113 pixels for 6.625 x 10.187 in at 600 ppi",
            report,
        )
        self.assertNotIn("2063 x 3132 pixels for 0.125", report)

    def test_symlinked_build_and_report_paths_refuse_plainly(self):
        outside = self.base / "outside"
        outside.mkdir()
        marker = outside / "keep.txt"
        marker.write_text("keep\n", encoding="utf-8")
        build = self.repo / "build"
        build.symlink_to(outside, target_is_directory=True)
        expected_build = (
            "Error: cannot write build/: path is a symlink; refusing to "
            "write through it"
        )
        for script in ("ship_status.py", "art_sizes.py"):
            with self.subTest(script=script, target="build"):
                result = self.run_tool(script, "issue-01")
                self.assert_one_error_line(result, expected_build)
        self.assertEqual(
            sorted(path.name for path in outside.iterdir()), ["keep.txt"]
        )
        build.unlink()

        build.mkdir()
        report = build / "ship-status.md"
        report.symlink_to(outside / "ship-status.md")
        result = self.run_tool("ship_status.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/ship-status.md: path is a symlink; "
            "refusing to write through it",
        )
        report.unlink()

        art_dir = build / "art-sizes"
        art_dir.symlink_to(outside, target_is_directory=True)
        result = self.run_tool("art_sizes.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/art-sizes: path is a symlink; "
            "refusing to write through it",
        )
        self.assertEqual(
            sorted(path.name for path in outside.iterdir()), ["keep.txt"]
        )
        art_dir.unlink()

        art_dir.mkdir()
        art_file = art_dir / "issue-01.md"
        art_file.symlink_to(outside / "issue-01.md")
        result = self.run_tool("art_sizes.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/art-sizes/issue-01.md: path is a "
            "symlink; refusing to write through it",
        )
        self.assertEqual(
            sorted(path.name for path in outside.iterdir()), ["keep.txt"]
        )

    def test_stale_reports_removed_when_issue_is_gone(self):
        report = self.repo / "build" / "ship-status.md"
        art = self.repo / "build" / "art-sizes" / "issue-01.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        art.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("SHIP: issue-01 ready\n", encoding="utf-8")
        art.write_text("# old art sizes\n", encoding="utf-8")
        shutil.rmtree(self.repo / "script" / "issue-01")
        shutil.rmtree(self.repo / "pages" / "issue-01")
        shutil.rmtree(self.repo / "panels" / "issue-01")
        (self.repo / "lettering" / "issue-01.md").unlink()
        result = self.run_tool("ship_status.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            report.read_text(encoding="utf-8"), "SHIP: no issues\n"
        )
        result = self.run_tool("art_sizes.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "OK: no issues to size")
        self.assertFalse(art.exists())
        self.assertNotIn("SHIP: issue-01 ready", report.read_text(encoding="utf-8"))

    def test_bad_or_malformed_rules_refuse_with_file_and_value(self):
        rules_path = self.repo / "spec" / "print_rules.json"
        original = rules_path.read_text(encoding="utf-8")
        rules = json.loads(original)
        report = self.repo / "build" / "ship-status.md"
        art = self.repo / "build" / "art-sizes" / "issue-01.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        art.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("SHIP: issue-01 ready\n", encoding="utf-8")
        art.write_text("# old art sizes\n", encoding="utf-8")
        self.assertTrue(report.is_file())
        self.assertTrue(art.is_file())

        cases = (
            (0, "required_ppi must be a number above 0 and at most 2400 (got 0)"),
            (-5, "required_ppi must be a number above 0 and at most 2400 (got -5)"),
            (
                "fast",
                'required_ppi must be a number above 0 and at most 2400 '
                '(got "fast")',
            ),
        )
        for value, needle in cases:
            data = json.loads(original)
            data["required_ppi"] = value
            rules_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            for script in ("ship_status.py", "art_sizes.py"):
                with self.subTest(script=script, value=value):
                    result = self.run_tool(script, "issue-01")
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertEqual(result.stderr, "")
                    lines = [
                        line
                        for line in result.stdout.splitlines()
                        if line.strip()
                    ]
                    self.assertEqual(len(lines), 1, result.stdout)
                    self.assertIn("Error: spec/print_rules.json: ", lines[0])
                    self.assertIn(needle, lines[0])
                    self.assertNotIn("Traceback", result.stdout)
                    if script == "ship_status.py":
                        self.assertFalse(report.exists())
                    else:
                        self.assertFalse(art.exists())

        data = json.loads(original)
        data["bleed"]["in"] = 0
        data["bleed"]["mm"] = 0
        rules_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        result = self.run_tool("ship_status.py", "issue-01")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("spec/print_rules.json", result.stdout)
        self.assertIn("bleed in must be a positive number (got 0)", result.stdout)
        rules_path.write_text(original, encoding="utf-8")

        panel_path = self.repo / "spec" / "panel_rules.json"
        panel_original = panel_path.read_text(encoding="utf-8")
        panel_data = json.loads(panel_original)
        panel_data["safe_margin"]["value"] = "wide"
        panel_path.write_text(json.dumps(panel_data, indent=2), encoding="utf-8")
        for script in ("ship_status.py", "art_sizes.py"):
            with self.subTest(script=script, panel="wide"):
                result = self.run_tool(script, "issue-01")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                lines = [
                    line
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn(
                    'Error: spec/panel_rules.json: safe_margin value must be '
                    'a number (got "wide")',
                    lines[0],
                )
                self.assertNotIn("Traceback", result.stdout)
        panel_path.write_text(panel_original, encoding="utf-8")

        rules_path.write_text("{ not json\n", encoding="utf-8")
        for script in ("ship_status.py", "art_sizes.py"):
            with self.subTest(script=script, malformed=True):
                result = self.run_tool(script, "issue-01")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                lines = [
                    line
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn("Error: spec/print_rules.json: invalid JSON:", lines[0])
                self.assertNotIn("Traceback", result.stdout)

        rules_path.write_text(original, encoding="utf-8")
        os.chmod(rules_path, 0)
        self.addCleanup(lambda: os.chmod(rules_path, 0o644))
        for script in ("ship_status.py", "art_sizes.py"):
            with self.subTest(script=script, unreadable=True):
                result = self.run_tool(script, "issue-01")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                lines = [
                    line
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn(
                    "Error: spec/print_rules.json: cannot read: permission denied",
                    lines[0],
                )
                self.assertNotIn("Traceback", result.stdout)
        os.chmod(rules_path, 0o644)

        panel_path.write_text("{ not json\n", encoding="utf-8")
        for script in ("ship_status.py", "art_sizes.py"):
            with self.subTest(script=script, panel_malformed=True):
                result = self.run_tool(script, "issue-01")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                lines = [
                    line
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn(
                    "Error: spec/panel_rules.json: invalid JSON:", lines[0]
                )
                self.assertNotIn("Traceback", result.stdout)
        panel_path.write_text(panel_original, encoding="utf-8")
        os.chmod(panel_path, 0)
        self.addCleanup(lambda: os.chmod(panel_path, 0o644))
        for script in ("ship_status.py", "art_sizes.py"):
            with self.subTest(script=script, panel_unreadable=True):
                result = self.run_tool(script, "issue-01")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                lines = [
                    line
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn(
                    "Error: spec/panel_rules.json: cannot read: permission denied",
                    lines[0],
                )
                self.assertNotIn("Traceback", result.stdout)

    def test_missing_helper_script_refuses_plainly(self):
        helper = self.repo / "scripts" / "print_check.py"
        saved = helper.read_bytes()
        helper.unlink()
        try:
            for script in ("ship_status.py", "art_sizes.py"):
                with self.subTest(script=script):
                    result = self.run_tool(script, "issue-01")
                    self.assert_one_error_line(
                        result, "Error: scripts/print_check.py is not found"
                    )
        finally:
            helper.write_bytes(saved)
            helper.chmod(0o755)

        helper = self.repo / "scripts" / "page_plan_check.py"
        saved = helper.read_bytes()
        helper.unlink()
        try:
            for script in ("ship_status.py", "art_sizes.py"):
                with self.subTest(script=script, page_plan=True):
                    result = self.run_tool(script, "issue-01")
                    self.assert_one_error_line(
                        result,
                        "Error: scripts/page_plan_check.py is not found",
                    )
        finally:
            helper.write_bytes(saved)
            helper.chmod(0o755)

        helper = self.repo / "scripts" / "publish_pack.py"
        saved = helper.read_bytes()
        helper.unlink()
        try:
            result = self.run_tool("ship_status.py", "issue-01")
            self.assert_one_error_line(
                result, "Error: scripts/publish_pack.py is not found"
            )
        finally:
            helper.write_bytes(saved)
            helper.chmod(0o755)

    def test_full_or_failed_write_cleans_temp_and_keeps_old_report(self):
        build = self.repo / "build"
        art_dir = build / "art-sizes"
        art_dir.mkdir(parents=True)
        report = build / "ship-status.md"
        report.write_text("old report\n", encoding="utf-8")
        art = art_dir / "issue-01.md"
        art.write_text("old sizes\n", encoding="utf-8")
        (build / ".ship-status.md.stale.tmp").write_text(
            "stale\n", encoding="utf-8"
        )
        (art_dir / ".issue-01.md.stale.tmp").write_text(
            "stale\n", encoding="utf-8"
        )
        spec = importlib.util.spec_from_file_location(
            "b80_ship_status_writer", self.repo / "scripts" / "ship_status.py"
        )
        ship = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ship)
        old = os.getcwd()
        try:
            os.chdir(self.repo)
            ship.clean_stale_temps(self.repo, Path("build") / "ship-status.md")
            with mock.patch(
                "os.replace",
                side_effect=OSError(errno.ENOSPC, "No space left on device"),
            ):
                with self.assertRaises(ship.Refusal) as caught:
                    ship.write_text_atomic(
                        self.repo, Path("build") / "ship-status.md", "new\n"
                    )
            with mock.patch.object(
                ship, "build_report", return_value="new\n"
            ), mock.patch(
                "os.replace",
                side_effect=OSError(errno.ENOSPC, "No space left on device"),
            ):
                captured = io.StringIO()
                with contextlib.redirect_stdout(captured):
                    rc = ship.main(["issue-01"])
            self.assertEqual(rc, 1)
            self.assertEqual(
                captured.getvalue().strip(),
                "Error: cannot write build/ship-status.md: "
                "No space left on device",
            )
        finally:
            os.chdir(old)
        self.assertEqual(
            str(caught.exception),
            "cannot write build/ship-status.md: No space left on device",
        )
        self.assertEqual(report.read_text(encoding="utf-8"), "old report\n")
        self.assertEqual(
            [path.name for path in build.glob("*.tmp")], []
        )

        spec = importlib.util.spec_from_file_location(
            "b80_art_sizes_writer", self.repo / "scripts" / "art_sizes.py"
        )
        art_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(art_module)
        try:
            os.chdir(self.repo)
            art_module.clean_stale_temps(self.repo)
            with mock.patch(
                "os.replace",
                side_effect=OSError(errno.ENOSPC, "No space left on device"),
            ):
                with self.assertRaises(art_module.Refusal) as caught:
                    art_module.stage_and_swap_reports(
                        self.repo,
                        [
                            (
                                Path("build") / "art-sizes" / "issue-01.md",
                                "new\n",
                            )
                        ],
                    )
        finally:
            os.chdir(old)
        self.assertEqual(
            str(caught.exception),
            "cannot write build/art-sizes/issue-01.md: No space left on device",
        )
        self.assertEqual(art.read_text(encoding="utf-8"), "old sizes\n")
        self.assertEqual(
            sorted(path.name for path in art_dir.iterdir()), ["issue-01.md"]
        )

    def test_late_failed_and_skipped_steps_never_report_ready(self):
        late = self.repo / "scripts" / "publish_check.py"
        saved_late = late.read_bytes()
        pdf_build = self.repo / "scripts" / "build_pdf.py"
        saved_pdf = pdf_build.read_bytes()
        late.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        pdf_build.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        try:
            result = self.run_tool("ship_status.py", "issue-01")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            text = (self.repo / "build" / "ship-status.md").read_text(
                encoding="utf-8"
            )
            lines = [line for line in text.splitlines() if line.strip()]
            self.assertEqual(lines[0], "SHIP: issue-01 not ready")
            self.assertNotIn("SHIP: issue-01 ready", text)
            self.assertTrue(
                any("scripts/publish_check.py exited 1" in line for line in lines),
                text,
            )
            self.assertTrue(
                any("scripts/build_pdf.py exited 1" in line for line in lines),
                text,
            )
            self.assertTrue(
                any(
                    "scripts/pdf_check.py was skipped because "
                    "scripts/build_pdf.py failed" in line
                    for line in lines
                ),
                text,
            )
        finally:
            late.write_bytes(saved_late)
            pdf_build.write_bytes(saved_pdf)

    def test_bleed_change_changes_both_files(self):
        rules_path = self.repo / "spec" / "print_rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["bleed"] = {"in": 0.25, "mm": 6.35}
        rules["page_size"]["width"] = {"in": 7.125, "mm": 180.975}
        rules["page_size"]["height"] = {"in": 10.687, "mm": 271.4498}
        rules_path.write_text(json.dumps(rules, indent=2) + "\n", encoding="utf-8")
        result = self.run_tool("art_sizes.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        art = (self.repo / "build" / "art-sizes" / "issue-01.md").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "with bleed 2138 x 3207 pixels; without bleed 1988 x 3057 pixels; "
            "safe-margin box 1916 x 2985 pixels.",
            art,
        )
        self.assertIn("with 0.25 in bleed", art)
        self.assertNotIn("with bleed 2063 x 3132", art)
        result = self.run_tool("ship_status.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = (self.repo / "build" / "ship-status.md").read_text(
            encoding="utf-8"
        )
        self.assertEqual(report.splitlines()[0], "SHIP: issue-01 not ready")
        self.assertIn(
            "issue-01: page-01.png is 2063 x 3132 pixels; needs at least "
            "2138 x 3207 pixels for 0.25 in bleed at 300 ppi",
            report,
        )
        self.assertNotIn("2063 x 3132 pixels for 0.125", report)

    def test_non_executable_helper_refuses_plainly(self):
        helper = self.repo / "scripts" / "print_check.py"
        helper.chmod(0o644)
        self.addCleanup(lambda: helper.chmod(0o755))
        for script in ("ship_status.py", "art_sizes.py"):
            with self.subTest(script=script):
                result = self.run_tool(script, "issue-01")
                self.assert_one_error_line(
                    result, "Error: scripts/print_check.py is not executable"
                )

    def test_symlinked_pack_and_input_paths_refuse_plainly(self):
        outside = self.base / "outside-pack"
        outside.mkdir()
        outside_pages = self.base / "outside-pages"
        outside_pages.mkdir()
        marker = outside / "keep.txt"
        marker.write_text("keep\n", encoding="utf-8")

        build = self.repo / "build"
        build.mkdir()
        publish = build / "publish"
        publish.symlink_to(outside, target_is_directory=True)
        result = self.run_tool("ship_status.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/publish: path is a symlink; "
            "refusing to write through it",
        )
        publish.unlink()

        issue_pack = publish / "issue-01"
        issue_pack.mkdir(parents=True)
        note = issue_pack / "ship-note.txt"
        note.symlink_to(outside / "ship-note.txt")
        result = self.run_tool("ship_status.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/publish/issue-01/ship-note.txt: "
            "path is a symlink; refusing to write through it",
        )
        self.assertFalse((outside / "ship-note.txt").exists())
        self.assertEqual(
            sorted(path.name for path in outside.iterdir()), ["keep.txt"]
        )

        page = self.repo / "pages" / "issue-01" / "page-01.png"
        saved_page = page.read_bytes()
        page.unlink()
        page.symlink_to(outside_pages / "page-01.png")
        try:
            result = self.run_tool("ship_status.py", "issue-01")
            self.assert_one_error_line(
                result,
                "Error: pages/issue-01/page-01.png: path is a symlink; "
                "refusing to read outside the repo",
            )
        finally:
            page.unlink()
            page.write_bytes(saved_page)

    def test_publish_pack_failure_reports_each_skipped_pack_step(self):
        pack = self.repo / "scripts" / "publish_pack.py"
        saved = pack.read_bytes()
        pack.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        try:
            result = self.run_tool("ship_status.py", "issue-01")
            self.assertEqual(
                result.returncode, 0, result.stdout + result.stderr
            )
            text = (self.repo / "build" / "ship-status.md").read_text(
                encoding="utf-8"
            )
            lines = [line for line in text.splitlines() if line.strip()]
            self.assertEqual(lines[0], "SHIP: issue-01 not ready")
            self.assertNotIn("SHIP: issue-01 ready", text)
            self.assertIn(
                "issue-01: scripts/publish_pack.py exited 1", lines
            )
            self.assertIn(
                "issue-01: scripts/build_epub.py was skipped because "
                "scripts/publish_pack.py failed",
                lines,
            )
            self.assertIn(
                "issue-01: scripts/epub_access_check.py was skipped because "
                "scripts/publish_pack.py failed",
                lines,
            )
            self.assertIn(
                "issue-01: scripts/build_reader.py was skipped because "
                "scripts/publish_pack.py failed",
                lines,
            )
        finally:
            pack.write_bytes(saved)
            pack.chmod(0o755)

    def test_failed_pack_step_names_script_and_skips_dependents(self):
        pack = self.repo / "scripts" / "publish_pack.py"
        saved = pack.read_bytes()
        pack.write_text(
            "import sys\n"
            "print('EPUB build: FAIL: build_epub failed')\n"
            "print('PUBLISH: issue-01 not ready: build_epub failed')\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )
        try:
            result = self.run_tool("ship_status.py", "issue-01")
            self.assertEqual(
                result.returncode, 0, result.stdout + result.stderr
            )
            text = (self.repo / "build" / "ship-status.md").read_text(
                encoding="utf-8"
            )
            lines = [line for line in text.splitlines() if line.strip()]
            self.assertEqual(lines[0], "SHIP: issue-01 not ready")
            self.assertNotIn("SHIP: issue-01 ready", text)
            self.assertTrue(
                any(
                    line.startswith("issue-01: scripts/build_epub.py failed:")
                    for line in lines
                ),
                text,
            )
            self.assertIn(
                "issue-01: scripts/epub_access_check.py was skipped "
                "because scripts/build_epub.py failed",
                lines,
            )
            self.assertIn(
                "issue-01: scripts/build_reader.py was skipped because "
                "scripts/build_epub.py failed",
                lines,
            )
        finally:
            pack.write_bytes(saved)
            pack.chmod(0o755)

    def test_stale_report_is_replaced_not_appended(self):
        empty_repo = self.base / "stale-empty"
        self.make_repo(empty_repo, with_issue=False)
        build = empty_repo / "build"
        build.mkdir()
        report = build / "ship-status.md"
        report.write_text(
            "SHIP: issue-01 ready\nold blocker line\n", encoding="utf-8"
        )
        result = self.run_tool("ship_status.py", repo=empty_repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            report.read_text(encoding="utf-8"), "SHIP: no issues\n"
        )
        self.assertNotIn("old blocker line", report.read_text(encoding="utf-8"))
        self.assertEqual([path.name for path in build.glob("*.tmp")], [])
        self.assertFalse((build / "publish").exists())

    def test_wired_into_existing_15_checks(self):
        spec = importlib.util.spec_from_file_location(
            "b79_check_all", self.repo / "scripts" / "check_all.py"
        )
        check_all = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check_all)
        old = os.getcwd()
        try:
            os.chdir(self.repo)
            checks = check_all.build_checks()
        finally:
            os.chdir(old)
        self.assertEqual(len(checks), 15)
        flat = [
            " ".join(command)
            for command in check_all.EXTRA_RULES["panel art"]
        ]
        self.assertEqual(
            sum("ship_status.py" in command for command in flat), 1
        )
        self.assertEqual(sum("art_sizes.py" in command for command in flat), 1)
        spec = importlib.util.spec_from_file_location(
            "b79_wiring_check", self.repo / "scripts" / "wiring_check.py"
        )
        wiring = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wiring)
        self.assertIn("ship_status.py", wiring.NON_CHECK_SCRIPTS)
        self.assertIn("art_sizes.py", wiring.NON_CHECK_SCRIPTS)


if __name__ == "__main__":
    unittest.main()
