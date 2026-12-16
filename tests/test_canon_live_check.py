"""Tests for scripts/canon_live_check.py, the cross-repo live canon check."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "canon_live_check.py"

CANON_CHANGELOG = """# Canon Changelog

## Template
- Date:
- Change:
- Affects comic (issue / page):
- Affects game (class / level / ability):
- Approved by:

## 2026-12-16
- Date: 2026-12-16
- Change: Added characters/vacua.md (CHR-001) and factions/ashen.md.
- Affects comic: issue 01
- Affects game: none
- Approved by: KingVacua
"""

CANON_FILES = {
    "CANON-CHANGELOG.md": CANON_CHANGELOG,
    "characters/_TEMPLATE.md": "# Character Name\n\nCanon ID: CHR-000\n",
    "characters/vacua.md": (
        "# Vacua\n\nStatus: approved\nCanon ID: CHR-001\n"
    ),
    "factions/README.md": "# Factions\n",
    "factions/ashen.md": "# Ashen\n\nName: Ashen\n",
}

SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 1
Canon references (character and faction IDs): {refs}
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


class TestCanonLiveCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.canon = self.base / "canon"
        for rel, text in CANON_FILES.items():
            path = self.canon / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def make_book(self, refs="characters/vacua.md (CHR-001), factions/ashen.md",
                  docs=None):
        root = self.base / "book"
        issue = root / "script" / "issue-01"
        issue.mkdir(parents=True)
        (issue / "script.md").write_text(
            SCRIPT.format(refs=refs), encoding="utf-8"
        )
        if docs is not None:
            docs_path = root / "docs" / "CANON-SOURCES.md"
            docs_path.parent.mkdir(parents=True)
            docs_path.write_text(docs, encoding="utf-8")
        return root

    def run_check(self, root, canon=None, env_extra=None):
        env = os.environ.copy()
        for key in (
            "CANON_REPO_PATH",
            "CANON_CLONE",
            "CANON_PATH",
            "CANON_DIR",
            "CANON_LIVE_PATH",
        ):
            env.pop(key, None)
        if env_extra:
            env.update(env_extra)
        args = [sys.executable, str(CHECK)]
        if canon is not None:
            args.extend(["--canon", str(canon)])
        return subprocess.run(
            args,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def problem_lines(self, result):
        return [
            line.strip()
            for line in result.stdout.splitlines()
            if line.strip().startswith("- ")
        ]

    def test_good_reference_passes(self):
        root = self.make_book(docs="Uses `characters/vacua.md` and `factions/ashen.md`.\n")
        result = self.run_check(root, self.canon)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_token_references_pass(self):
        root = self.make_book(refs="CHR-001, vacua, ashen")
        result = self.run_check(root, self.canon)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_missing_canon_file_fails_with_its_line(self):
        (self.canon / "characters" / "vacua.md").unlink()
        root = self.make_book()
        result = self.run_check(root, self.canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = self.problem_lines(result)
        self.assertTrue(lines, result.stdout)
        matching = [
            line
            for line in lines
            if "script/issue-01/script.md" in line
            and "characters/vacua.md" in line
        ]
        self.assertEqual(len(matching), 1, "\n".join(lines))
        self.assertIn("does not exist", matching[0])

    def test_canon_file_without_canon_id_fails_with_its_line(self):
        path = self.canon / "characters" / "vacua.md"
        path.write_text("# Vacua\n\nStatus: approved\n", encoding="utf-8")
        root = self.make_book(refs="characters/vacua.md")
        result = self.run_check(root, self.canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = self.problem_lines(result)
        matching = [
            line
            for line in lines
            if "script/issue-01/script.md" in line
            and "characters/vacua.md" in line
            and "missing Canon ID" in line
        ]
        self.assertEqual(len(matching), 1, "\n".join(lines))

    def test_wrong_canon_id_fails_with_its_line(self):
        root = self.make_book(refs="characters/vacua.md (CHR-002)")
        result = self.run_check(root, self.canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = self.problem_lines(result)
        matching = [
            line
            for line in lines
            if "characters/vacua.md" in line
            and "missing Canon ID 'CHR-002'" in line
        ]
        self.assertEqual(len(matching), 1, "\n".join(lines))

    def test_missing_changelog_line_fails_with_its_line(self):
        (self.canon / "CANON-CHANGELOG.md").write_text(
            "# Canon Changelog\n\n## 2026-12-16\n- Change: unrelated entry.\n",
            encoding="utf-8",
        )
        root = self.make_book(refs="characters/vacua.md")
        result = self.run_check(root, self.canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = self.problem_lines(result)
        matching = [
            line
            for line in lines
            if "script/issue-01/script.md" in line
            and "characters/vacua.md" in line
            and "missing a changelog line" in line
        ]
        self.assertEqual(len(matching), 1, "\n".join(lines))

    def test_absent_canon_repo_prints_one_line_and_exits_zero(self):
        root = self.make_book()
        missing = self.base / "no-such-canon"
        result = self.run_check(root, missing)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn("not available", lines[0])
        self.assertIn("path does not exist", lines[0])

    def test_canon_path_from_environment(self):
        root = self.make_book()
        result = self.run_check(root, env_extra={"CANON_REPO_PATH": str(self.canon)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_new_doc_reference_to_missing_canon_path_fails(self):
        root = self.make_book(
            refs="none",
            docs="New page cites `characters/renamed.md`.\n",
        )
        result = self.run_check(root, self.canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = self.problem_lines(result)
        matching = [
            line
            for line in lines
            if "docs/CANON-SOURCES.md" in line
            and "characters/renamed.md" in line
        ]
        self.assertEqual(len(matching), 1, "\n".join(lines))
        self.assertIn("does not exist", matching[0])


if __name__ == "__main__":
    unittest.main()
