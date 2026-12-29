"""Tests for scripts/art_decisions_report.py, the answers report."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "art_decisions_report.py"
QUEUE_REL = Path("docs") / "art-review" / "art-repair-queue.json"
CHARACTER_REL = Path("docs") / "art-review" / "art-character-check.json"
ANSWERS_REL = Path("docs") / "art-review" / "art-decisions-answers.json"


def make_queue():
    rows = {
        "hair": [
            {"issue": "issue-02", "panel": "p20", "fault": "hair"},
        ],
        "light": [
            {"issue": "issue-01", "panel": "p04", "fault": "light"},
            {"issue": "issue-02", "panel": "p10", "fault": "light"},
        ],
        "blood": [],
        "lid_pattern": [
            {"issue": "issue-02", "panel": "p18", "fault": "lid_pattern"},
        ],
        "arm_hand_pose": [
            {"issue": "issue-01", "panel": "p01", "fault": "arm_hand_pose"},
            {"issue": "issue-01", "panel": "p03", "fault": "arm_hand_pose"},
        ],
        "strap": [],
        "age": [
            {"issue": "issue-01", "panel": "p03", "fault": "age"},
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
                "counts": {"flagged": 3, "unstated": 0, "matched": 0},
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
                    {
                        "issue": "issue-03",
                        "panel": "p27",
                        "field": "hair",
                        "sheet_value": "shaved head",
                        "panel_value": "short dark hair",
                        "status": "mismatch",
                    },
                ],
            },
            {
                "character": "Nephra Ity",
                "name": "Nephra",
                "sheet": "canon/CHR-002.md",
                "sheet_values": {"age": "looks 36 (actually 88)"},
                "counts": {"flagged": 1, "unstated": 0, "matched": 0},
                "rows": [
                    {
                        "issue": "issue-01",
                        "panel": "p23",
                        "field": "age",
                        "sheet_value": "looks 36 (actually 88)",
                        "panel_value": "older than 36",
                        "status": "mismatch",
                    }
                ],
            },
        ],
        "totals": {"characters": 2, "rows": 4, "flagged": 4},
        "flagged": [],
    }


class TestArtDecisionsReport(unittest.TestCase):
    def make_repo(self, rows=None, character_data=None):
        temp = tempfile.TemporaryDirectory(prefix="art-answers-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        folder = root / "docs" / "art-review"
        folder.mkdir(parents=True)
        queue = make_queue()
        if rows is not None:
            queue["groups"].append(
                {"fault": "hair", "count": len(rows), "rows": rows}
            )
            queue["totals"]["hair"] = len(rows)
        (root / QUEUE_REL).write_text(
            json.dumps(queue, indent=2) + "\n", encoding="utf-8"
        )
        if character_data is None:
            character_data = {"characters": []}
        (root / CHARACTER_REL).write_text(
            json.dumps(character_data, indent=2) + "\n", encoding="utf-8"
        )
        self.write_answers(root, {"answers": []})
        return root

    def write_answers(self, root, data):
        (root / ANSWERS_REL).write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8"
        )

    def run_tool(self, root, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_refusal(self, result, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertNotIn("Traceback", text)
        for needle in needles:
            self.assertIn(needle, text)

    def test_empty_answers_report_all_rows_open(self):
        root = self.make_repo()
        result = self.run_tool(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Art decisions: 7 rows, 0 answered, 7 open", result.stdout)
        self.assertIn("  issue-01 p01 arm_hand_pose", result.stdout)
        self.assertIn("  issue-02 p18 lid_pattern", result.stdout)
        self.assertIn(
            "  issue-01: 4 rows, 0 correct_record, 0 redraw, 4 open",
            result.stdout,
        )
        self.assertIn(
            "  issue-02: 3 rows, 0 correct_record, 0 redraw, 3 open",
            result.stdout,
        )

    def test_group_and_panel_answers_mark_rows_and_count_work(self):
        root = self.make_repo()
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "issue": "issue-01",
                        "fault": "arm_hand_pose",
                        "choice": "correct_record",
                    },
                    {
                        "issue": "issue-01",
                        "fault": "age",
                        "choice": "redraw",
                        "panels": ["p03"],
                    },
                    {
                        "issue": "issue-02",
                        "fault": "light",
                        "choice": "redraw",
                    },
                ]
            },
        )
        result = self.run_tool(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Art decisions: 7 rows, 4 answered, 3 open", result.stdout)
        self.assertIn(
            "  issue-01 p01 arm_hand_pose: correct_record", result.stdout
        )
        self.assertIn(
            "  issue-01 p03 arm_hand_pose: correct_record", result.stdout
        )
        self.assertIn("  issue-01 p03 age: redraw", result.stdout)
        self.assertIn("  issue-02 p10 light: redraw", result.stdout)
        self.assertIn("Open rows:", result.stdout)
        self.assertIn("  issue-01 p04 light", result.stdout)
        self.assertIn("  issue-02 p18 lid_pattern", result.stdout)
        self.assertNotIn("  issue-01 p03 age\n", result.stdout.split("Work")[0])
        self.assertIn(
            "  issue-01: 4 rows, 2 correct_record, 1 redraw, 1 open",
            result.stdout,
        )
        self.assertIn(
            "  issue-02: 3 rows, 0 correct_record, 1 redraw, 2 open",
            result.stdout,
        )
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn(
            "OK: art decisions answers are valid: 4 answered, 3 open",
            checked.stdout,
        )

    def test_report_groups_scene_and_character_rows_by_issue(self):
        root = self.make_repo(character_data=make_character_data())
        result = self.run_tool(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Art decisions: 11 rows, 0 answered, 11 open", result.stdout)
        self.assertIn("  issue-01:", result.stdout)
        self.assertIn("  issue-03:", result.stdout)
        issue_one = result.stdout.split("  issue-01:", 1)[1].split(
            "  issue-02:", 1
        )[0]
        self.assertIn("p01 arm_hand_pose [scene]", issue_one)
        self.assertIn("p23 Nephra Ity age [character]", issue_one)
        self.assertIn("older than 36", issue_one)
        issue_three = result.stdout.split("  issue-03:", 1)[1]
        self.assertIn("p25 Vacua hair [character]", issue_three)
        self.assertIn("shaved head", issue_three)
        self.assertIn(
            "  issue-03: 3 rows, 0 correct_record, 0 redraw, 3 open",
            result.stdout,
        )

    def test_character_answer_covers_whole_group(self):
        root = self.make_repo(character_data=make_character_data())
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "character": "Vacua",
                        "field": "hair",
                        "choice": "redraw",
                    }
                ]
            },
        )
        result = self.run_tool(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Art decisions: 11 rows, 3 answered, 8 open", result.stdout)
        self.assertIn("  issue-03 p25 Vacua hair: redraw", result.stdout)
        self.assertIn("  issue-03 p26 Vacua hair: redraw", result.stdout)
        self.assertIn("  issue-03 p27 Vacua hair: redraw", result.stdout)
        self.assertNotIn("  issue-03 p25 Vacua hair [character]", result.stdout)
        self.assertIn("  issue-01 p23 Nephra Ity age [character]", result.stdout)
        self.assertIn(
            "  issue-03: 3 rows, 0 correct_record, 3 redraw, 0 open",
            result.stdout,
        )
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn(
            "OK: art decisions answers are valid: 3 answered, 8 open",
            checked.stdout,
        )

    def test_character_answer_with_short_name_and_panel_filter(self):
        root = self.make_repo(character_data=make_character_data())
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "character": "Nephra",
                        "field": "age",
                        "choice": "correct_record",
                        "panels": ["p23"],
                    },
                    {
                        "character": "Vacua",
                        "field": "hair",
                        "choice": "redraw",
                        "panels": ["p25"],
                    },
                ]
            },
        )
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn(
            "OK: art decisions answers are valid: 2 answered, 9 open",
            checked.stdout,
        )

    def test_check_fails_when_character_field_is_bad(self):
        root = self.make_repo(character_data=make_character_data())
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "character": "Vacua",
                        "field": "eyes",
                        "choice": "redraw",
                    }
                ]
            },
        )
        result = self.run_tool(root, "--check")
        self.assert_refusal(
            result,
            "Error:",
            "field 'eyes'",
            "not in the queue",
            "Vacua",
        )

    def test_check_fails_when_character_panel_is_not_in_queue(self):
        root = self.make_repo(character_data=make_character_data())
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "character": "Vacua",
                        "field": "hair",
                        "choice": "redraw",
                        "panels": ["p99"],
                    }
                ]
            },
        )
        result = self.run_tool(root, "--check")
        self.assert_refusal(
            result,
            "Error:",
            "panel 'p99'",
            "not in the queue",
            "Vacua hair",
        )

    def test_check_fails_when_panel_is_not_in_queue(self):
        root = self.make_repo()
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "issue": "issue-01",
                        "fault": "light",
                        "choice": "redraw",
                        "panels": ["p99"],
                    }
                ]
            },
        )
        result = self.run_tool(root, "--check")
        self.assert_refusal(
            result, "Error:", "panel 'p99'", "not in the queue", "issue-01 light"
        )

    def test_check_fails_when_fault_is_not_in_queue(self):
        root = self.make_repo()
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "issue": "issue-02",
                        "fault": "strap",
                        "choice": "redraw",
                    }
                ]
            },
        )
        result = self.run_tool(root, "--check")
        self.assert_refusal(
            result, "Error:", "fault 'strap'", "not in the queue", "issue-02"
        )

    def test_check_fails_when_issue_is_not_in_queue(self):
        root = self.make_repo()
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "issue": "issue-09",
                        "fault": "light",
                        "choice": "redraw",
                    }
                ]
            },
        )
        result = self.run_tool(root, "--check")
        self.assert_refusal(result, "Error:", "issue 'issue-09'", "not in the queue")

    def test_check_fails_on_bad_choice_and_repeated_row(self):
        root = self.make_repo()
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "issue": "issue-02",
                        "fault": "light",
                        "choice": "later",
                    }
                ]
            },
        )
        result = self.run_tool(root, "--check")
        self.assert_refusal(
            result, "Error:", "choice must be correct_record or redraw"
        )
        self.write_answers(
            root,
            {
                "answers": [
                    {
                        "issue": "issue-02",
                        "fault": "light",
                        "choice": "redraw",
                    },
                    {
                        "issue": "issue-02",
                        "fault": "light",
                        "choice": "correct_record",
                        "panels": ["p10"],
                    },
                ]
            },
        )
        result = self.run_tool(root, "--check")
        self.assert_refusal(
            result, "Error:", "issue-02 p10 light", "more than once"
        )

    def test_missing_answers_or_queue_or_character_fails_plainly(self):
        root = self.make_repo()
        (root / ANSWERS_REL).unlink()
        result = self.run_tool(root, "--check")
        self.assert_refusal(result, "Error:", "file is missing")
        root = self.make_repo()
        (root / QUEUE_REL).unlink()
        result = self.run_tool(root, "--check")
        self.assert_refusal(result, "Error:", "file is missing")
        root = self.make_repo()
        (root / CHARACTER_REL).unlink()
        result = self.run_tool(root, "--check")
        self.assert_refusal(result, "Error:", "file is missing")

    def test_help_and_unknown_argument(self):
        root = self.make_repo()
        result = self.run_tool(root, "--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Usage: python scripts/art_decisions_report.py", result.stdout)
        result = self.run_tool(root, "--bogus")
        self.assert_refusal(result, "Error:", "unknown argument")


if __name__ == "__main__":
    unittest.main()
