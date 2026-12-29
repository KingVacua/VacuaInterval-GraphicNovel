"""Tests for scripts/art_character_check.py, the character continuity check."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "art_character_check.py"
JSON_REL = Path("docs") / "art-review" / "art-character-check.json"
MD_REL = Path("docs") / "art-review" / "art-character-check.md"

SHEET = """# Testa

Status: approved
Canon ID: CHR-901
Scope: book-only
Reveal: issue-01
Alt-continuity: none

## Story
- Alias / title: Testa
- Role in the story: Main tester. A 30-year-old fixture character.
- Origin: Test room.

## Visual direction
- Silhouette and palette: 30, dark hair, lean, a scar on the left cheek.
- Signature props / costume: Plain coat.

## Continuity notes
- Must never: Make her old.
"""

RECORDS = [
    {
        "panel": "p01",
        "result": "pass",
        "script_shot": "Testa stands at the desk.",
        "camera_notes": "Testa reads 30, lean and calm.",
        "anatomy_notes": "dark hair true.",
    },
    {
        "panel": "p02",
        "result": "pass",
        "script_shot": "Testa at the window.",
        "camera_notes": "Testa reads about 55 in the cold light.",
        "anatomy_notes": "Face and hands true.",
    },
    {
        "panel": "p03",
        "result": "pass",
        "script_shot": "Testa waits by the door.",
        "camera_notes": "Wide shot, coat and door true.",
        "anatomy_notes": "Standing pose true.",
    },
]


class TestArtCharacterCheck(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory(prefix="art-character-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "canon").mkdir(parents=True)
        (root / "canon" / "CHR-901.md").write_text(SHEET, encoding="utf-8")
        folder = root / "docs" / "art-review"
        folder.mkdir(parents=True)
        (folder / "issue-01.json").write_text(
            json.dumps(
                {"issue": "issue-01", "records": RECORDS}, indent=1
            )
            + "\n",
            encoding="utf-8",
        )
        for issue in ("issue-02", "issue-03"):
            (folder / f"{issue}.json").write_text(
                json.dumps({"issue": issue, "records": []}, indent=1) + "\n",
                encoding="utf-8",
            )
        return root

    def run_tool(self, root, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def load_report(self, root):
        return json.loads((root / JSON_REL).read_text(encoding="utf-8"))

    def test_write_flags_mismatch_and_keeps_unstated_out(self):
        root = self.make_repo()
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Art character check:", result.stdout)
        data = self.load_report(root)
        self.assertEqual(data["totals"]["characters"], 1)
        character = data["characters"][0]
        self.assertEqual(character["character"], "Testa")
        rows = {
            (row["issue"], row["panel"], row["field"]): row
            for row in character["rows"]
        }
        match = rows[("issue-01", "p01", "age")]
        mismatch = rows[("issue-01", "p02", "age")]
        unstated = rows[("issue-01", "p03", "age")]
        self.assertEqual(match["status"], "match")
        self.assertEqual(match["sheet_value"], "30")
        self.assertEqual(mismatch["status"], "mismatch")
        self.assertEqual(mismatch["sheet_value"], "30")
        self.assertIn("55", mismatch["panel_value"])
        self.assertEqual(unstated["status"], "unstated")
        self.assertEqual(unstated["sheet_value"], "30")
        self.assertEqual(unstated["panel_value"], "unstated")
        self.assertEqual(character["counts"]["flagged"], 1)
        flagged = data["flagged"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0]["panel"], "p02")
        self.assertEqual(flagged[0]["field"], "age")
        self.assertEqual(flagged[0]["character"], "Testa")
        self.assertNotIn("p03", [row["panel"] for row in flagged])
        md = (root / MD_REL).read_text(encoding="utf-8")
        self.assertIn("## Testa", md)
        self.assertIn("### Flagged (1)", md)
        self.assertIn("| issue-01 | p02 | age | 30 |", md)
        self.assertIn("### Unstated (", md)
        checked = self.run_tool(root, "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("OK: art character check is current", checked.stdout)
        self.assertIn("1 flagged", checked.stdout)

    def test_check_fails_when_report_is_stale_or_missing(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        path = root / MD_REL
        path.write_text(
            path.read_text(encoding="utf-8") + "\nold line\n", encoding="utf-8"
        )
        result = self.run_tool(root, "--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error:", result.stdout)
        self.assertIn("stale", result.stdout)
        (root / JSON_REL).unlink()
        result = self.run_tool(root, "--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("stale", result.stdout)

    def test_check_fails_when_record_changes(self):
        root = self.make_repo()
        self.assertEqual(self.run_tool(root, "--write").returncode, 0)
        path = root / "docs" / "art-review" / "issue-01.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["records"][0]["camera_notes"] = "Testa reads 60."
        path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        result = self.run_tool(root, "--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("stale", result.stdout)

    def test_missing_sheet_folder_and_help(self):
        root = self.make_repo()
        result = self.run_tool(root, "--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Usage: python scripts/art_character_check.py", result.stdout)
        (root / "canon" / "CHR-901.md").unlink()
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        root = self.make_repo()
        for path in (root / "canon").iterdir():
            path.unlink()
        (root / "canon").rmdir()
        result = self.run_tool(root, "--write")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Error:", result.stdout)
        self.assertIn("canon/", result.stdout)


if __name__ == "__main__":
    unittest.main()
