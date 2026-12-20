"""Tests for scripts/panel_spec.py, the pixel spec printer and layout sheets."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "panel_spec.py"

SCRIPT_TEXT = """# Issue 01: ZZZ_HIDDEN_TITLE

## Page 1
### Panel 1
- Caption: ZZZ_HIDDEN_CAPTION
### Panel 2
- Dialogue: ZZZ_HIDDEN_LINE
## Page 2
### Panel 1
- Caption: fake
### Panel 2
- Caption: fake
### Panel 3
- Caption: fake
## Page 3
### Panel 1
- Caption: fake
## Page 4
### Panel 1
- Caption: fake
### Panel 2
- Caption: fake
### Panel 3
- Caption: fake
### Panel 4
- Caption: fake
"""


class TestPanelSpec(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def make_script(self, root, text=SCRIPT_TEXT):
        script_dir = root / "script" / "issue-01"
        script_dir.mkdir(parents=True)
        path = script_dir / "script.md"
        path.write_text(text, encoding="utf-8")
        return path

    @staticmethod
    def run_spec(cwd, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_sizes_follow_page_panel_count(self):
        root = self.make_temp()
        self.make_script(root)
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = result.stdout
        self.assertIn("Panel art spec for issue-01", text)
        self.assertIn(
            "Page 1 Panel 1 (panel p01): 1632 x 1224 pixels", text
        )
        self.assertIn(
            "Page 1 Panel 2 (panel p02): 1632 x 1224 pixels", text
        )
        self.assertIn(
            "Page 2 Panel 1 (panel p03): 1048 x 786 pixels", text
        )
        self.assertIn(
            "Page 2 Panel 3 (panel p05): 1048 x 786 pixels", text
        )
        self.assertIn(
            "Page 3 Panel 1 (panel p06): 3384 x 2538 pixels", text
        )
        self.assertIn(
            "Page 4 Panel 4 (panel p10): 1048 x 786 pixels", text
        )
        self.assertIn("1000 x 750", text)

    def test_output_has_no_story_text(self):
        root = self.make_temp()
        self.make_script(root)
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for token in (
            "ZZZ_HIDDEN_TITLE",
            "ZZZ_HIDDEN_CAPTION",
            "ZZZ_HIDDEN_LINE",
        ):
            self.assertNotIn(token, result.stdout)

    def test_help_is_harmless(self):
        root = self.make_temp()
        result = self.run_spec(root, "--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("scripts/panel_spec.py", result.stdout)

    def test_missing_script_fails(self):
        root = self.make_temp()
        (root / "script").mkdir()
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/issue-01/script.md is not found", result.stdout)

    def test_missing_script_folder_fails(self):
        root = self.make_temp()
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/: folder is missing", result.stdout)

    def test_script_with_no_panels_fails(self):
        root = self.make_temp()
        self.make_script(root, "# Issue 01: empty\n\n## Page 1\n")
        result = self.run_spec(root, "1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("has no scripted panels", result.stdout)

    def test_no_issues_prints_ok(self):
        root = self.make_temp()
        (root / "script").mkdir()
        result = self.run_spec(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK: no issues to spec", result.stdout)

    def test_path_argument_works(self):
        root = self.make_temp()
        self.make_script(root)
        result = self.run_spec(root, "script/issue-01/script.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Panel art spec for issue-01", result.stdout)


SHEET_SCRIPT = """# Issue 01: Fixture

Status: script
Page count: 2
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Fixture summary.

## Page 1
### Panel 1
- Shape: full width
- Shot / framing: Fixture shot.
- Action: Fixture action.
- Caption:
- Dialogue (CHARACTER): One two three four.
- SFX:
- Art notes:

### Panel 2
- Shape: half width
- Shot / framing: Fixture shot.
- Action: Fixture action.
- Caption:
- Dialogue (CHARACTER): Five six seven.
- SFX:
- Art notes:

### Panel 3
- Shape: third width
- Shot / framing: Fixture shot.
- Action: Fixture action.
- Caption:
- Dialogue (CHARACTER): Eight nine.
- SFX:
- Art notes:

## Page 2
### Panel 1
- Shape: tall
- Shot / framing: Fixture shot.
- Action: Fixture action.
- Caption:
- Dialogue (CHARACTER): Ten eleven twelve.
- SFX:
- Art notes:

