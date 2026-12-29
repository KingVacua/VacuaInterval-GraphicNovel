"""Tests for scripts/art_repair_queue.py, the art repair queue builder."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "art_repair_queue.py"
SCAN_REL = Path("docs") / "art-review" / "art-fault-scan.json"
JSON_REL = Path("docs") / "art-review" / "art-repair-queue.json"
MD_REL = Path("docs") / "art-review" / "art-repair-queue.md"
DECISIONS_REL = Path("docs") / "art-review" / "art-decisions.md"


def make_scan(flagged):
    return {
        "generated_by": "scripts/art_record_fault_scan.py",
        "fault_types": [
            "hair",
            "light",
            "blood",
            "lid_pattern",
            "arm_hand_pose",
            "strap",
            "age",
        ],
        "issues": [],
        "totals": {},
        "flagged": flagged,
        "unparsed": [],
    }


class TestArtRepairQueue(unittest.TestCase):
    def make_repo(self, flagged=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        review_dir = root / "docs" / "art-review"
        review_dir.mkdir(parents=True)
        (root / "poses").mkdir()
        if flagged is None:
            flagged = [
                {
                    "issue": "issue-01",
                    "panel": "p01",
                    "fault": "light",
                    "brief_claim": "night",
                    "missing": "fault_checks.light or time of day in camera_notes",
                },
                {
                    "issue": "issue-01",
                    "panel": "p02",
                    "fault": "hair",
                    "brief_claim": "hair",
                    "missing": "fault_checks.hair or hair colour in camera_notes",
                },
                {
                    "issue": "issue-01",
                    "panel": "p03",
                    "fault": "arm_hand_pose",
                    "brief_claim": "forearm",
                    "missing": "pose record figures[].hands matching the pose",
                },
                {
                    "issue": "issue-01",
                    "panel": "p03",
                    "fault": "age",
                    "brief_claim": "record prose: forties",
                    "missing": "fault_checks.age or stated age",
                },
            ]
        (root / SCAN_REL).write_text(
            json.dumps(make_scan(flagged), indent=2), encoding="utf-8"
        )
        review = {
            "issue": "issue-01",
            "records": [
                {
                    "panel": "p01",
                    "camera_notes": "The deck sits under one lamp.",
                    "proportions_notes": "Body scale is true.",
                    "anatomy_notes": "Anatomy is true.",
                },
                {
                    "panel": "p02",
                    "camera_notes": "Helena waits in the rain.",
                    "proportions_notes": "Helena has dark hair.",
                    "anatomy_notes": "Anatomy is true.",
                },
                {
                    "panel": "p03",
                    "camera_notes": "Vharia in her forties waits.",
                    "proportions_notes": "Body scale is true.",
                    "anatomy_notes": "Hand open palm up.",
                },
            ],
        }
        (root / "docs" / "art-review" / "issue-01.json").write_text(
            json.dumps(review, indent=1), encoding="utf-8"
        )
        pose = {
            "issue": "issue-01",
            "records": [
                {
                    "panel": "p03",
                    "figures": [
                        {
                            "who": "Vacua",
                            "hands": {"left": "hand open"},
                        }
                    ],
                }
            ],
        }
        (root / "poses" / "issue-01.json").write_text(
            json.dumps(pose, indent=1), encoding="utf-8"
        )
        return root

    @staticmethod
    def run_tool(root, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_write_builds_grouped_queue_and_check_passes(self):
        root = self.make_repo()
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((root / JSON_REL).is_file())
        self.assertTrue((root / MD_REL).is_file())
        self.assertTrue((root / DECISIONS_REL).is_file())
        data = json.loads((root / JSON_REL).read_text(encoding="utf-8"))
        self.assertEqual(data["source"], SCAN_REL.as_posix())
        self.assertEqual(data["totals"]["light"], 1)
        self.assertEqual(data["totals"]["hair"], 1)
        self.assertEqual(data["totals"]["arm_hand_pose"], 1)
        self.assertEqual(data["totals"]["age"], 1)
        groups = {group["fault"]: group for group in data["groups"]}
        self.assertEqual(groups["light"]["count"], 1)
        self.assertEqual(groups["age"]["count"], 1)
        self.assertEqual(groups["age"]["rows"][0]["panel"], "p03")
        self.assertEqual(groups["light"]["rows"][0]["issue"], "issue-01")
        row = groups["light"]["rows"][0]
        for key in (
            "issue",
            "panel",
            "fault",
            "brief_claim",
            "record_field",
            "record_value",
            "smallest_fix",
        ):
            self.assertIn(key, row)
            self.assertTrue(row[key])
        self.assertEqual(row["record_field"], "camera_notes")
        self.assertIn("The deck sits under one lamp.", row["record_value"])
        pose_row = groups["arm_hand_pose"]["rows"][0]
        self.assertIn("poses figures[].hands", pose_row["record_field"])
        self.assertIn("hand open", pose_row["record_value"])
        self.assertIn("Redraw", pose_row["smallest_fix"])
        age_row = groups["age"]["rows"][0]
        self.assertIn("Redraw", age_row["smallest_fix"])
        md = (root / MD_REL).read_text(encoding="utf-8")
        self.assertIn("## light (1)", md)
        self.assertIn("## hair (1)", md)
        self.assertIn("## arm_hand_pose (1)", md)
        self.assertIn("## age (1)", md)
        self.assertIn("| issue-01 | p01 | light |", md)
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("OK:", checked.stdout)

    def test_decisions_page_is_ordered_and_has_costs(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        md = (root / DECISIONS_REL).read_text(encoding="utf-8")
        rows = [
            line for line in md.splitlines()
            if line.startswith("| issue-")
        ]
        self.assertEqual(len(rows), 4)
        self.assertTrue(rows[0].startswith("| issue-01 | p01 |"))
        self.assertTrue(rows[1].startswith("| issue-01 | p02 |"))
        self.assertTrue(rows[2].startswith("| issue-01 | p03 |"))
        self.assertTrue(rows[3].startswith("| issue-01 | p03 |"))
        for row in rows:
            self.assertIn("Correct the record, or redraw the panel?", row)
            self.assertIn("Cost if you correct the record", md)
            self.assertIn("Small: change the text record", row)
            self.assertIn("Large: draw the panel again", row)

    def test_check_fails_when_decision_page_is_stale_against_queue(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        path = root / DECISIONS_REL
        path.write_text(
            path.read_text(encoding="utf-8") + "\nold line\n",
            encoding="utf-8",
        )
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("decision page is stale against the queue", checked.stdout)

    def test_check_fails_when_decision_page_is_missing(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        (root / DECISIONS_REL).unlink()
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("decision page is stale against the queue", checked.stdout)

    def test_check_fails_when_queue_is_stale_against_scan(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        scan = json.loads((root / SCAN_REL).read_text(encoding="utf-8"))
        scan["flagged"].append(
            {
                "issue": "issue-01",
                "panel": "p01",
                "fault": "blood",
                "brief_claim": "blood",
                "missing": "fault_checks.blood or blood amount",
            }
        )
        (root / SCAN_REL).write_text(
            json.dumps(scan, indent=2), encoding="utf-8"
        )
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("stale", checked.stdout)
        self.assertIn("Error:", checked.stdout)

    def test_check_fails_when_queue_files_are_missing(self):
        root = self.make_repo()
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("stale", checked.stdout)

    def test_fault_checks_value_is_shown_when_present(self):
        root = self.make_repo()
        review_path = root / "docs" / "art-review" / "issue-01.json"
        review = json.loads(review_path.read_text(encoding="utf-8"))
        review["records"][0]["fault_checks"] = {"light": "one lamp"}
        review_path.write_text(json.dumps(review, indent=1), encoding="utf-8")
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        data = json.loads((root / JSON_REL).read_text(encoding="utf-8"))
        groups = {group["fault"]: group for group in data["groups"]}
        row = groups["light"]["rows"][0]
        self.assertEqual(row["record_field"], "fault_checks.light")
        self.assertEqual(row["record_value"], "one lamp")

    def test_missing_scan_is_reported_plainly(self):
        root = self.make_repo()
        (root / SCAN_REL).unlink()
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error:", result.stdout)
        self.assertIn("art-fault-scan.json", result.stdout)

    def test_help_and_unknown_argument(self):
        root = self.make_repo()
        helped = self.run_tool(root, "--help")
        self.assertEqual(helped.returncode, 0, helped.stdout + helped.stderr)
        self.assertIn("Usage:", helped.stdout)
        bad = self.run_tool(root, "--bogus")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("Error:", bad.stdout)


if __name__ == "__main__":
    unittest.main()
