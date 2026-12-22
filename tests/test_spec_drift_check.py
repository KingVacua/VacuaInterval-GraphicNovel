"""Tests for scripts/spec_drift_check.py, the two-rule-file drift check."""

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
CHECK = REPO / "scripts" / "spec_drift_check.py"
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


class TestSpecDriftCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b59-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "repo"
        (self.root / "spec").mkdir(parents=True)
        shutil.copy2(
            REPO / "spec" / "panel_rules.json",
            self.root / "spec" / "panel_rules.json",
        )
        shutil.copy2(
            REPO / "spec" / "print_rules.json",
            self.root / "spec" / "print_rules.json",
        )
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run_check(self, cwd=None, *args):
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=cwd or self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def read_rule(self, name):
        path = self.root / "spec" / name
        return json.loads(path.read_text(encoding="utf-8"))

    def write_rule(self, name, data):
        path = self.root / "spec" / name
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def fail_lines(result):
        return [
            line
            for line in result.stdout.splitlines()
            if line.startswith("FAIL:")
        ]

    def test_real_specs_agree_and_make_no_network_calls(self):
        result = self.run_check(REPO)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn(
            "OK: spec drift check passed: spec/panel_rules.json and "
            "spec/print_rules.json agree.",
            result.stdout,
        )
        self.assertNotIn("FAIL:", result.stdout)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)

    def test_agreement_passes_with_notes(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("OK: spec drift check passed", result.stdout)
        self.assertIn(
            "Note: spec/panel_rules.json holds safe_margin; "
            "spec/print_rules.json does not.",
            result.stdout,
        )
        self.assertIn(
            "Note: spec/print_rules.json holds page_size; "
            "spec/panel_rules.json does not.",
            result.stdout,
        )
        self.assertNotIn("FAIL:", result.stdout)
        self.assertNotIn("network use is blocked", result.stdout)

    def test_page_shape_disagreement_refuses_with_its_line(self):
        rules = self.read_rule("print_rules.json")
        rules["page_size"]["height"]["in"] = 10.637
        self.write_rule("print_rules.json", rules)
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            [
                "FAIL: spec/print_rules.json page_size height 10.637in "
                "does not match trim height 10.187in plus 2 x bleed "
                "0.125in = 10.437in."
            ],
        )
        self.assertNotIn("OK:", result.stdout)

    def test_safe_margin_disagreement_refuses_with_its_line(self):
        rules = self.read_rule("panel_rules.json")
        rules["safe_margin"]["value"] = 2
        self.write_rule("panel_rules.json", rules)
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            [
                "FAIL: spec/panel_rules.json safe_margin 2rem is larger "
                "than the print safe area of 0.125in at 300 ppi."
            ],
        )
        self.assertNotIn("OK:", result.stdout)

    def test_print_safe_area_value_is_used_when_print_rules_names_it(self):
        print_rules = self.read_rule("print_rules.json")
        print_rules["safe_area"] = {"in": 0.1}
        self.write_rule("print_rules.json", print_rules)
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(
            self.fail_lines(result),
            [
                "FAIL: spec/panel_rules.json safe_margin 1rem is larger "
                "than the print safe area of 0.1in at 300 ppi."
            ],
        )

    def test_line_and_character_limit_disagreements_refuse(self):
        cases = (
            (
                "characters",
                "characters_per_line",
                57,
                "FAIL: spec/panel_rules.json line_limits "
                "characters_per_line 57 needs 6.743in, larger than the "
                "print width of 6.625in.",
            ),
            (
                "lines",
                "lines",
                100,
                "FAIL: spec/panel_rules.json line_limits lines 100 needs "
                "11.83in, taller than the print height of 10.187in.",
            ),
        )
        for label, field, value, expected in cases:
            with self.subTest(case=label):
                self.setUp()
                rules = self.read_rule("panel_rules.json")
                rules["line_limits"][field] = value
                self.write_rule("panel_rules.json", rules)
                result = self.run_check()
                self.assertEqual(
                    result.returncode, 1, result.stdout + result.stderr
                )
                self.assertEqual(result.stderr, "")
                self.assertEqual(self.fail_lines(result), [expected])
                self.assertNotIn("OK:", result.stdout)

    def test_shared_value_disagreement_refuses_with_its_line(self):
        rules = self.read_rule("panel_rules.json")
        rules["version"] = 2
        self.write_rule("panel_rules.json", rules)
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.fail_lines(result),
            [
                "FAIL: spec/panel_rules.json version 2 does not match "
                "spec/print_rules.json version 1."
            ],
        )
        self.assertNotIn("OK:", result.stdout)

    def test_note_only_case_exits_zero(self):
        self.write_rule("panel_rules.json", {"version": 1, "only_panel": 7})
        self.write_rule("print_rules.json", {"version": 1, "only_print": 9})
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn(
            "Note: spec/panel_rules.json holds only_panel; "
            "spec/print_rules.json does not.",
            result.stdout,
        )
        self.assertIn(
            "Note: spec/print_rules.json holds only_print; "
            "spec/panel_rules.json does not.",
            result.stdout,
        )
        self.assertNotIn("FAIL:", result.stdout)
        self.assertIn("OK: spec drift check passed", result.stdout)

    def test_gate_stays_at_15_checks_and_runs_spec_drift(self):
        spec = importlib.util.spec_from_file_location(
            "spec_drift_check_all_under_test", CHECK_ALL
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        old = os.getcwd()
        try:
            os.chdir(REPO)
            checks = module.build_checks()
        finally:
            os.chdir(old)
        self.assertEqual(len(checks), 15)
        self.assertIn(
            "panel art",
            [name for name, _command in checks],
        )
        extra = module.EXTRA_RULES["panel art"]
        flat = [" ".join(command) for command in extra]
        self.assertEqual(
            sum("spec_drift_check.py" in command for command in flat), 1
        )
        self.assertEqual(
            sum("print_check.py" in command for command in flat), 1
        )
        self.assertEqual(
            sum("book_rehearsal.py" in command for command in flat), 2
        )
        self.assertEqual(
            sum(
                "book_rehearsal.py --break publish" in command
                for command in flat
            ),
            1,
        )

    def test_bad_inputs_are_plain_and_help_works(self):
        help_result = self.run_check(self.root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertEqual(help_result.stderr, "")
        self.assertIn("Usage: python scripts/spec_drift_check.py", help_result.stdout)
        bad_arg = self.run_check(self.root, "--bogus")
        self.assertEqual(bad_arg.returncode, 1, bad_arg.stdout)
        self.assertEqual(bad_arg.stderr, "")
        self.assertEqual(
            len([line for line in bad_arg.stdout.splitlines() if line.strip()]),
            1,
        )
        self.assertTrue(bad_arg.stdout.startswith("Error: "))
        (self.root / "spec" / "print_rules.json").unlink()
        missing = self.run_check()
        self.assertEqual(missing.returncode, 1, missing.stdout)
        self.assertEqual(missing.stderr, "")
        self.assertTrue(missing.stdout.startswith("Error: "))
        self.assertIn("spec/print_rules.json", missing.stdout)
        self.assertNotIn("Traceback", missing.stdout)
        self.write_rule("print_rules.json", {"version": 1})
        path = self.root / "spec" / "panel_rules.json"
        path.write_text('{"version": 1, "version": 2}\n', encoding="utf-8")
        duplicate = self.run_check()
        self.assertEqual(duplicate.returncode, 1, duplicate.stdout)
        self.assertIn("duplicate key", duplicate.stdout)
        self.assertNotIn("Traceback", duplicate.stdout)
        outside = self.base / "outside.json"
        outside.write_text('{"version": 1}\n', encoding="utf-8")
        path.unlink()
        path.symlink_to(outside)
        symlink = self.run_check()
        self.assertEqual(symlink.returncode, 1, symlink.stdout)
        self.assertIn("symlink", symlink.stdout)
        self.assertNotIn("Traceback", symlink.stdout)


if __name__ == "__main__":
    unittest.main()
