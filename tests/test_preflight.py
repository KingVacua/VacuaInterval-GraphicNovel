"""Tests for scripts/preflight.py, the print preflight report."""

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "preflight.py"
SCRIPT = REPO / "scripts" / "preflight.py"

spec = importlib.util.spec_from_file_location("preflight_under_test", SCRIPT)
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)

TRIM = (168.275, 258.7498)
PAGE = (174.625, 265.0998)
BLEED = 3.175
SAFE = 3.005


def good_page():
    panel_box = {"x": 6.3, "y": 6.3, "w": 52.6, "h": 125.2}
    return {
        "issue": "issue-01",
        "page": 1,
        "trim_mm": list(TRIM),
        "page_size_mm": list(PAGE),
        "bleed_mm": BLEED,
        "required_pixels": [1988, 3057],
        "with_bleed_pixels": [2063, 3132],
        "page_box": {"x": 0.0, "y": 0.0, "w": PAGE[0], "h": PAGE[1]},
        "trim_box": {
            "x": BLEED,
            "y": BLEED,
            "w": TRIM[0],
            "h": TRIM[1],
        },
        "safe_margin_mm": SAFE,
        "panels": [
            {
                "panel": 1,
                "panel_id": "p01",
                "shape": "half width",
                "panel_box": dict(panel_box),
                "art_box": {
                    "x": 7.0,
                    "y": 7.0,
                    "w": 51.0,
                    "h": 123.0,
                },
                "lettering_box": dict(panel_box),
                "lines_needed": 2,
                "lines_allowed": 8,
                "overflow_mm": 0.0,
            }
        ],
        "art_statuses": {"p01": "present"},
    }


def make_script(pages):
    lines = [
        "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT",
        "",
        "Status: script",
        f"Page count: {len(pages)}",
        "Canon references (character and faction IDs): none",
        "Game tie-in (class, ability, level), if any:",
        "",
        "## Summary",
        "TEST FIXTURE ONLY ZZZ_STORY_TOKEN.",
        "",
    ]
    for page_number, count in enumerate(pages, start=1):
        lines.extend([f"## Page {page_number}", ""])
        for panel_number in range(1, count + 1):
            lines.extend(
                [
                    f"### Panel {panel_number}",
                    "- Shot / framing: TEST FIXTURE ONLY fake shot.",
                    "- Action: TEST FIXTURE ONLY fake action.",
                    "",
                ]
            )
    lines.extend(
        [
            "## Continuity checks",
            "- [ ] TEST FIXTURE ONLY.",
            "",
        ]
    )
    return "\n".join(lines)


