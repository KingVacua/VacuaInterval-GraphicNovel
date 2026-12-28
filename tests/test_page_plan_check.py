"""Tests for scripts/page_plan_check.py and its gate wiring."""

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
CHECK = REPO / "scripts" / "page_plan_check.py"
CHECK_ALL = REPO / "scripts" / "check_all.py"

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

CLEAN_PLAN = """# Issue 01: TEST FIXTURE ONLY

Status: script
Page count: 2
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY.

## Page 1
### Panel 1
- Shape: full width
- Action: TEST FIXTURE ONLY.

### Panel 2
- Shape: half width
- Action: TEST FIXTURE ONLY.

## Page 2
### Panel 1
- Shape: full width
- Action: TEST FIXTURE ONLY.

## Continuity checks
- [ ] Characters match Canon files
"""


class TestPagePlanCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b62-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "repo"
        self.root.mkdir()
        shutil.copytree(REPO / "spec", self.root / "spec")
        (self.root / "script" / "issue-01").mkdir(parents=True)
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )

    def write_plan(self, text, issue="issue-01"):
        folder = self.root / "script" / issue
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "script.md").write_text(text, encoding="utf-8")

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run_check(self, cwd=None, *args, env=None):
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=cwd or self.root,
            env=env or self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    @staticmethod
    def fail_lines(result):
        return [
            line
            for line in result.stdout.splitlines()
            if line.startswith("FAIL:")
        ]

    def test_real_repo_page_plan_passes_with_zero_counts(self):
        if any(
            child.is_dir()
            for child in (REPO / "script").iterdir()
            if child.name != ".gitkeep"
        ):
            self.skipTest("nested copy holds a fixture issue under script/")
        result = self.run_check(REPO)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (0 pages, 0 panels checked)\nPAGE_PLAN pages=0 panels=0",
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)

    def test_clean_page_plan_passes_with_page_and_panel_counts(self):
        self.write_plan(CLEAN_PLAN)
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (2 pages, 3 panels checked)\nPAGE_PLAN pages=2 panels=3",
        )

    def test_repeated_page_number_refuses_with_one_line(self):
        self.write_plan(
            CLEAN_PLAN.replace("## Page 1\n", "## Page 1\n\n## Page 1\n", 1)
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            ["FAIL: script/issue-01/script.md: page 1 is repeated."],
        )

    def test_skipped_page_number_refuses_with_one_line(self):
        self.write_plan(CLEAN_PLAN.replace("## Page 2", "## Page 3"))
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            ["FAIL: script/issue-01/script.md: page 2 is skipped."],
        )

    def test_repeated_panel_number_refuses_with_one_line_each(self):
        self.write_plan(CLEAN_PLAN.replace("### Panel 2", "### Panel 1"))
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            [
                "FAIL: script/issue-01/script.md: page 1 panel 1 is "
                "repeated.",
                "FAIL: script/issue-01/script.md: page 1 panel 1 shares "
                "script id p01 with another panel.",
            ],
        )

    def test_skipped_panel_number_refuses_with_one_line(self):
        self.write_plan(CLEAN_PLAN.replace("### Panel 2", "### Panel 3"))
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            ["FAIL: script/issue-01/script.md: page 1 panel 2 is skipped."],
        )

    def test_panel_without_script_id_refuses_with_one_line(self):
        self.write_plan(CLEAN_PLAN.replace("### Panel 2", "### Panel"))
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            [
                "FAIL: script/issue-01/script.md: page 1 has a panel "
                "with no script id."
            ],
        )

    def test_panel_size_over_print_page_cap_refuses_with_one_line(self):
        self.write_plan(CLEAN_PLAN)
        rules_path = self.root / "spec" / "print_rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["size_cap"]["width_px"] = 1000
        rules_path.write_text(
            json.dumps(rules, indent=2) + "\n", encoding="utf-8"
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            [
                "FAIL: script/issue-01/script.md: page 1 panel 1 (p01) "
                "size 1632 x 1224 pixels does not fit its page under "
                "spec/print_rules.json (size cap is 1000 x 6265 pixels).",
                "FAIL: script/issue-01/script.md: page 1 panel 2 (p02) "
                "size 1632 x 1224 pixels does not fit its page under "
                "spec/print_rules.json (size cap is 1000 x 6265 pixels).",
                "FAIL: script/issue-01/script.md: page 2 panel 1 (p03) "
                "size 3384 x 2538 pixels does not fit its page under "
                "spec/print_rules.json (size cap is 1000 x 6265 pixels).",
            ],
        )

    def test_no_network_is_called(self):
        self.write_plan(CLEAN_PLAN)
        good = self.run_check()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.write_plan(CLEAN_PLAN.replace("## Page 2", "## Page 3"))
        bad = self.run_check()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        for result in (good, bad):
            self.assertNotIn("network use is blocked", result.stdout)
            self.assertNotIn("network use is blocked", result.stderr)

    def test_gate_stays_at_15_checks_and_runs_page_plan(self):
        spec = importlib.util.spec_from_file_location(
            "page_plan_check_all_under_test", CHECK_ALL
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
        self.assertIn("panel art", [name for name, _command in checks])
        flat = [
            " ".join(command)
            for command in module.EXTRA_RULES["panel art"]
        ]
        self.assertEqual(
            sum("page_plan_check.py" in command for command in flat), 1
        )

    def test_empty_or_missing_script_passes_with_zero_counts(self):
        shutil.rmtree(self.root / "script" / "issue-01")
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (0 pages, 0 panels checked)\nPAGE_PLAN pages=0 panels=0",
        )
        self.assertNotIn("Error:", result.stdout)
        shutil.rmtree(self.root / "script")
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (0 pages, 0 panels checked)\nPAGE_PLAN pages=0 panels=0",
        )
        self.assertNotIn("Error:", result.stdout)

    def test_unreadable_script_file_refuses_with_plain_line(self):
        self.write_plan(CLEAN_PLAN)
        script = self.root / "script" / "issue-01" / "script.md"
        script.chmod(0)
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn("cannot read: permission denied", lines[0])

    def test_bad_arguments_and_missing_rules_fail_plainly(self):
        help_result = self.run_check(REPO, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn(
            "Usage: python scripts/page_plan_check.py", help_result.stdout
        )
        bad_arg = self.run_check(REPO, "--bogus")
        self.assertEqual(bad_arg.returncode, 1, bad_arg.stdout)
        self.assertEqual(bad_arg.stderr, "")
        lines = [line for line in bad_arg.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, bad_arg.stdout)
        self.assertTrue(lines[0].startswith("Error: "), bad_arg.stdout)
        self.write_plan(CLEAN_PLAN)
        (self.root / "spec" / "print_rules.json").unlink()
        missing = self.run_check()
        self.assertEqual(missing.returncode, 1, missing.stdout)
        self.assertEqual(missing.stderr, "")
        self.assertIn("Error: ", missing.stdout)
        self.assertNotIn("Traceback", missing.stdout)


if __name__ == "__main__":
    unittest.main()
