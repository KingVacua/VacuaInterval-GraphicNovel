"""Tests for scripts/continuity_check.py."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "continuity_check.py"


def script_text(summary, role_lines=()):
    lines = [
        "# Issue: TEST FIXTURE ONLY",
        "",
        "Status: script",
        "Page count: 0",
        "Canon references (character and faction IDs): none",
        "Game tie-in (class, ability, level), if any:",
        "",
        "## Summary",
        summary,
    ]
    for role_line in role_lines:
        lines.append(role_line)
    lines.extend(
        [
            "",
            "## Continuity checks",
            "- [ ] Characters match Canon files",
            "- [ ] Timeline matches Canon timeline",
            "- [ ] New canon facts logged in CANON-CHANGELOG.md",
            "",
        ]
    )
    return "\n".join(lines) + "\n"


class TestContinuityCheck(unittest.TestCase):
    def make_repo(self, issues):
        temp = tempfile.TemporaryDirectory(prefix="b65-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        if issues is not None:
            (root / "script").mkdir()
            for name, text in issues.items():
                folder = root / "script" / name
                folder.mkdir()
                (folder / "script.md").write_text(text, encoding="utf-8")
        return root

    @staticmethod
    def run_check(root, args=()):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_clean_repo_prints_ok_summary(self):
        issues = {
            "issue-01": script_text(
                "TEST FIXTURE ONLY. TestAlpha waits.",
                ["- Role: TestAlpha = pilot"],
            ),
            "issue-02": script_text(
                "TEST FIXTURE ONLY. TestAlpha returns.",
                ["- Role: TestAlpha = pilot"],
            ),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout,
            "ok (1 names checked, 0 duplicates, 0 role gaps)\n",
        )
        self.assertEqual(result.stderr, "")

    def test_duplicate_spelling_prints_exact_error_and_exits_one(self):
        issues = {
            "issue-01": script_text("TEST FIXTURE ONLY. TestAlpha waits."),
            "issue-02": script_text("TEST FIXTURE ONLY. TestAlphaa waits."),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: TestAlpha also appears as TestAlphaa in "
            "script/issue-02/script.md:9. Pick one spelling.",
            result.stdout,
        )
        self.assertNotIn("ok (", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_case_only_difference_is_an_error(self):
        issues = {
            "issue-01": script_text("TEST FIXTURE ONLY. TestAlpha waits."),
            "issue-02": script_text("TEST FIXTURE ONLY. TESTALPHA waits."),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: TestAlpha also appears as TESTALPHA in "
            "script/issue-02/script.md:9. Pick one spelling.",
            result.stdout,
        )

    def test_lowercase_spelling_difference_is_an_error(self):
        issues = {
            "issue-01": script_text("TEST FIXTURE ONLY. TestAlpha waits."),
            "issue-02": script_text("TEST FIXTURE ONLY. testalpha waits."),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("TestAlpha also appears as testalpha", result.stdout)
        self.assertIn("Pick one spelling.", result.stdout)

    def test_hyphen_difference_is_an_error(self):
        issues = {
            "issue-01": script_text("TEST FIXTURE ONLY. TestAlpha waits."),
            "issue-02": script_text("TEST FIXTURE ONLY. Test-Alpha waits."),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: TestAlpha also appears as Test-Alpha in "
            "script/issue-02/script.md:9. Pick one spelling.",
            result.stdout,
        )

    def test_role_gap_prints_exact_warning_and_exits_zero(self):
        issues = {
            "issue-01": script_text(
                "TEST FIXTURE ONLY. TestPilot (pilot) waits."
            ),
            "issue-02": script_text("TEST FIXTURE ONLY. TestPilot waits."),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout,
            "Warning: TestPilot has no role in script/issue-02/script.md. "
            "Other issues give it pilot.\n",
        )
        self.assertNotIn("Error:", result.stdout)
        self.assertNotIn("ok (", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_dialogue_speaker_is_a_role(self):
        issues = {
            "issue-01": script_text(
                "TEST FIXTURE ONLY. TestAlpha waits.\n"
                "- Dialogue (TestAlpha): TEST FIXTURE ONLY line."
            ),
            "issue-02": script_text("TEST FIXTURE ONLY. TestAlpha waits."),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Warning: TestAlpha has no role in script/issue-02/script.md. "
            "Other issues give it speaker.",
            result.stdout,
        )

    def test_canon_name_is_left_alone(self):
        issue_one = script_text(
            "TEST FIXTURE ONLY. TestCanon waits.",
            ["- Role: TestCanon = guide"],
        ).replace(
            "Canon references (character and faction IDs): none",
            "Canon references (character and faction IDs): TestCanon",
        )
        issue_two = script_text("TEST FIXTURE ONLY. Test-Canon waits.")
        root = self.make_repo(
            {"issue-01": issue_one, "issue-02": issue_two}
        )
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Error:", result.stdout)
        self.assertNotIn("Warning:", result.stdout)
        self.assertTrue(
            result.stdout.startswith("ok ("), result.stdout
        )

    def test_ordinary_words_and_possessives_do_not_false_positive(self):
        issues = {
            "issue-01": script_text(
                "TEST FIXTURE ONLY. Low light and low sound. "
                "Like a cup. Photo-real, photo-real. Nephra's hand.",
                ["- Role: Nephra = seer"],
            )
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Error:", result.stdout)
        self.assertNotIn("Warning:", result.stdout)
        self.assertTrue(result.stdout.startswith("ok ("), result.stdout)

    def test_real_two_spelling_name_still_fails(self):
        issues = {
            "issue-01": script_text("TEST FIXTURE ONLY. Vacua waits."),
            "issue-02": script_text("TEST FIXTURE ONLY. Vacuaa waits."),
        }
        root = self.make_repo(issues)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: Vacua also appears as Vacuaa in "
            "script/issue-02/script.md:9. Pick one spelling.",
            result.stdout,
        )

    def test_empty_repo_prints_ok_line(self):
        for issues in (None, {}):
            with self.subTest(issues=issues):
                root = self.make_repo(issues)
                result = self.run_check(root)
                self.assertEqual(
                    result.returncode, 0, result.stdout + result.stderr
                )
                self.assertEqual(
                    result.stdout,
                    "ok (0 names checked, 0 duplicates, 0 role gaps)\n",
                )
                self.assertEqual(result.stderr, "")

    def test_exit_codes_both_ways_and_help(self):
        clean_root = self.make_repo(
            {"issue-01": script_text("TEST FIXTURE ONLY. TestAlpha waits.")}
        )
        clean = self.run_check(clean_root)
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        broken_root = self.make_repo(
            {
                "issue-01": script_text("TEST FIXTURE ONLY. TestAlpha waits."),
                "issue-02": script_text("TEST FIXTURE ONLY. Test-Alpha waits."),
            }
        )
        broken = self.run_check(broken_root)
        self.assertEqual(broken.returncode, 1, broken.stdout + broken.stderr)
        help_result = self.run_check(clean_root, ("--help",))
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage: python scripts/continuity_check.py", help_result.stdout)
        bad = self.run_check(clean_root, ("--bogus",))
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertTrue(bad.stdout.startswith("Error: "), bad.stdout)

    def test_duplicate_and_role_gap_report_both_lines(self):
        issue_one = script_text(
            "TEST FIXTURE ONLY. TestAlpha waits. TestPilot (pilot) waits."
        )
        issue_two = script_text(
            "TEST FIXTURE ONLY. Test-Alpha waits with TestPilot."
        )
        root = self.make_repo(
            {"issue-01": issue_one, "issue-02": issue_two}
        )
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: TestAlpha also appears as Test-Alpha in "
            "script/issue-02/script.md:9. Pick one spelling.",
            result.stdout,
        )
        self.assertIn(
            "Warning: TestPilot has no role in script/issue-02/script.md. "
            "Other issues give it pilot.",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