class TestPreflightRules(unittest.TestCase):
    def test_page_size_good_page_passes(self):
        page = good_page()
        self.assertEqual(preflight.check_page_size(page), [])

    def test_page_size_wrong_page_size_fails_and_names_rule(self):
        page = good_page()
        page["page_size_mm"] = [170.0, 260.0]
        errors = preflight.check_page_size(page)
        self.assertTrue(errors)
        self.assertIn("Page size", errors[0])

    def test_safe_margins_good_page_passes(self):
        page = good_page()
        self.assertEqual(preflight.check_safe_margins(page), [])

    def test_safe_margins_panel_inside_margin_fails_and_names_rule(self):
        page = good_page()
        page["panels"][0]["panel_box"]["x"] = 4.0
        errors = preflight.check_safe_margins(page)
        self.assertTrue(errors)
        self.assertIn("Safe margins", errors[0])
        self.assertIn("left", errors[0])

    def test_gutter_missing_value_is_decision_needed(self):
        page = good_page()
        self.assertIsNone(preflight.check_gutter(page, None))

    def test_gutter_narrow_inner_margin_fails_and_names_rule(self):
        page = good_page()
        errors = preflight.check_gutter(page, 10.0)
        self.assertTrue(errors)
        self.assertIn("Gutter", errors[0])

    def test_gutter_wide_enough_passes(self):
        page = good_page()
        self.assertEqual(preflight.check_gutter(page, 2.0), [])

    def test_bleed_panel_past_trim_passes(self):
        page = good_page()
        page["panels"][0]["panel_box"] = {
            "x": 0.0,
            "y": 6.3,
            "w": 52.6,
            "h": 125.2,
        }
        self.assertEqual(preflight.check_bleed(page), [])

    def test_bleed_panel_flush_with_trim_fails_and_names_rule(self):
        page = good_page()
        page["panels"][0]["panel_box"] = {
            "x": BLEED,
            "y": 6.3,
            "w": 52.6,
            "h": 125.2,
        }
        errors = preflight.check_bleed(page)
        self.assertTrue(errors)
        self.assertIn("Bleed", errors[0])

    def test_panel_boxes_good_page_passes(self):
        page = good_page()
        self.assertEqual(preflight.check_panel_boxes(page), [])

    def test_panel_boxes_outside_printable_area_fails_and_names_rule(self):
        page = good_page()
        page["panels"][0]["panel_box"]["x"] = 1.0
        errors = preflight.check_panel_boxes(page)
        self.assertTrue(errors)
        self.assertIn("Panel boxes", errors[0])
        self.assertIn("outside the printable area", errors[0])

    def test_panel_boxes_overlap_fails_and_names_rule(self):
        page = good_page()
        second = copy.deepcopy(page["panels"][0])
        second["panel"] = 2
        second["panel_id"] = "p02"
        second["panel_box"] = {"x": 30.0, "y": 30.0, "w": 50.0, "h": 50.0}
        second["art_box"] = {"x": 31.0, "y": 31.0, "w": 48.0, "h": 48.0}
        second["lettering_box"] = dict(second["panel_box"])
        page["panels"][0]["panel_box"] = {
            "x": 10.0,
            "y": 10.0,
            "w": 50.0,
            "h": 50.0,
        }
        page["panels"][0]["art_box"] = {
            "x": 11.0,
            "y": 11.0,
            "w": 48.0,
            "h": 48.0,
        }
        page["panels"][0]["lettering_box"] = dict(
            page["panels"][0]["panel_box"]
        )
        page["panels"].append(second)
        errors = preflight.check_panel_boxes(page)
        self.assertTrue(errors)
        self.assertIn("Panel boxes", errors[0])
        self.assertIn("overlaps", errors[0])

    def test_lettering_good_page_passes(self):
        page = good_page()
        self.assertEqual(preflight.check_lettering(page), [])

    def test_lettering_overflow_fails_and_names_rule(self):
        page = good_page()
        page["panels"][0]["overflow_mm"] = 12.5
        errors = preflight.check_lettering(page)
        self.assertTrue(errors)
        self.assertIn("Lettering", errors[0])
        self.assertIn("12.50 mm", errors[0])

    def test_missing_art_present_passes(self):
        page = good_page()
        status, errors = preflight.check_missing_art(page)
        self.assertEqual(status, "PASS")
        self.assertEqual(errors, [])

    def test_missing_art_missing_is_unarted(self):
        page = good_page()
        page["art_statuses"] = {"p01": "missing"}
        status, errors = preflight.check_missing_art(page)
        self.assertEqual(status, "UNARTED")
        self.assertIn("UNARTED", errors[0])

    def test_missing_art_bad_size_fails_and_names_rule(self):
        page = good_page()
        page["art_statuses"] = {"p01": "bad size"}
        status, errors = preflight.check_missing_art(page)
        self.assertEqual(status, "FAIL")
        self.assertIn("Missing art", errors[0])

    def test_unarted_page_is_never_pass(self):
        page = good_page()
        page["art_statuses"] = {"p01": "missing"}
        row = preflight.evaluate_page(page)
        self.assertEqual(row["result"], "UNARTED")
        self.assertEqual(row["statuses"]["Missing art"], "UNARTED")
        self.assertEqual(row["statuses"]["Gutter"], "DECISION NEEDED")


