"""Tests for scripts/art_answer_sheet.py, the numbered answer sheet."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "art_answer_sheet.py"
REPORT_TOOL = REPO / "scripts" / "art_decisions_report.py"
QUEUE_REL = Path("docs") / "art-review" / "art-repair-queue.json"
CHARACTER_REL = Path("docs") / "art-review" / "art-character-check.json"
ANSWERS_REL = Path("docs") / "art-review" / "art-decisions-answers.json"
SHEET_REL = Path("docs") / "art-review" / "art-decisions-numbered.md"
NUMBERS_REL = Path("docs") / "art-review" / "art-decision-numbers.json"


def make_queue():
    rows = {
        "hair": [],
        "light": [
            {
                "issue": "issue-01",
                "panel": "p04",
                "fault": "light",
                "brief_claim": "one lamp",
                "record_value": "dusk light",
            }
        ],
        "blood": [],
        "lid_pattern": [],
        "arm_hand_pose": [
            {
                "issue": "issue-01",
                "panel": "p01",
                "fault": "arm_hand_pose",
                "brief_claim": "palm up",
                "record_value": "hand open",
            },
            {
                "issue": "issue-01",
                "panel": "p03",
                "fault": "arm_hand_pose",
                "brief_claim": "fist",
                "record_value": "hand flat",
            },
        ],
        "strap": [],
        "age": [
            {
                "issue": "issue-01",
                "panel": "p03",
                "fault": "age",
                "brief_claim": "forties",
                "record_value": "reads 60",
            }
        ],
    }
    return {
        "generated_by": "scripts/art_repair_queue.py",
        "fault_types": list(rows),
        "totals": {fault: len(items) for fault, items in rows.items()},
        "groups": [
            {"fault": fault, "count": len(items), "rows": items}
            for fault, items in rows.items()
        ],
        "unparsed": [],
    }


def make_character_data():
    return {
        "generated_by": "scripts/art_character_check.py",
        "characters": [
            {
                "character": "Vacua",
                "name": "Vacua",
                "sheet": "canon/CHR-001.md",
                "sheet_values": {"hair": "shaved head"},
                "rows": [
                    {
                        "issue": "issue-03",
                        "panel": "p25",
                        "field": "hair",
                        "sheet_value": "shaved head",
                        "panel_value": "short dark hair",
                        "status": "mismatch",
                    },
                    {
                        "issue": "issue-03",
                        "panel": "p26",
                        "field": "hair",
                        "sheet_value": "shaved head",
                        "panel_value": "short dark hair",
                        "status": "mismatch",
                    },
                ],
            }
        ],
        "totals": {"characters": 1, "rows": 2, "flagged": 2},
        "flagged": [],
    }


class TestArtAnswerSheet(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory(prefix="art-sheet-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        folder = root / "docs" / "art-review"
        folder.mkdir(parents=True)
        (root / QUEUE_REL).write_text(
            json.dumps(make_queue(), indent=2) + "\n", encoding="utf-8"
        )
        (root / CHARACTER_REL).write_text(
            json.dumps(make_character_data(), indent=2) + "\n",
            encoding="utf-8",
        )
        (root / ANSWERS_REL).write_text(
            json.dumps({"answers": []}, indent=2) + "\n", encoding="utf-8"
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

    @staticmethod
    def run_report(root, *args):
        return subprocess.run(
            [sys.executable, str(REPORT_TOOL), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def write_answers_text(self, root, text, name="answers.txt"):
        (root / name).write_text(text, encoding="utf-8")
        return name

    def load_answers(self, root):
        return json.loads((root / ANSWERS_REL).read_text(encoding="utf-8"))

    def assert_refusal(self, result, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertNotIn("Traceback", text)
        self.assertTrue(result.stdout.strip().startswith("Error:"), text)
        for needle in needles:
            self.assertIn(needle, text)

    def test_write_numbers_every_row_and_keeps_numbers_stable(self):
        root = self.make_repo()
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("6 numbered rows", result.stdout)
        self.assertTrue((root / SHEET_REL).is_file())
        self.assertTrue((root / NUMBERS_REL).is_file())
        text = (root / SHEET_REL).read_text(encoding="utf-8")
        self.assertIn("Totals: 6 numbered rows.", text)
        row_lines = [
            line for line in text.splitlines() if line.startswith("| ")
            and line[2:3].isdigit()
        ]
        self.assertEqual(len(row_lines), 6)
        for number, line in enumerate(row_lines, start=1):
            self.assertTrue(line.startswith(f"| {number} |"), line)
            self.assertIn("Correct the record, or redraw the panel?", line)
            self.assertIn("correct_record or redraw", line)
        self.assertIn("| 1 | issue-01 | p01 | Scene: hand pose |", row_lines[0])
        self.assertIn("palm up", row_lines[0])
        self.assertIn("hand open", row_lines[0])
        self.assertIn("| 2 | issue-01 | p03 | Scene: age |", row_lines[1])
        self.assertIn("forties", row_lines[1])
        self.assertIn("reads 60", row_lines[1])
        self.assertIn("| 3 | issue-01 | p03 | Scene: hand pose |", row_lines[2])
        self.assertIn("| 5 | issue-03 | p25 |", row_lines[4])
        self.assertIn("Character: Vacua hair", row_lines[4])
        self.assertIn("shaved head", row_lines[4])
        self.assertIn("short dark hair", row_lines[4])
        numbers_before = (root / NUMBERS_REL).read_text(encoding="utf-8")
        sheet_before = (root / SHEET_REL).read_text(encoding="utf-8")
        again = self.run_tool(root, "--write")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(
            numbers_before, (root / NUMBERS_REL).read_text(encoding="utf-8")
        )
        self.assertEqual(
            sheet_before, (root / SHEET_REL).read_text(encoding="utf-8")
        )
        check = self.run_tool(root, "--check")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn(
            "OK: numbered answer sheet is current: 6 rows numbered, "
            "0 answered, 6 open",
            check.stdout,
        )

    def test_full_round_trip_to_report(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        name = self.write_answers_text(
            root,
            "# short reply\n1 redraw\n\n4 correct_record\n5 skip\n",
        )
        result = self.run_tool(root, "--from-answers", name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("2 answered, 4 open", result.stdout)
        answers = self.load_answers(root)["answers"]
        self.assertEqual(len(answers), 2)
        self.assertEqual(answers[0]["number"], 1)
        self.assertEqual(answers[0]["issue"], "issue-01")
        self.assertEqual(answers[0]["fault"], "arm_hand_pose")
        self.assertEqual(answers[0]["panels"], ["p01"])
        self.assertEqual(answers[0]["choice"], "redraw")
        self.assertEqual(answers[1]["number"], 4)
        self.assertEqual(answers[1]["fault"], "light")
        self.assertEqual(answers[1]["choice"], "correct_record")
        report = self.run_report(root)
        self.assertEqual(report.returncode, 0, report.stdout + report.stderr)
        self.assertIn("Art decisions: 6 rows, 2 answered, 4 open", report.stdout)
        self.assertIn("issue-01 p01 arm_hand_pose: redraw", report.stdout)
        self.assertIn("issue-01 p04 light: correct_record", report.stdout)
        self.assertIn("issue-01 p03 age [scene]", report.stdout)
        self.assertIn("issue-03 p25 Vacua hair [character]", report.stdout)
        checked = self.run_report(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("2 answered, 4 open", checked.stdout)
        sheet_check = self.run_tool(root, "--check")
        self.assertEqual(sheet_check.returncode, 0, sheet_check.stdout)
        self.assertIn("2 answered, 4 open", sheet_check.stdout)

    def test_existing_answer_needs_replace(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        first = self.write_answers_text(root, "1 redraw\n", "first.txt")
        self.assertEqual(
            self.run_tool(root, "--from-answers", first).returncode, 0
        )
        second = self.write_answers_text(root, "1 correct_record\n", "second.txt")
        refused = self.run_tool(root, "--from-answers", second)
        self.assert_refusal(
            refused, "line 1", "issue-01 p01 arm_hand_pose", "already has"
        )
        self.assertEqual(
            self.load_answers(root)["answers"][0]["choice"], "redraw"
        )
        replaced = self.run_tool(
            root, "--from-answers", second, "--replace"
        )
        self.assertEqual(replaced.returncode, 0, replaced.stdout + replaced.stderr)
        answers = self.load_answers(root)["answers"]
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0]["choice"], "correct_record")

    def test_retired_number_is_refused_and_never_reused(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        queue = json.loads((root / QUEUE_REL).read_text(encoding="utf-8"))
        for group in queue["groups"]:
            if group["fault"] == "light":
                group["rows"] = []
                group["count"] = 0
        (root / QUEUE_REL).write_text(
            json.dumps(queue, indent=2) + "\n", encoding="utf-8"
        )
        rebuilt = self.run_tool(root, "--write")
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stdout + rebuilt.stderr)
        self.assertIn("1 retired numbers", rebuilt.stdout)
        sheet = (root / SHEET_REL).read_text(encoding="utf-8")
        self.assertNotIn("| 4 |", sheet)
        numbers = json.loads((root / NUMBERS_REL).read_text(encoding="utf-8"))
        self.assertEqual(numbers["retired"], [4])
        for group in queue["groups"]:
            if group["fault"] == "light":
                group["rows"] = [
                    {
                        "issue": "issue-02",
                        "panel": "p20",
                        "fault": "light",
                        "brief_claim": "night",
                        "record_value": "daylight",
                    }
                ]
                group["count"] = 1
        (root / QUEUE_REL).write_text(
            json.dumps(queue, indent=2) + "\n", encoding="utf-8"
        )
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        numbers = json.loads((root / NUMBERS_REL).read_text(encoding="utf-8"))
        new_number = numbers["rows"][
            "scene_fault|issue-02|p20|light"
        ]
        self.assertEqual(new_number, 7)
        self.assertNotIn(new_number, numbers["retired"])
        name = self.write_answers_text(root, "4 redraw\n")
        refused = self.run_tool(root, "--from-answers", name)
        self.assert_refusal(
            refused, "line 1", "number 4", "retired", "no longer exists"
        )
        self.assertEqual(self.load_answers(root)["answers"], [])

    def test_duplicate_number_is_refused(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        name = self.write_answers_text(
            root, "1 redraw\n1 correct_record\n"
        )
        refused = self.run_tool(root, "--from-answers", name)
        self.assert_refusal(
            refused, "line 2", "number 1", "more than once", "line 1"
        )
        self.assertEqual(self.load_answers(root)["answers"], [])

    def test_bad_choice_and_unknown_number_are_refused(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        bad = self.write_answers_text(root, "1 maybe\n", "bad.txt")
        refused = self.run_tool(root, "--from-answers", bad)
        self.assert_refusal(
            refused,
            "line 1",
            "choice must be correct_record, redraw or skip",
            "maybe",
        )
        unknown = self.write_answers_text(root, "99 redraw\n", "unknown.txt")
        refused = self.run_tool(root, "--from-answers", unknown)
        self.assert_refusal(
            refused, "line 1", "number 99", "not on the numbered sheet"
        )
        junk = self.write_answers_text(root, "ten redraw\n", "junk.txt")
        refused = self.run_tool(root, "--from-answers", junk)
        self.assert_refusal(refused, "line 1", "not a row number")
        self.assertEqual(self.load_answers(root)["answers"], [])

    def test_stale_sheet_and_missing_number_fail_check(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        path = root / SHEET_REL
        path.write_text(
            path.read_text(encoding="utf-8") + "\nold line\n",
            encoding="utf-8",
        )
        stale = self.run_tool(root, "--check")
        self.assert_refusal(stale, "numbered answer sheet is stale")
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        queue = json.loads((root / QUEUE_REL).read_text(encoding="utf-8"))
        for group in queue["groups"]:
            if group["fault"] == "light":
                group["rows"].append(
                    {
                        "issue": "issue-02",
                        "panel": "p20",
                        "fault": "light",
                        "brief_claim": "night",
                        "record_value": "daylight",
                    }
                )
        (root / QUEUE_REL).write_text(
            json.dumps(queue, indent=2) + "\n", encoding="utf-8"
        )
        missing = self.run_tool(root, "--check")
        self.assert_refusal(
            missing, "live row issue-02 p20 light has no number"
        )

    def test_answers_file_with_number_not_live_fails_check(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        (root / ANSWERS_REL).write_text(
            json.dumps(
                {
                    "answers": [
                        {
                            "number": 99,
                            "issue": "issue-01",
                            "fault": "light",
                            "panels": ["p04"],
                            "choice": "redraw",
                        }
                    ]
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        checked = self.run_tool(root, "--check")
        self.assert_refusal(
            checked, "answers[0]", "number 99", "not a live row number"
        )

    def test_help_and_bad_arguments(self):
        root = self.make_repo()
        helped = self.run_tool(root, "--help")
        self.assertEqual(helped.returncode, 0, helped.stdout + helped.stderr)
        self.assertIn("Usage: python scripts/art_answer_sheet.py", helped.stdout)
        bad = self.run_tool(root, "--bogus")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("Error:", bad.stdout)
        neither = self.run_tool(root)
        self.assertEqual(neither.returncode, 1, neither.stdout + neither.stderr)
        self.assertIn("Error:", neither.stdout)
        both = self.run_tool(root, "--write", "--check")
        self.assertEqual(both.returncode, 1, both.stdout + both.stderr)
        self.assertIn("Error:", both.stdout)
        no_path = self.run_tool(root, "--from-answers")
        self.assertEqual(no_path.returncode, 1, no_path.stdout + no_path.stderr)
        self.assertIn("Error:", no_path.stdout)


if __name__ == "__main__":
    unittest.main()
