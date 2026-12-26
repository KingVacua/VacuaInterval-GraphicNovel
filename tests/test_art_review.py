"""Tests for scripts/art_review.py, the missing panel art report."""

import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "art_review.py"
REPORT = Path("docs") / "art-review" / "missing-panels.md"


def make_png(width, height):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    raw = (b"\x00" + b"\x00" * width) * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def make_script(issue, pages):
    lines = [
        f"# Issue {issue}: TEST FIXTURE ONLY - NOT STORY TEXT",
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


class TestArtReview(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        (root / "panels").mkdir()
        (root / "spec").mkdir()
        for name in ("panel_rules.json", "print_rules.json"):
            (root / "spec" / name).write_bytes(
                (REPO / "spec" / name).read_bytes()
            )
        return root

    @staticmethod
    def add_issue(root, issue, pages):
        folder = root / "script" / issue
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            make_script(issue, pages), encoding="utf-8"
        )

    @staticmethod
    def add_art(root, issue, panel_index, stage="inks", subfolder=None):
        folder = root / "panels" / issue
        if subfolder:
            folder = folder / subfolder
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{issue}_p{panel_index:02d}_{stage}.png"
        (folder / name).write_bytes(b"TEST FIXTURE ONLY")

    @staticmethod
    def add_png(root, issue, panel_index, width, height, stage="inks"):
        folder = root / "panels" / issue
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{issue}_p{panel_index:02d}_{stage}.png"
        (folder / name).write_bytes(make_png(width, height))

    @staticmethod
    def run_review(root, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def write_report(self, root):
        result = self.run_review(root, "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return (root / REPORT).read_text(encoding="utf-8")

    def test_fully_present_issue_reports_zero_missing(self):
        root = self.make_repo()
        self.add_issue(root, "issue-01", [2, 1])
        self.add_art(root, "issue-01", 1, "inks")
        self.add_art(root, "issue-01", 2, "pencils", subfolder="pencils")
        self.add_art(root, "issue-01", 3, "colors")
        result = self.run_review(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("Issue 01 (issue-01)", result.stdout)
        self.assertIn("Missing panels: 0", result.stdout)
        self.assertIn("Total missing panels: 0", result.stdout)
        self.assertNotIn("needs", result.stdout)
        self.assertNotIn("ZZZ_STORY_TOKEN", result.stdout)

    def test_partly_missing_issue_lists_page_panel_size_and_count(self):
        root = self.make_repo()
        self.add_issue(root, "issue-02", [2, 4])
        self.add_art(root, "issue-02", 1, "inks")
        self.add_art(root, "issue-02", 3, "inks")
        self.add_art(root, "issue-02", 5, "flats")
        self.add_art(root, "issue-02", 6, "colors")
        result = self.run_review(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn(
            "  Page 1 Panel 2 (panel p02): needs 1632 x 1224 pixels",
            result.stdout,
        )
        self.assertIn(
            "  Page 2 Panel 2 (panel p04): needs 1048 x 786 pixels",
            result.stdout,
        )
        self.assertIn("Missing panels: 2", result.stdout)
        self.assertIn("Total missing panels: 2", result.stdout)
        self.assertNotIn("panel p01): needs", result.stdout)
        self.assertNotIn("panel p03): needs", result.stdout)
        self.assertNotIn("panel p05): needs", result.stdout)
        self.assertNotIn("panel p06): needs", result.stdout)

    def test_issue_with_no_art_lists_every_panel(self):
        root = self.make_repo()
        self.add_issue(root, "issue-03", [1, 2])
        result = self.run_review(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn(
            "  Page 1 Panel 1 (panel p01): needs 3384 x 2538 pixels",
            result.stdout,
        )
        self.assertIn(
            "  Page 2 Panel 1 (panel p02): needs 1632 x 1224 pixels",
            result.stdout,
        )
        self.assertIn(
            "  Page 2 Panel 2 (panel p03): needs 1632 x 1224 pixels",
            result.stdout,
        )
        self.assertIn("Missing panels: 3", result.stdout)
        self.assertIn("Total missing panels: 3", result.stdout)

    def test_total_adds_up_across_issues_in_order(self):
        root = self.make_repo()
        self.add_issue(root, "issue-01", [1])
        self.add_art(root, "issue-01", 1, "inks")
        self.add_issue(root, "issue-02", [2])
        self.add_art(root, "issue-02", 1, "inks")
        self.add_issue(root, "issue-03", [1, 2])
        result = self.run_review(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        lines = result.stdout.splitlines()
        issue_lines = [line for line in lines if line.startswith("Issue ")]
        self.assertEqual(
            issue_lines,
            [
                "Issue 01 (issue-01)",
                "Issue 02 (issue-02)",
                "Issue 03 (issue-03)",
            ],
        )
        self.assertEqual(
            [line for line in lines if "Missing panels:" in line],
            [
                "  Missing panels: 0",
                "  Missing panels: 1",
                "  Missing panels: 3",
            ],
        )
        self.assertEqual(lines[-1], "Total missing panels: 4")

    def test_write_marks_present_panel_and_missing_counts(self):
        root = self.make_repo()
        self.add_issue(root, "issue-01", [2])
        self.add_png(root, "issue-01", 1, 1632, 1224)
        text = self.write_report(root)
        self.assertIn(
            "| issue-01 | 1 | p01 | 1632 x 1224 | present |", text
        )
        self.assertIn(
            "| issue-01 | 1 | p02 | 1632 x 1224 | missing |", text
        )
        self.assertIn("\n| issue-01 | 1 |\n", text)
        self.assertIn("\n| Total | 1 |\n", text)

    def test_write_marks_wrong_size_as_bad_size(self):
        root = self.make_repo()
        self.add_issue(root, "issue-01", [2])
        self.add_png(root, "issue-01", 1, 1600, 1200)
        text = self.write_report(root)
        self.assertIn(
            "| issue-01 | 1 | p01 | 1632 x 1224 | bad size |", text
        )
        self.assertIn(
            "| issue-01 | 1 | p02 | 1632 x 1224 | missing |", text
        )

    def test_write_marks_non_image_as_bad_format(self):
        root = self.make_repo()
        self.add_issue(root, "issue-01", [2])
        self.add_art(root, "issue-01", 1, "inks")
        text = self.write_report(root)
        self.assertIn(
            "| issue-01 | 1 | p01 | 1632 x 1224 | bad format |", text
        )

    def test_check_fails_when_committed_list_is_stale(self):
        root = self.make_repo()
        self.add_issue(root, "issue-01", [2])
        self.write_report(root)
        result = self.run_review(root, "--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("is up to date", result.stdout)
        report = root / REPORT
        report.write_text(
            report.read_text(encoding="utf-8").replace(
                "| issue-01 | 1 | p01 | 1632 x 1224 | missing |",
                "| issue-01 | 1 | p01 | 1632 x 1224 | present |",
            ),
            encoding="utf-8",
        )
        result = self.run_review(root, "--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("docs/art-review/missing-panels.md", result.stdout)
        self.assertIn("is out of date", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_check_fails_when_art_changes_after_write(self):
        root = self.make_repo()
        self.add_issue(root, "issue-01", [2])
        self.write_report(root)
        self.add_png(root, "issue-01", 1, 1632, 1224)
        result = self.run_review(root, "--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("is out of date", result.stdout)


if __name__ == "__main__":
    unittest.main()