class TestPreflightReport(unittest.TestCase):
    def make_repo(self, art_status="present"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for folder in ("script/issue-01", "spec", "lettering"):
            (root / folder).mkdir(parents=True)
        for name in (
            "panel_rules.json",
            "print_rules.json",
            "lettering_fit.json",
        ):
            (root / "spec" / name).write_bytes(
                (REPO / "spec" / name).read_bytes()
            )
        (root / "script" / "issue-01" / "script.md").write_text(
            make_script([2]), encoding="utf-8"
        )
        (root / "lettering" / "issue-01.md").write_text(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            "- Captions: TEST FIXTURE ONLY short caption.\n",
            encoding="utf-8",
        )
        review = root / "docs" / "art-review"
        review.mkdir(parents=True)
        review.joinpath("missing-panels.md").write_text(
            "| Issue | Page | Panel id | Required size | Status |\n"
            "| --- | --- | --- | --- | --- |\n"
            f"| issue-01 | 1 | p01 | 1632 x 1224 | {art_status} |\n"
            f"| issue-01 | 1 | p02 | 1632 x 1224 | {art_status} |\n",
            encoding="utf-8",
        )
        return root

    @staticmethod
    def run_preflight(root):
        return subprocess.run(
            [sys.executable, str(TOOL)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_report_and_numbers_file_written_on_every_run(self):
        root = self.make_repo()
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn(
            "| Issue | Page | Page size | Safe margins | Gutter | Bleed | "
            "Panel boxes | Lettering | Missing art | Result |",
            result.stdout,
        )
        self.assertIn(
            "Pages: 1; PASS: 1; UNARTED: 0; FAIL: 0; DECISION NEEDED: 1",
            result.stdout,
        )
        self.assertNotIn("ZZZ_STORY_TOKEN", result.stdout)
        report = (root / "docs" / "preflight.md").read_text(encoding="utf-8")
        self.assertIn("## DECISION NEEDED", report)
        self.assertIn(preflight.GUTTER_QUESTION, report)
        self.assertIn(
            "Pages: 1; PASS: 1; UNARTED: 0; FAIL: 0; DECISION NEEDED: 1",
            report,
        )
        data = json.loads(
            (root / "docs" / "preflight.json").read_text(encoding="utf-8")
        )
        self.assertEqual(data["summary"]["pages"], 1)
        self.assertEqual(data["summary"]["pass"], 1)
        self.assertEqual(data["decision_needed"][0]["rule"], "Gutter")
        self.assertEqual(data["pages"][0]["statuses"]["Gutter"], "DECISION NEEDED")
        self.assertNotIn("ZZZ_STORY_TOKEN", json.dumps(data))

    def test_page_with_no_art_is_reported_unarted(self):
        root = self.make_repo(art_status="missing")
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UNARTED", result.stdout)
        data = json.loads(
            (root / "docs" / "preflight.json").read_text(encoding="utf-8")
        )
        page = data["pages"][0]
        self.assertEqual(page["result"], "UNARTED")
        self.assertEqual(page["statuses"]["Missing art"], "UNARTED")

    def test_lettering_overflow_fails_and_reports_millimetres(self):
        root = self.make_repo()
        (root / "lettering" / "issue-01.md").write_text(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            "- Captions: " + " ".join(["word"] * 70) + "\n",
            encoding="utf-8",
        )
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL", result.stdout)
        self.assertIn("Lettering", result.stdout)
        data = json.loads(
            (root / "docs" / "preflight.json").read_text(encoding="utf-8")
        )
        self.assertEqual(data["pages"][0]["result"], "FAIL")
        self.assertEqual(data["pages"][0]["statuses"]["Lettering"], "FAIL")
        self.assertGreater(data["lettering_overflows"][0]["overflow_mm"], 0)

    def test_panel_box_inside_safe_margin_fails_and_names_rule(self):
        root = self.make_repo()
        rules_path = root / "spec" / "panel_rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["safe_margin"]["value"] = 2
        rules_path.write_text(json.dumps(rules), encoding="utf-8")
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Safe margins", result.stdout)
        data = json.loads(
            (root / "docs" / "preflight.json").read_text(encoding="utf-8")
        )
        self.assertEqual(data["pages"][0]["statuses"]["Safe margins"], "FAIL")

    def test_missing_art_list_fails_loudly(self):
        root = self.make_repo()
        (root / "docs" / "art-review" / "missing-panels.md").unlink()
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error:", result.stdout)
        self.assertIn("missing-panels.md", result.stdout)


if __name__ == "__main__":
    unittest.main()
