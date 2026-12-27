"""Tests for scripts/body_check.py."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "body_check.py"


def pose_record():
    return {
        "panel": "p01",
        "figures": [
            {
                "who": "Vacua",
                "posture": "stand",
                "support": "both feet",
                "joints": {"knee_side_l": 0},
                "hands": {"right": "at side"},
                "contact": ["feet on floor"],
            }
        ],
        "action": "stand",
        "result": "pass",
        "note": "TEST FIXTURE ONLY",
        "reviewer": "Buffy",
        "date": "2026-12-24",
    }


class TestBodyCheck(unittest.TestCase):
    def make_repo(self, record=None, action="A hand rests.", state=None):
        temp = tempfile.TemporaryDirectory(prefix="body-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "spec").mkdir()
        (root / "spec" / "body_rules.json").write_text(
            (REPO / "spec" / "body_rules.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            "## Page 1\n### Panel 1\n"
            f"- Action: {action}\n"
            "- Art notes: TEST FIXTURE ONLY.\n",
            encoding="utf-8",
        )
        (root / "poses").mkdir()
        poses = {"issue": "issue-01", "records": [record or pose_record()]}
        (root / "poses" / "issue-01.json").write_text(
            json.dumps(poses), encoding="utf-8"
        )
        (root / "scenes").mkdir()
        scenes = {
            "issue": "issue-01",
            "briefs": [
                {
                    "panel": "p01",
                    "world_state": state
                    or {"condition": "Healthy", "pain": 0, "fatigue": 0},
                }
            ],
        }
        (root / "scenes" / "issue-01.json").write_text(
            json.dumps(scenes), encoding="utf-8"
        )
        return root

    @staticmethod
    def run_check(root, args=()):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_clean_fixture_passes(self):
        root = self.make_repo()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "ok (1 panels, 1 figures)\n")
        self.assertEqual(result.stderr, "")

    def test_knee_bent_sideways_is_refused(self):
        record = pose_record()
        record["figures"][0]["joints"]["knee_side_l"] = 30
        root = self.make_repo(record)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: p01 Vacua: knee_side_l at 30 outside 0 to 0 degrees",
            result.stdout,
        )

    def test_posture_outside_list_is_refused(self):
        record = pose_record()
        record["figures"][0]["posture"] = "float"
        root = self.make_repo(record)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("posture 'float' not in the list", result.stdout)

    def test_person_without_figure_record_is_refused(self):
        record = pose_record()
        record["figures"] = []
        root = self.make_repo(record)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: p01: shows a person but has no figure record",
            result.stdout,
        )

    def test_heavy_action_with_high_pain_needs_story_reason(self):
        record = pose_record()
        record["action"] = "run"
        state = {"condition": "Bruised", "pain": 8, "fatigue": 9}
        root = self.make_repo(record, action="Vacua runs.", state=state)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "run with pain 8 fatigue 9 and no story reason", result.stdout
        )
        record["story_reason"] = "The line must be pulled before the pour."
        root = self.make_repo(record, action="Vacua runs.", state=state)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_failed_record_or_missing_reviewer_is_refused(self):
        record = pose_record()
        record["result"] = "fail"
        record["reviewer"] = ""
        record["date"] = ""
        root = self.make_repo(record)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("result is 'fail', not pass", result.stdout)
        self.assertIn("no reviewer", result.stdout)
        self.assertIn("no review date", result.stdout)

    def test_help_and_bad_arguments(self):
        root = self.make_repo()
        help_result = self.run_check(root, ("--help",))
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage: python scripts/body_check.py", help_result.stdout)
        bad = self.run_check(root, ("--bogus",))
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertTrue(bad.stdout.startswith("Error: "), bad.stdout)

    def test_drawn_panel_needs_pass_while_undrawn_panel_stays_draft(self):
        record = pose_record()
        record["result"] = "unset"
        root = self.make_repo(record)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        (panels / "issue-01_p01_inks.png").write_bytes(b"placeholder")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error: p01: result is 'unset', not pass", result.stdout)


if __name__ == "__main__":
    unittest.main()
