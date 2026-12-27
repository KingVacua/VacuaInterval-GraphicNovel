"""Tests for the lettering fit pass in scripts/lettering_fit.py."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PREFLIGHT = REPO / "scripts" / "preflight.py"
SCRIPT = REPO / "scripts" / "lettering_fit.py"

spec = importlib.util.spec_from_file_location("lettering_fit_test", SCRIPT)
lettering_fit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lettering_fit)
panel_spec = lettering_fit.panel_spec

PANEL_RULES = json.loads(
    (REPO / "spec" / "panel_rules.json").read_text(encoding="utf-8")
)
FIT_RULES = lettering_fit.load_fit_rules(REPO)
BOX = {"x": 3.175, "y": 3.175, "w": 155.0, "h": 60.0}


def entries(text, label="Captions"):
    return [{"label": label, "text": text}]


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


class TestLetteringFitRules(unittest.TestCase):
    def test_panel_fits_first_time(self):
        text = "Short caption."
        result = lettering_fit.fit_panel(
            entries(text),
            "full width",
            PANEL_RULES,
            FIT_RULES,
            BOX,
        )
        self.assertTrue(result["fits"])
        self.assertFalse(result["shrunk"])
        self.assertEqual(result["status"], "fit")
        self.assertEqual(result["font_size_pt"], 12)
        self.assertEqual(" ".join(result["lines"]), text)
        self.assertEqual(
            result["line_breaks"][0], [len(text)]
        )

    def test_panel_fits_after_shrinking(self):
        text = " ".join(["alpha"] * 60)
        result = lettering_fit.fit_panel(
            entries(text),
            "full width",
            PANEL_RULES,
            FIT_RULES,
            BOX,
        )
        self.assertTrue(result["fits"])
        self.assertTrue(result["shrunk"])
        self.assertEqual(result["status"], "shrunk")
        self.assertLess(result["font_size_pt"], 12)
        self.assertEqual(result["font_size_pt"], 11)
        self.assertLessEqual(
            result["line_count"], result["lines_allowed"]
        )
        self.assertEqual(" ".join(result["lines"]), text)

    def test_panel_that_cannot_fit_is_a_finding(self):
        text = " ".join(["word"] * 120)
        result = lettering_fit.fit_panel(
            entries(text),
            "full width",
            PANEL_RULES,
            FIT_RULES,
            BOX,
        )
        self.assertFalse(result["fits"])
        self.assertEqual(result["status"], "cannot fit")
        self.assertEqual(result["font_size_pt"], 9)
        self.assertEqual(result["words"], 120)
        self.assertEqual(result["characters"], len(text))
        self.assertEqual(result["smallest_font_size_pt"], 8)
        self.assertGreater(result["overflow_mm"], 0)

    def test_single_very_long_word_is_a_finding_and_not_cut(self):
        word = "x" * 100
        text = f"short {word}"
        result = lettering_fit.fit_panel(
            entries(text),
            "half width",
            PANEL_RULES,
            FIT_RULES,
            BOX,
        )
        self.assertFalse(result["fits"])
        self.assertEqual(result["status"], "cannot fit")
        self.assertEqual(result["too_long_words"], 1)
        self.assertEqual(result["longest_word"], 100)
        self.assertIsNotNone(result["smallest_font_size_pt"])
        self.assertLess(result["smallest_font_size_pt"], 9)
        self.assertIn(word, result["lines"])
        self.assertEqual(" ".join(result["lines"]).split(), text.split())


class TestLetteringFitPreflight(unittest.TestCase):
    def make_repo(self, lettering_text, pages=(1,)):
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
            make_script(list(pages)), encoding="utf-8"
        )
        (root / "lettering" / "issue-01.md").write_text(
            lettering_text, encoding="utf-8"
        )
        review = root / "docs" / "art-review"
        review.mkdir(parents=True)
        rows = ["| Issue | Page | Panel id | Required size | Status |",
                "| --- | --- | --- | --- | --- |"]
        panel_id = 0
        for page_number, count in enumerate(pages, start=1):
            for _panel in range(1, count + 1):
                panel_id += 1
                rows.append(
                    f"| issue-01 | {page_number} | p{panel_id:02d} | "
                    "1632 x 1224 | present |"
                )
        review.joinpath("missing-panels.md").write_text(
            "\n".join(rows) + "\n", encoding="utf-8"
        )
        return root

    @staticmethod
    def run_preflight(root):
        return subprocess.run(
            [sys.executable, str(PREFLIGHT)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def lettering(pages):
        blocks = ["# Lettering: issue-01", ""]
        for page_number, body in pages.items():
            blocks.extend(
                [f"## Page {page_number}", "### Panel 1", f"- Captions: {body}", ""]
            )
        return "\n".join(blocks)

    def test_shrunk_panel_passes_preflight_and_is_recorded(self):
        text = " ".join(["alpha"] * 60)
        root = self.make_repo(self.lettering({1: text}))
        before = (root / "lettering" / "issue-01.md").read_bytes()
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            (root / "lettering" / "issue-01.md").read_bytes(), before
        )
        data = json.loads(
            (root / "docs" / "preflight.json").read_text(encoding="utf-8")
        )
        panel = data["page_details"][0]["panels"][0]
        self.assertEqual(panel["font_size_pt"], 11)
        self.assertTrue(panel["shrunk"])
        self.assertTrue(panel["fits"])
        self.assertEqual(panel["fit_status"], "shrunk")
        self.assertEqual(data["pages"][0]["statuses"]["Lettering"], "PASS")
        fit = json.loads(
            (root / "docs" / "lettering.json").read_text(encoding="utf-8")
        )
        fit_panel = fit["panels"][0]
        self.assertEqual(fit_panel["font_size_pt"], 11)
        self.assertTrue(fit_panel["shrunk"])
        self.assertEqual(" ".join(fit_panel["lines"]), text)
        self.assertEqual(
            fit_panel["authored_fields"][0]["text"], text
        )
        self.assertEqual(fit_panel["authored_fields"][0]["field"], "Captions")
        self.assertEqual(fit_panel["line_breaks"], panel["line_breaks"])
        report = (root / "docs" / "lettering.md").read_text(encoding="utf-8")
        self.assertIn("SHRUNK", report)
        self.assertIn("p01", report)

    def test_report_lists_cannot_fit_first_most_severe(self):
        huge = " ".join(["word"] * 120)
        shrink = " ".join(["alpha"] * 60)
        root = self.make_repo(
            self.lettering({1: huge, 2: shrink}), pages=(1, 1)
        )
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads(
            (root / "docs" / "preflight.json").read_text(encoding="utf-8")
        )
        self.assertEqual(data["pages"][0]["statuses"]["Lettering"], "FAIL")
        self.assertEqual(data["summary"]["failures_by_rule"]["Lettering"], 1)
        self.assertEqual(
            data["lettering_fit"]["summary"]["cannot_fit"], 1
        )
        self.assertEqual(data["lettering_fit"]["summary"]["shrunk"], 1)
        report = (root / "docs" / "lettering.md").read_text(encoding="utf-8")
        cannot = report.index("| CANNOT FIT | p01 |")
        shrunk = report.index("| SHRUNK | p02 |")
        self.assertLess(cannot, shrunk)
        self.assertIn("| 120 |", report)
        self.assertIn("| 8 |", report)
        fit = json.loads(
            (root / "docs" / "lettering.json").read_text(encoding="utf-8")
        )
        cannot_panel = fit["panels"][0]
        self.assertEqual(cannot_panel["smallest_font_size_pt"], 8)
        self.assertEqual(cannot_panel["words"], 120)
        self.assertFalse(cannot_panel["fits"])

    def test_placeholder_numbers_are_marked_placeholders(self):
        root = self.make_repo(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            "- Captions: TEST FIXTURE ONLY short caption.\n"
        )
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rules = json.loads(
            (REPO / "spec" / "lettering_fit.json").read_text(encoding="utf-8")
        )
        self.assertEqual(rules["status"], "PLACEHOLDER")
        for field in (
            "allowed_font_sizes_pt",
            "minimum_font_size_pt",
            "step_pt",
        ):
            self.assertIn(field, rules["placeholder_fields"])
        report = (root / "docs" / "lettering.md").read_text(encoding="utf-8")
        self.assertIn("Allowed font sizes:", report)
        self.assertIn("(PLACEHOLDER)", report)
        self.assertIn("Minimum font size:", report)
        self.assertIn("Step:", report)
        data = json.loads(
            (root / "docs" / "preflight.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            data["lettering_fit"]["rules"]["status"], "PLACEHOLDER"
        )

    def test_missing_fit_rules_fail_loudly(self):
        root = self.make_repo(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            "- Captions: TEST FIXTURE ONLY short caption.\n"
        )
        (root / "spec" / "lettering_fit.json").unlink()
        result = self.run_preflight(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error:", result.stdout)
        self.assertIn("lettering_fit.json", result.stdout)


if __name__ == "__main__":
    unittest.main()
