"""Tests for scripts/art_record_fault_scan.py, the record fault scan."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "art_record_fault_scan.py"
JSON_REL = Path("docs") / "art-review" / "art-fault-scan.json"
MD_REL = Path("docs") / "art-review" / "art-fault-scan.md"


def make_brief(panel, action="The crew stands still.", body_signal="still",
               light="one lamp", weather="cold air"):
    return {
        "panel": panel,
        "essentials": (
            "Wide at high, 35mm lens. Location: Test deck. "
            f"Action: {action} Feeling: calm, shown in {body_signal}."
        ),
        "essences": {
            "emotion": "calm",
            "body_signal": body_signal,
            "sensory": "cold deck wind",
        },
        "vibes": {
            "light": light,
            "weather": weather,
            "palette": ["blue-grey", "wet green", "amber"],
            "texture": "wet stone",
            "sound": "wind",
        },
        "depths": {
            "foreground": "damp rail",
            "middle_ground": "deck",
            "background": "dark wall",
        },
        "continuity_carry": "Carry from the fixture.",
    }


def make_record(panel, camera="Camera holds the frame.", anatomy="Anatomy is true.",
                proportions="Body scale is true.", **extra):
    record = {
        "panel": panel,
        "shot": "wide",
        "angle": "high",
        "lens": "35mm",
        "proportions": "pass",
        "proportions_notes": proportions,
        "anatomy_notes": anatomy,
        "camera_notes": camera,
        "result": "pass",
        "reviewer": "Fixture Reviewer",
        "date": "2026-12-29",
    }
    record.update(extra)
    return record


def make_pose(panel, figures=None):
    return {
        "panel": panel,
        "figures": figures if figures is not None else [],
        "result": "pass",
        "reviewer": "Fixture Reviewer",
        "date": "2026-12-29",
        "action": "The crew stands still",
        "note": "Action: The crew stands still. Feeling: calm.",
    }


class TestArtRecordFaultScan(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "docs" / "art-review").mkdir(parents=True)
        (root / "scenes").mkdir()
        (root / "poses").mkdir()
        return root

    @staticmethod
    def write_issue(root, issue, briefs, records, poses=None):
        review = {
            "issue": issue,
            "records": records,
        }
        (root / "docs" / "art-review" / f"{issue}.json").write_text(
            json.dumps(review, indent=1), encoding="utf-8"
        )
        (root / "scenes" / f"{issue}.json").write_text(
            json.dumps({"issue": issue, "briefs": briefs}, indent=1),
            encoding="utf-8",
        )
        (root / "poses" / f"{issue}.json").write_text(
            json.dumps(
                {"issue": issue, "records": poses or [make_pose("p01")]},
                indent=1,
            ),
            encoding="utf-8",
        )

    @staticmethod
    def run_tool(root, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def scan(self, root, brief, record, poses=None):
        self.write_issue(root, "issue-01", [brief], [record], poses)
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads((root / JSON_REL).read_text(encoding="utf-8"))
        return data, result

    def faults(self, data):
        return [item["fault"] for item in data["flagged"]]

    def test_hair_claim_without_assertion_is_flagged(self):
        root = self.make_repo()
        brief = make_brief("p01", action="Vharia with dark hair waits in the rain.")
        record = make_record("p01")
        data, _ = self.scan(root, brief, record)
        self.assertIn("hair", self.faults(data))
        self.assertIn("fault_checks.hair", data["flagged"][0]["missing"])

    def test_light_true_mismatch_is_flagged(self):
        root = self.make_repo()
        brief = make_brief(
            "p01", light="one caged bulb, the corridor end deep in shadow"
        )
        record = make_record(
            "p01", camera="The deck sits under one warm lamp."
        )
        data, _ = self.scan(root, brief, record)
        self.assertIn("light", self.faults(data))

    def test_light_matching_pair_passes(self):
        root = self.make_repo()
        brief = make_brief(
            "p01", light="one caged bulb, the corridor end deep in shadow"
        )
        record = make_record(
            "p01", camera="The deck sits under one caged bulb."
        )
        data, _ = self.scan(root, brief, record)
        self.assertNotIn("light", self.faults(data))

    def test_blood_claim_without_assertion_is_flagged(self):
        root = self.make_repo()
        brief = make_brief("p01", action="Blood shines on the stone floor.")
        record = make_record("p01", anatomy="One hand rests on the stone.")
        data, _ = self.scan(root, brief, record)
        self.assertIn("blood", self.faults(data))

    def test_lid_pattern_true_mismatch_is_flagged(self):
        root = self.make_repo()
        brief = make_brief(
            "p01", action="The iron well lid shows a barred horn pattern."
        )
        record = make_record(
            "p01",
            camera="The iron well lid shows radial bars at the frame edge.",
        )
        data, _ = self.scan(root, brief, record)
        self.assertIn("lid_pattern", self.faults(data))

    def test_lid_pattern_matching_pair_passes(self):
        root = self.make_repo()
        brief = make_brief(
            "p01", action="The iron well lid shows a barred horn pattern."
        )
        record = make_record(
            "p01",
            camera=(
                "The iron well lid shows a raised curved horn-shaped relief, "
                "not radial bars."
            ),
        )
        data, _ = self.scan(root, brief, record)
        self.assertNotIn("lid_pattern", self.faults(data))

    def test_arm_hand_pose_claim_without_assertion_is_flagged(self):
        root = self.make_repo()
        brief = make_brief("p01", body_signal="left fist closed at her side")
        record = make_record("p01")
        data, _ = self.scan(root, brief, record, [make_pose("p01", [])])
        self.assertIn("arm_hand_pose", self.faults(data))

    def test_strap_claim_without_assertion_is_flagged(self):
        root = self.make_repo()
        brief = make_brief("p01", action="A padded strap hangs loose in the rain.")
        record = make_record("p01", camera="A strap hangs in the rain.")
        data, _ = self.scan(root, brief, record)
        self.assertIn("strap", self.faults(data))

    def test_age_claim_without_assertion_is_flagged(self):
        root = self.make_repo()
        brief = make_brief("p01", action="A 29-year-old man kneels on the stone.")
        record = make_record("p01", proportions="Body scale is true.")
        data, _ = self.scan(root, brief, record)
        self.assertIn("age", self.faults(data))

    def test_pose_mismatch_fixture_is_flagged(self):
        root = self.make_repo()
        brief = make_brief(
            "p01",
            body_signal=(
                "forearm flat on wet stone, hand open, tendons rising "
                "as the light leaves"
            ),
        )
        record = make_record(
            "p01",
            anatomy=(
                "Vacua's left forearm lies flat on the wet stone, hand "
                "open palm up, fingers relaxed, tendons rising."
            ),
        )
        pose = make_pose(
            "p01",
            [
                {
                    "who": "Vacua",
                    "posture": "kneel",
                    "support": "one knee on wet stone",
                    "joints": {},
                    "hands": {
                        "right": "palm flat on wet stone",
                        "left": "forearm flat on wet stone, hand open",
                    },
                    "contact": ["left forearm on wet stone"],
                    "gaze": "down",
                }
            ],
        )
        data, _ = self.scan(root, brief, record, [pose])
        self.assertIn("arm_hand_pose", self.faults(data))

    def test_age_mismatch_fixture_is_flagged(self):
        root = self.make_repo()
        brief = make_brief("p01")
        record = make_record(
            "p01",
            camera=(
                "Vharia, a gaunt woman in her forties with wet dark hair "
                "pulled back, faces Helena in the rain."
            ),
        )
        data, _ = self.scan(root, brief, record)
        self.assertIn("age", self.faults(data))

    def test_good_record_asserting_all_facts_passes(self):
        root = self.make_repo()
        brief = make_brief(
            "p01",
            action=(
                "A 29-year-old man with dark hair kneels in blood pooling on "
                "stone by the iron well lid, a padded strap across his back."
            ),
            body_signal="left fist closed at his side",
            weather="deep night rain",
        )
        record = make_record(
            "p01",
            fault_checks={
                "hair": "dark hair",
                "light": "one lamp in deep night",
                "blood": "spreading pool on the stone",
                "lid_pattern": "raised horn-shaped relief on the lid",
                "arm_hand_pose": "left fist closed at his side",
                "strap": "padded strap across his back",
                "age": "reads 29",
            },
        )
        pose = make_pose(
            "p01",
            [
                {
                    "who": "Vacua",
                    "posture": "kneel",
                    "support": "one knee on stone",
                    "joints": {},
                    "hands": {"right": "at his side", "left": "fist at his side"},
                    "contact": ["knee on stone"],
                    "gaze": "down",
                }
            ],
        )
        data, _ = self.scan(root, brief, record, [pose])
        self.assertEqual(data["flagged"], [])
        self.assertEqual(data["unparsed"], [])
        self.assertTrue(all(value == 0 for value in data["totals"].values()))
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_unreadable_record_is_reported_not_failed(self):
        root = self.make_repo()
        self.write_issue(
            root,
            "issue-01",
            [make_brief("p01")],
            [make_record("p01")],
            [make_pose("p01")],
        )
        (root / "docs" / "art-review" / "issue-02.json").write_text(
            "{not valid json", encoding="utf-8"
        )
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads((root / JSON_REL).read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(data["unparsed"]), 1)
        self.assertTrue(
            any("issue-02" in item["reason"] for item in data["unparsed"])
        )
        md = (root / MD_REL).read_text(encoding="utf-8")
        self.assertIn("issue-02", md)
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("Reported (not failed)", checked.stdout)

    def test_check_fails_when_record_claims_fault_without_asserting(self):
        root = self.make_repo()
        brief = make_brief("p01", action="Vharia with dark hair waits.")
        record = make_record("p01", fault_checks={"hair": "grey hair"})
        self.scan(root, brief, record)
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("Error:", checked.stdout)
        self.assertIn("hair", checked.stdout)

    def test_check_passes_when_report_only_flags_missing_fields(self):
        root = self.make_repo()
        brief = make_brief(
            "p01", light="one caged bulb, the corridor end deep in shadow"
        )
        record = make_record(
            "p01", camera="The deck sits under one warm lamp."
        )
        data, _ = self.scan(root, brief, record)
        self.assertIn("light", self.faults(data))
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_counts_per_issue_and_markdown_lines(self):
        root = self.make_repo()
        self.write_issue(
            root,
            "issue-01",
            [
                make_brief(
                    "p01",
                    light="one caged bulb, the corridor end deep in shadow",
                ),
                make_brief("p02", action="Blood shines on the stone."),
            ],
            [
                make_record(
                    "p01", camera="The deck sits under one warm lamp."
                ),
                make_record("p02"),
            ],
            [make_pose("p01"), make_pose("p02")],
        )
        self.write_issue(
            root,
            "issue-02",
            [make_brief("p01", action="A padded strap hangs loose.")],
            [make_record("p01")],
            [make_pose("p01")],
        )
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads((root / JSON_REL).read_text(encoding="utf-8"))
        rows = {row["issue"]: row for row in data["issues"]}
        self.assertEqual(rows["issue-01"]["drawn"], 2)
        self.assertEqual(rows["issue-01"]["counts"]["light"], 1)
        self.assertEqual(rows["issue-01"]["counts"]["blood"], 1)
        self.assertEqual(rows["issue-02"]["counts"]["strap"], 1)
        self.assertEqual(data["totals"]["light"], 1)
        self.assertEqual(data["totals"]["blood"], 1)
        self.assertEqual(data["totals"]["strap"], 1)
        md = (root / MD_REL).read_text(encoding="utf-8")
        self.assertIn("| issue-01 | 2 | 2 |", md)
        self.assertIn("- issue-01 p01 - light:", md)
        self.assertIn("- issue-02 p01 - strap:", md)

    def test_help_exits_zero(self):
        root = self.make_repo()
        result = self.run_tool(root, "--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Usage:", result.stdout)

    def test_unknown_argument_fails_plainly(self):
        root = self.make_repo()
        result = self.run_tool(root, "--bogus")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error:", result.stdout)


if __name__ == "__main__":
    unittest.main()
