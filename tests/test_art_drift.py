"""Tests for scripts/art_drift.py, the drawn panel drift report."""

import calendar
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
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
SCRIPT = """# Issue 01: Placeholder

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

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""
ESSENTIALS = (
    "Wide at high, 35mm lens. Location: Test deck at dawn. "
    "Action: The crew rakes the pour. Feeling: resolve, shown in jaw set."
)
JSON_REL = Path("docs/art-review/art-drift.json")
MD_REL = Path("docs/art-review/art-drift.md")


def make_brief(action="The crew rakes the pour.", head="Wide at high, 35mm lens"):
    return {
        "panel": "p01",
        "essentials": (
            f"{head}. Location: Test deck at dawn. "
            f"Action: {action} Feeling: resolve, shown in jaw set."
        ),
        "essences": {
            "emotion": "resolve",
            "body_signal": "jaw set",
            "sensory": "cold deck wind",
        },
        "vibes": {
            "light": "one work lamp",
            "weather": "cold dawn",
            "palette": ["blue-grey", "wet green", "amber"],
            "texture": "damp concrete",
            "sound": "wind",
        },
        "depths": {
            "foreground": "rebar close to the lens",
            "middle_ground": "crew at mid distance",
            "background": "deck edge in shadow",
        },
        "continuity_carry": "Carry from p01: Test deck at dawn.",
        "uniformity": 5,
        "world_state": {"condition": "Healthy", "pain": 1, "fatigue": 2},
    }


def set_mtime(path, date_text):
    year, month, day = (int(part) for part in date_text.split("-"))
    stamp = calendar.timegm((year, month, day, 12, 0, 0))
    os.utime(path, (stamp, stamp))


class TestArtDrift(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="art-drift-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        shutil.copytree(
            REPO / "scripts",
            self.repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        issue_dir = self.repo / "script" / "issue-01"
        issue_dir.mkdir(parents=True)
        (issue_dir / "script.md").write_text(SCRIPT, encoding="utf-8")
        (self.repo / "scenes").mkdir()
        (self.repo / "poses").mkdir()
        (self.repo / "docs" / "art-review").mkdir(parents=True)
        (self.repo / "panels" / "issue-01").mkdir(parents=True)
        (self.repo / "panels" / "issue-01" / "issue-01_p01_inks.png").write_bytes(
            b"image"
        )
        self.scene_path = self.repo / "scenes" / "issue-01.json"
        self.pose_path = self.repo / "poses" / "issue-01.json"
        self.review_path = self.repo / "docs" / "art-review" / "issue-01.json"
        self.write_data()
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )

    def write_data(self):
        self.scene_path.write_text(
            json.dumps(
                {
                    "issue": "issue-01",
                    "rules": "scene-engine.md",
                    "briefs": [make_brief()],
                }
            ),
            encoding="utf-8",
        )
        set_mtime(self.scene_path, "2026-12-20")
        self.pose_path.write_text(
            json.dumps(
                {
                    "issue": "issue-01",
                    "rules": "body-pose-rules.md",
                    "records": [
                        {
                            "panel": "p01",
                            "action": "the crew rakes the pour",
                            "note": (
                                "Action: the crew rakes the pour. "
                                "Feeling: resolve, shown in jaw set."
                            ),
                            "date": "2026-12-27",
                            "reviewer": "Buffy",
                            "result": "pass",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.review_path.write_text(
            json.dumps(
                {
                    "issue": "issue-01",
                    "rules": "cinematic-rules.md",
                    "records": [
                        {
                            "panel": "p01",
                            "page": 1,
                            "shot": "wide",
                            "angle": "high",
                            "lens": "35mm",
                            "action": "The crew rakes the pour.",
                            "feeling": "resolve",
                            "location": "Test deck at dawn",
                            "staging": "Wide at high on the test deck at dawn.",
                            "reviewer": "Buffy",
                            "date": "2026-12-27",
                            "result": "pass",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, str(self.repo / "scripts" / "art_drift.py"), *args],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )

    def report_json(self):
        return json.loads((self.repo / JSON_REL).read_text(encoding="utf-8"))

    def assert_plain_refusal(self, result, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertNotIn("Traceback", text)
        for needle in needles:
            self.assertIn(needle, text)

    def test_clean_case_passes_and_check_only_fails_when_stale(self):
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.strip(),
            "OK: issue-01 drawn 1 drift 0 unchecked 0",
        )
        data = self.report_json()
        panel = data["issues"][0]["panels"][0]
        self.assertEqual(panel["status"], "clean")
        self.assertEqual(panel["differences"], [])
        self.assertTrue((self.repo / MD_REL).is_file())
        result = self.run_tool("--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        md_path = self.repo / MD_REL
        old_md = md_path.read_text(encoding="utf-8")
        md_path.write_text(old_md + "\n", encoding="utf-8")
        result = self.run_tool("--check")
        self.assert_plain_refusal(result, "art-drift.md", "is out of date")

    def test_drift_case_flags_changed_scene_brief_text(self):
        scene = json.loads(self.scene_path.read_text(encoding="utf-8"))
        scene["briefs"][0]["essentials"] = scene["briefs"][0][
            "essentials"
        ].replace("The crew rakes the pour.", "The crew lifts the beam.")
        self.scene_path.write_text(json.dumps(scene), encoding="utf-8")
        set_mtime(self.scene_path, "2026-12-20")
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "OK: issue-01 drawn 1 drift 1 unchecked 0", result.stdout
        )
        panel = self.report_json()["issues"][0]["panels"][0]
        self.assertEqual(panel["status"], "drift")
        fields = {item["field"] for item in panel["differences"]}
        self.assertIn("scene brief action", fields)

    def test_shot_only_change_flags_only_the_shot(self):
        scene = json.loads(self.scene_path.read_text(encoding="utf-8"))
        scene["briefs"][0]["essentials"] = scene["briefs"][0][
            "essentials"
        ].replace("Wide at high, 35mm lens", "Medium at high, 35mm lens")
        self.scene_path.write_text(json.dumps(scene), encoding="utf-8")
        set_mtime(self.scene_path, "2026-12-20")
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        panel = self.report_json()["issues"][0]["panels"][0]
        self.assertEqual(panel["status"], "drift")
        fields = [item["field"] for item in panel["differences"]]
        self.assertEqual(fields, ["shot"])
        self.assertEqual(panel["differences"][0]["source"], "review.shot")

    def test_older_than_brief_review_date_is_drift(self):
        set_mtime(self.scene_path, "2026-12-28")
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        panel = self.report_json()["issues"][0]["panels"][0]
        self.assertEqual(panel["status"], "drift")
        self.assertEqual(
            [item["field"] for item in panel["differences"]], ["review date"]
        )
        self.assertIn("2026-12-27", panel["differences"][0]["recorded"])

    def test_missing_review_record_is_unchecked_not_drift(self):
        review = json.loads(self.review_path.read_text(encoding="utf-8"))
        review["records"] = []
        self.review_path.write_text(json.dumps(review), encoding="utf-8")
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "OK: issue-01 drawn 1 drift 0 unchecked 1", result.stdout
        )
        panel = self.report_json()["issues"][0]["panels"][0]
        self.assertEqual(panel["status"], "unchecked")
        self.assertIn("unchecked", panel["reason"])
        self.assertEqual(panel["differences"], [])
        result = self.run_tool("--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_repeated_panel_id_refuses_and_writes_nothing(self):
        scene = json.loads(self.scene_path.read_text(encoding="utf-8"))
        scene["briefs"].append(make_brief())
        self.scene_path.write_text(json.dumps(scene), encoding="utf-8")
        result = self.run_tool()
        self.assert_plain_refusal(result, "p01", "repeats", "scenes/issue-01.json")
        self.assertFalse((self.repo / JSON_REL).exists())
        self.assertFalse((self.repo / MD_REL).exists())

    def test_missing_file_refuses_and_keeps_old_report(self):
        first = self.run_tool()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        old_json = (self.repo / JSON_REL).read_text(encoding="utf-8")
        old_md = (self.repo / MD_REL).read_text(encoding="utf-8")
        self.pose_path.unlink()
        result = self.run_tool()
        self.assert_plain_refusal(result, "poses/issue-01.json", "is missing")
        self.assertEqual((self.repo / JSON_REL).read_text(encoding="utf-8"), old_json)
        self.assertEqual((self.repo / MD_REL).read_text(encoding="utf-8"), old_md)

    def test_socket_guard_blocks_network_and_tool_still_runs(self):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import socket\nsocket.getaddrinfo('example.invalid', 80)\n",
            ],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("network use is blocked", result.stderr)
        result = self.run_tool("--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Usage: python scripts/art_drift.py", result.stdout)


if __name__ == "__main__":
    unittest.main()