### Panel 2
- Shape: wide
- Shot / framing: Fixture shot.
- Action: Fixture action.
- Caption:
- Dialogue (CHARACTER): Thirteen fourteen.
- SFX:
- Art notes:
"""


class TestPanelLayoutSheet(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def repo_rules(self):
        return json.loads(
            (REPO / "spec" / "panel_rules.json").read_text(encoding="utf-8")
        )

    def make_repo(self, script=SHEET_SCRIPT, issue="issue-01", rules=None, write_script=True):
        root = self.make_temp()
        issue_dir = root / "script" / issue
        issue_dir.mkdir(parents=True)
        if write_script:
            (issue_dir / "script.md").write_text(script, encoding="utf-8")
        rules_dir = root / "spec"
        rules_dir.mkdir()
        data = self.repo_rules() if rules is None else rules
        (rules_dir / "panel_rules.json").write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8"
        )
        return root

    @staticmethod
    def run_sheet(root, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--sheet", *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_refused(self, root, result, issue, needles):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "", result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        for needle in needles:
            self.assertIn(needle.lower(), lines[0].lower(), result.stdout)
        self.assertFalse((root / "build").exists())
        self.assertFalse((root / "build" / "spec" / f"{issue}.md").exists())
        self.assertFalse((root / "build" / "spec" / f"{issue}.json").exists())

    def test_clean_fixture_writes_markdown_and_json(self):
        root = self.make_repo()
        result = self.run_sheet(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "", result.stderr)
        md_path = root / "build" / "spec" / "issue-01.md"
        json_path = root / "build" / "spec" / "issue-01.json"
        self.assertTrue(md_path.is_file())
        self.assertTrue(json_path.is_file())
        self.assertIn("Wrote build/spec/issue-01.md", result.stdout)
        md = md_path.read_text(encoding="utf-8")
        data = json.loads(json_path.read_text(encoding="utf-8"))

        self.assertIn("# Layout sheet: issue-01", md)
        self.assertIn("Safe margin", md)
        self.assertIn("owner decides", md)
        for shape in ("full width", "half width", "third width", "tall", "wide"):
            self.assertIn(f"shape: {shape}", md)
        self.assertIn("44 characters per line, 8 lines", md)
        self.assertIn("22 characters per line, 8 lines", md)
        self.assertIn("15 characters per line, 8 lines", md)
        self.assertIn("15 characters per line, 12 lines", md)
        self.assertIn("44 characters per line, 5 lines", md)
        self.assertIn("Page 1", md)
        self.assertIn("Page 2", md)
        self.assertNotIn("One two three four", md)
        self.assertEqual(data["issue"], "issue-01")
        self.assertEqual(data["source"], "script/issue-01/script.md")
        self.assertEqual(data["rules"], "spec/panel_rules.json")
        self.assertEqual(data["warnings"], [])
        self.assertEqual(data["owner_decides"][0], "art direction")
        panels = [p for page in data["pages"] for p in page["panels"]]
        self.assertEqual([p["id"] for p in panels], ["p01", "p02", "p03", "p04", "p05"])
        self.assertEqual(
            [p["shape"] for p in panels],
            ["full width", "half width", "third width", "tall", "wide"],
        )
        self.assertEqual(panels[0]["characters_per_line"], 44)
        self.assertEqual(panels[0]["lines"], 8)
        self.assertEqual(panels[4]["lines"], 5)

    def test_missing_shape_uses_rule_default(self):
        script = SHEET_SCRIPT.replace("- Shape: full width\n", "").replace(
            "- Shape: half width\n", ""
        ).replace("- Shape: third width\n", "").replace(
            "- Shape: tall\n", ""
        ).replace("- Shape: wide\n", "")
        root = self.make_repo(script=script)
        result = self.run_sheet(root, "script/issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(
            (root / "build" / "spec" / "issue-01.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            [p["shape"] for p in data["pages"][0]["panels"]],
            ["third width", "third width", "third width"],
        )
        self.assertEqual(data["pages"][1]["panels"][0]["shape"], "half width")
        self.assertEqual(data["pages"][1]["panels"][1]["shape"], "half width")

    def test_missing_issue_folder_is_refused(self):
        root = self.make_repo()
        result = self.run_sheet(root, "2")
        self.assert_refused(
            root, result, "issue-02", ["issue folder is not found"]
        )

    def test_empty_issue_folder_is_refused(self):
        root = self.make_repo(write_script=False)
        result = self.run_sheet(root, "1")
        self.assert_refused(root, result, "issue-01", ["issue folder is empty"])

    def test_page_with_no_panels_is_refused(self):
        root = self.make_repo(script="# Issue 01: Fixture\n\n## Page 1\n")
        result = self.run_sheet(root, "1")
        self.assert_refused(root, result, "issue-01", ["Page 1", "has no panels"])

    def test_panel_with_no_id_is_refused(self):
        script = (
            "# Issue 01: Fixture\n\n## Page 1\n### Panel\n"
            "- Shape: full width\n- Caption: x\n"
        )
        root = self.make_repo(script=script)
        result = self.run_sheet(root, "1")
        self.assert_refused(root, result, "issue-01", ["panel with no id"])

    def test_two_panels_with_the_same_id_are_refused(self):
        script = (
            "# Issue 01: Fixture\n\n## Page 1\n"
            "### Panel 1\n- Shape: full width\n"
            "### Panel 1\n- Shape: half width\n"
        )
        root = self.make_repo(script=script)
        result = self.run_sheet(root, "1")
        self.assert_refused(
            root, result, "issue-01", ["duplicate", "Panel 1"]
        )

    def test_unknown_shape_is_refused(self):
        script = (
            "# Issue 01: Fixture\n\n## Page 1\n### Panel 1\n"
            "- Shape: sideways\n- Caption: x\n"
        )
        root = self.make_repo(script=script)
        result = self.run_sheet(root, "1")
        self.assert_refused(
            root, result, "issue-01", ["shape", "sideways", "not in"]
        )

    def test_over_budget_dialogue_is_a_warning_not_a_refusal(self):
        rules = self.repo_rules()
        budget = rules["words_per_panel_budget"]
        words = " ".join(["word"] * (budget + 5))
        script = (
            "# Issue 01: Fixture\n\nPage count: 1\n\n## Page 1\n### Panel 1\n"
            "- Shape: wide\n"
            "- Shot / framing: Fixture.\n"
            f"- Dialogue (CHARACTER): {words}\n"
        )
        root = self.make_repo(script=script, rules=rules)
        result = self.run_sheet(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "", result.stderr)
        self.assertIn("Warning:", result.stdout)
        self.assertIn("Page 1 Panel 1", result.stdout)
        self.assertIn("panel p01", result.stdout)
        self.assertIn(f"{5} over the {budget}-word budget", result.stdout)
        md = (root / "build" / "spec" / "issue-01.md").read_text(
            encoding="utf-8"
        )
        data = json.loads(
            (root / "build" / "spec" / "issue-01.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIn("Note:", md)
        self.assertIn("Page 1 Panel 1", md)
        self.assertIn(f"{5} over the {budget}-word budget", md)
        self.assertEqual(len(data["warnings"]), 1)
        warning = data["warnings"][0]
        self.assertEqual(warning["panel"], 1)
        self.assertEqual(warning["id"], "p01")
        self.assertEqual(warning["word_overage"], 5)
        self.assertEqual(data["pages"][0]["panels"][0]["dialogue_over_budget"], 5)

    def test_rule_changes_do_not_need_code_changes(self):
        rules = self.repo_rules()
        rules["safe_margin"] = {"value": 2, "unit": "rem"}
        rules["words_per_panel_budget"] = 2
        rules["allowed_shapes"]["splash"] = {
            "width_ratio": 1.0,
            "height_ratio": 2.0,
        }
        script = (
            "# Issue 01: Fixture\n\nPage count: 1\n\n## Page 1\n### Panel 1\n"
            "- Shape: splash\n"
            "- Shot / framing: Fixture.\n"
            "- Dialogue (CHARACTER): one two three four\n"
        )
        root = self.make_repo(script=script, rules=rules)
        result = self.run_sheet(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        md = (root / "build" / "spec" / "issue-01.md").read_text(
            encoding="utf-8"
        )
        data = json.loads(
            (root / "build" / "spec" / "issue-01.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIn("Safe margin: 2 rem on each side (32 px)", md)
        self.assertIn("shape: splash", md)
        self.assertIn("44 characters per line, 16 lines", md)
        self.assertIn("2 over the 2-word budget", md)
        self.assertEqual(data["warnings"][0]["word_overage"], 2)


if __name__ == "__main__":
    unittest.main()
