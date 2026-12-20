"""Tests for scripts/lettering_check.py, the lettering check."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "lettering_check.py"

SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 2
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Page 1
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

### Panel 2
- Shot / framing: Close shot
- Action: Placeholder action.
- Caption: Placeholder caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes:

### Panel 3
- Shot / framing: Close shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER): Placeholder line.
- SFX: Placeholder sound.
- Art notes:

## Page 2
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action.
- Caption:
- Dialogue (CHARACTER): Placeholder line.
- SFX:
- Art notes:

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

LETTERING = """# Lettering: issue-01

## Page 1
### Panel 2
- Captions: Placeholder caption.

### Panel 3
- Balloons: Placeholder line.
- SFX: Placeholder sound.

## Page 2
### Panel 1
- Balloons: Placeholder line.
"""

ORDER_SWAPPED = """# Lettering: issue-01

## Page 1
### Panel 3
- Balloons: Placeholder line.
- SFX: Placeholder sound.

### Panel 2
- Captions: Placeholder caption.

## Page 2
### Panel 1
- Balloons: Placeholder line.
"""


class TestLetteringCheck(unittest.TestCase):
    def make_repo(self, script=SCRIPT, lettering=LETTERING, issue="issue-01"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        shutil.copytree(REPO / "spec", root / "spec")
        (root / "script").mkdir()
        (root / "lettering").mkdir()
        if script is not None:
            issue_dir = root / "script" / issue
            issue_dir.mkdir()
            (issue_dir / "script.md").write_text(script, encoding="utf-8")
        if lettering is not None:
            (root / "lettering" / f"{issue}.md").write_text(
                lettering, encoding="utf-8"
            )
        return root

    @staticmethod
    def run_check(root):
        return subprocess.run(
            [sys.executable, str(CHECK)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def set_rule(root, path, value):
        rules_path = root / "spec" / "panel_rules.json"
        data = json.loads(rules_path.read_text(encoding="utf-8"))
        target = data
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        rules_path.write_text(json.dumps(data), encoding="utf-8")

    def test_matching_issue_passes(self):
        root = self.make_repo()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)
        self.assertIn(
            "Summary: panels checked: 4; balloons: 2; captions: 1; "
            "fullest box: issue-01 page 1 panel 2, 2/8 lines "
            "(0.250 of its limit)",
            result.stdout,
        )

    def test_overflowing_caption_fails(self):
        root = self.make_repo()
        words = " ".join(["aaaaaaaaaa"] * 18)
        lettering = LETTERING.replace("Placeholder caption.", words)
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "lettering/issue-01.md: issue-01 page 1 panel 2: Captions text "
            "needs 18 lines; the box holds 8 lines at 15 characters per line",
            result.stdout,
        )

    def test_word_longer_than_box_fails(self):
        root = self.make_repo()
        lettering = LETTERING.replace("Placeholder caption.", "x" * 16)
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "lettering/issue-01.md: issue-01 page 1 panel 2: Captions word "
            "is too long (16 characters; max 15 per line)",
            result.stdout,
        )

    def test_fence_post_exactly_at_limit_passes_and_one_more_line_fails(self):
        root = self.make_repo()
        line = "aaaaaaaa bbbbbb"
        exact = " ".join([line] * 8)
        lettering = LETTERING.replace("Placeholder caption.", exact)
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "fullest box: issue-01 page 1 panel 2, 8/8 lines "
            "(1.000 of its limit)",
            result.stdout,
        )
        over = exact + " cccccc"
        lettering = LETTERING.replace("Placeholder caption.", over)
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Captions text needs 9 lines; the box holds 8 lines at 15 "
            "characters per line",
            result.stdout,
        )

    def test_missing_entry_fails(self):
        root = self.make_repo()
        lettering = LETTERING.replace(
            "### Panel 3\n- Balloons: Placeholder line.\n"
            "- SFX: Placeholder sound.\n\n",
            "",
        )
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 3", result.stdout)
        self.assertIn("missing lettering entry", result.stdout)

    def test_missing_lettering_file_fails(self):
        root = self.make_repo(lettering=None)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 2", result.stdout)
        self.assertIn("missing lettering entry", result.stdout)

    def test_entry_for_nonexistent_panel_fails(self):
        root = self.make_repo()
        lettering = LETTERING + "\n### Panel 9\n- Balloons: Placeholder extra.\n"
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 2 panel 9", result.stdout)
        self.assertIn(
            "extra lettering entry; panel does not exist in script",
            result.stdout,
        )

    def test_duplicate_entry_fails(self):
        root = self.make_repo()
        lettering = LETTERING.replace(
            "### Panel 2\n- Captions: Placeholder caption.\n",
            "### Panel 2\n- Captions: Placeholder caption.\n\n"
            "### Panel 2\n- Captions: Placeholder caption.\n",
            1,
        )
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "lettering/issue-01.md: issue-01 page 1 panel 2: duplicate "
            "lettering panel id",
            result.stdout,
        )

    def test_entry_for_panel_without_lettering_fails(self):
        root = self.make_repo()
        lettering = LETTERING.replace(
            "## Page 1\n", "## Page 1\n### Panel 1\n- Art notes:\n\n", 1
        )
        (root / "lettering" / "issue-01.md").write_text(lettering, encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01 page 1 panel 1", result.stdout)
        self.assertIn("extra lettering entry", result.stdout)

    def test_reading_order_warning_does_not_refuse(self):
        root = self.make_repo(lettering=ORDER_SWAPPED)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        warnings = [
            line
            for line in result.stdout.splitlines()
            if line.startswith("Warning: ")
        ]
        self.assertEqual(len(warnings), 1, result.stdout)
        self.assertEqual(
            warnings[0],
            "Warning: lettering/issue-01.md: issue-01: reading order differs "
            "from the layout sheet: page 1 panel 2 is listed after page 1 "
            "panel 3",
        )
        self.assertIn("OK: lettering passed all checks", result.stdout)
        self.assertIn("Summary: panels checked: 4;", result.stdout)

    def test_rule_change_changes_fit_without_code_change(self):
        root = self.make_repo()
        self.set_rule(root, ["line_limits", "lines"], 1)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Captions text needs 2 lines; the box holds 1 lines at 15 "
            "characters per line",
            result.stdout,
        )

    def test_safe_margin_from_rules_is_enforced(self):
        root = self.make_repo()
        self.set_rule(root, ["safe_margin", "value"], 2)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "lettering/issue-01.md: issue-01 page 1 panel 1: panel box "
            "lands inside the 2 rem safe margin",
            result.stdout,
        )

    def test_empty_folders_pass(self):
        root = self.make_repo(script=None, lettering=None)
        (root / "script" / "issue-01").mkdir()
        (root / "lettering" / "README.md").write_text("# Lettering\n", encoding="utf-8")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Summary: panels checked: 0; balloons: 0; captions: 0; "
            "fullest box: none",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
