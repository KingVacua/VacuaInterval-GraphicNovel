"""Tests for scripts/ship_status.py and scripts/art_sizes.py.

Every test runs the tools in a throwaway repository under a socket guard.
No network is allowed.
"""

import importlib.util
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
