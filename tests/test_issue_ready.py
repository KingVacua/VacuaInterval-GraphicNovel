"""Tests for scripts/issue_ready.py, the one-issue readiness report."""

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
import shutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import run_python_script  # noqa: E402

REPO = Path(__file__).resolve().parents[1]

CLEAN_SCRIPT = """# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 4
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. This is fake test text, not story text and not canon.

## Page 1
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY fake caption.
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake line one.
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shape: half width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake line two.
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 2
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action three.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 3
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action four.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 4
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action five.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

CLEAN_LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Captions: TEST FIXTURE ONLY fake caption.
- Balloons: TEST FIXTURE ONLY fake line one.

### Panel 2
- Balloons: TEST FIXTURE ONLY fake line two.
"""

CANON_FILES = {
    "README.md": "# VacuaInterval Canon\n",
    "characters/_TEMPLATE.md": "# Character Name\n\nCanon ID: CHR-000\n",
    "characters/vacua.md": "# Vacua\n\nCanon ID: CHR-001\n",
    "factions/README.md": "# Factions\n",
    "factions/ashen.md": "# Ashen\n",
}


def make_jpeg(width, height, components=3):
    payload = struct.pack(">BHHB", 8, height, width, components)
    payload += b"".join(
        struct.pack(">BBB", index + 1, 0x11, 0) for index in range(components)
    )
    sof = b"\xff\xc0" + struct.pack(">H", len(payload) + 2) + payload
    return b"\xff\xd8" + sof + b"\xff\xd9"


PASS_PAGE = make_jpeg(2063, 3132)


def write_baseline(root, entries=("characters/vacua.md", "factions/ashen.md")):
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    data = {
        "generated_at": "2026-12-19",
        "source_urls": {
            "KingVacua/VacuaInterval": "https://example.invalid/book.zip",
            "KingVacua/VacuaInterval-Canon": "https://example.invalid/canon.zip",
        },
    }
    for entry in entries:
        data[f"KingVacua/VacuaInterval-Canon/{entry}"] = "a" * 64
    (docs / "CANON-BASELINE.json").write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


class TestIssueReady(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def make_repo(self):
        base = self.make_temp()
        root = base / "repo"
        root.mkdir()
        shutil.copytree(
            REPO / "scripts",
            root / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", root / "spec")
        shutil.copy2(REPO / "roles.json", root / "roles.json")
        (root / "script" / "issue-01").mkdir(parents=True)
        (root / "script" / "issue-01" / "script.md").write_text(
            CLEAN_SCRIPT, encoding="utf-8"
        )
        (root / "lettering").mkdir()
        (root / "lettering" / "issue-01.md").write_text(
            CLEAN_LETTERING, encoding="utf-8"
        )
        (root / "panels").mkdir()
        (root / "story-bible").mkdir()
        write_baseline(root)
        pages = root / "pages" / "issue-01"
        pages.mkdir(parents=True)
        for index in range(1, 5):
            (pages / f"page-{index:02d}.jpg").write_bytes(PASS_PAGE)
        archive = base / "canon.zip"
        with zipfile.ZipFile(archive, "w") as zip_file:
            for rel, content in sorted(CANON_FILES.items()):
                zip_file.writestr(
                    f"VacuaInterval-Canon-main/{rel}", content
                )
        return root, archive

    @staticmethod
    def run_ready(root, archive, *args, env_extra=None, timeout=90):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["CANON_ARCHIVE_URL"] = archive.as_uri()
        if env_extra:
            env.update(env_extra)
        return run_python_script(
            root / "scripts" / "issue_ready.py",
            root,
            args=args,
            env=env,
        )

    @staticmethod
    def lines(result):
        return [line for line in result.stdout.splitlines() if line.strip()]

    def assert_one_error(self, result, needle):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn(needle, lines[0])
        self.assertNotIn("Issue issue-01 readiness", result.stdout)
        self.assertNotIn("Result:", result.stdout)

    def test_clean_issue_is_ready_and_report_can_be_written(self):
        root, archive = self.make_repo()
        result = self.run_ready(
            root, archive, "--issue", "issue-01", "--report", "build/ready.txt"
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertEqual(lines[0], "Issue issue-01 readiness")
        expected = (
            "script: ready: script/issue-01/script.md passes the issue script "
            "check",
            "panel spec: ready: layout sheet built for 4 pages",
            "dialogue budget: ready: all panels are within the 30-word budget",
            "page images: ready: 4 page images pass the print check",
            "pages: ready: 4/4 page images match the layout sheet",
            "print rules: ready: spec/print_rules.json and "
            "spec/panel_rules.json pass the print rules check",
            "lettering: ready: lettering/issue-01.md matches the script",
            "canon references: ready: all canon references match "
            "KingVacua/VacuaInterval-Canon",
            "canon: ready: all canon names have a baseline entry",
            "backup: ready: backup round trip is identical",
            "Result: ready",
        )
        for line in expected:
            self.assertIn(line, lines)
        self.assertNotIn("not ready", result.stdout)
        self.assertNotIn("unknown", result.stdout)
        self.assertEqual(len([l for l in lines if ": " in l and not l.startswith("Issue ")]), 11)
        report = root / "build" / "ready.txt"
        self.assertTrue(report.is_file())
        self.assertEqual(report.read_text(encoding="utf-8"), result.stdout)

    def test_not_ready_issue_still_reports_every_item(self):
        root, archive = self.make_repo()
        (root / "lettering" / "issue-01.md").unlink()
        result = self.run_ready(root, archive, "--issue", "issue-01")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertIn(
            "lettering: not ready: lettering/issue-01.md: issue-01 page 1 "
            "panel 1: missing lettering entry",
            result.stdout,
        )
        for item in (
            "script: ready:",
            "panel spec: ready:",
            "dialogue budget: ready:",
            "page images: ready:",
            "pages: ready:",
            "print rules: ready:",
            "canon references: ready:",
            "canon: ready:",
            "backup: ready:",
        ):
            self.assertTrue(any(line.startswith(item) for line in lines), item)
        self.assertIn(
            "Result: not ready: first missing is lettering: "
            "lettering/issue-01.md: issue-01 page 1 panel 1: missing lettering "
            "entry",
            result.stdout,
        )

    def test_unknown_item_reads_unknown_and_others_still_report(self):
        root, archive = self.make_repo()
        missing = root.parent / "missing-canon.zip"
        result = self.run_ready(
            root,
            missing,
            "--issue",
            "issue-01",
            env_extra={"CANON_ARCHIVE_URL": missing.as_uri()},
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertTrue(
            any(
                line.startswith(
                    "canon references: unknown: canon source cannot be reached:"
                )
                for line in lines
            ),
            result.stdout,
        )
        self.assertIn(
            "backup: ready: backup round trip is identical", lines
        )
        self.assertIn("Result: unknown: first unknown is canon references:", result.stdout)
        self.assertNotIn("Traceback", text)

    def test_missing_checker_reads_unknown_and_others_still_report(self):
        root, archive = self.make_repo()
        (root / "scripts" / "backup_roundtrip_check.py").unlink()
        result = self.run_ready(root, archive, "--issue", "issue-01")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertIn(
            "backup: unknown: scripts/backup_roundtrip_check.py is missing",
            lines,
        )
        self.assertIn("script: ready:", result.stdout)
        self.assertIn("print rules: ready:", result.stdout)

    def test_pages_short_of_layout_sheet_is_not_ready(self):
        root, archive = self.make_repo()
        (root / "pages" / "issue-01" / "page-04.jpg").unlink()
        result = self.run_ready(root, archive, "--issue", "issue-01")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "pages: not ready: 3/4 page images: page count differs: "
            "3 found, 4 expected",
            result.stdout,
        )

    def test_pages_folder_missing_or_empty_is_not_ready(self):
        root, archive = self.make_repo()
        shutil.rmtree(root / "pages" / "issue-01")
        result = self.run_ready(root, archive, "--issue", "issue-01")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "pages: not ready: 0/4 page images: "
            "pages/issue-01 is not found",
            result.stdout,
        )

        root, archive = self.make_repo()
        for index in range(1, 5):
            (root / "pages" / "issue-01" / f"page-{index:02d}.jpg").unlink()
        result = self.run_ready(root, archive, "--issue", "issue-01")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "pages: not ready: 0/4 page images: "
            "pages/issue-01 has no page images",
            result.stdout,
        )

    def test_canon_name_missing_from_baseline_is_not_ready(self):
        root, archive = self.make_repo()
        script = root / "script" / "issue-01" / "script.md"
        script.write_text(
            script.read_text(encoding="utf-8").replace(
                "Canon references (character and faction IDs): none",
                "Canon references (character and faction IDs): vacua",
            ),
            encoding="utf-8",
        )
        write_baseline(root, entries=("factions/ashen.md",))
        result = self.run_ready(root, archive, "--issue", "issue-01")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("canon references: ready:", result.stdout)
        self.assertIn(
            "canon: not ready: canon name 'vacua' is missing from "
            "docs/CANON-BASELINE.json",
            result.stdout,
        )
        self.assertIn(
            "Result: not ready: first missing is canon: canon name 'vacua' "
            "is missing from docs/CANON-BASELINE.json",
            result.stdout,
        )

        write_baseline(root)
        result = self.run_ready(root, archive, "--issue", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "canon: ready: all canon names have a baseline entry",
            result.stdout,
        )

    def test_refuses_unknown_issue_name(self):
        root, archive = self.make_repo()
        result = self.run_ready(root, archive, "--issue", "issue-99")
        self.assert_one_error(result, "unknown issue 'issue-99'")
        self.assertIn("script/issue-99 is not found", result.stdout)

    def test_refuses_issue_folder_with_no_script(self):
        root, archive = self.make_repo()
        (root / "script" / "issue-02").mkdir()
        result = self.run_ready(root, archive, "--issue", "issue-02")
        self.assert_one_error(
            result, "script/issue-02/script.md is not found"
        )

    def test_refuses_symlink_and_outside_paths(self):
        root, archive = self.make_repo()
        outside = self.make_temp()
        outside_script = outside / "script.md"
        outside_script.write_text(CLEAN_SCRIPT, encoding="utf-8")
        (root / "script" / "issue-03").symlink_to(outside)
        result = self.run_ready(root, archive, "--issue", "issue-03")
        self.assert_one_error(
            result, "script/issue-03: path is a symlink"
        )

        (root / "script" / "issue-04").mkdir()
        (root / "script" / "issue-04" / "script.md").symlink_to(
            outside_script
        )
        result = self.run_ready(root, archive, "--issue", "issue-04")
        self.assert_one_error(
            result, "script/issue-04/script.md: path is a symlink"
        )

        for raw in ("../outside", str(outside / "issue")):
            with self.subTest(raw=raw):
                result = self.run_ready(root, archive, "--issue", raw)
                self.assert_one_error(result, "path is outside the repository")

        link = root / "lettering" / "issue-05.md"
        (root / "script" / "issue-05").mkdir()
        (root / "script" / "issue-05" / "script.md").write_text(
            CLEAN_SCRIPT.replace("issue-01", "issue-05"),
            encoding="utf-8",
        )
        link.symlink_to(outside / "lettering.md")
        result = self.run_ready(root, archive, "--issue", "issue-05")
        self.assert_one_error(
            result, "lettering/issue-05.md: path is a symlink"
        )

    def test_refuses_report_it_cannot_write(self):
        root, archive = self.make_repo()
        (root / "out").mkdir()
        result = self.run_ready(
            root, archive, "--issue", "issue-01", "--report", "out"
        )
        self.assert_one_error(result, "cannot write report out")

        outside = self.make_temp()
        target = outside / "report.txt"
        link = root / "report.txt"
        link.symlink_to(target)
        result = self.run_ready(
            root, archive, "--issue", "issue-01", "--report", "report.txt"
        )
        self.assert_one_error(result, "report.txt: path is a symlink")
        self.assertFalse(target.exists())

        result = self.run_ready(
            root,
            archive,
            "--issue",
            "issue-01",
            "--report",
            str(outside / "report.txt"),
        )
        self.assert_one_error(result, "path is outside the repository")
        self.assertFalse((outside / "report.txt").exists())

    def test_all_names_first_missing_for_each_issue(self):
        root, archive = self.make_repo()
        (root / "script" / "issue-02").mkdir()
        (root / "script" / "issue-02" / "script.md").write_text(
            CLEAN_SCRIPT.replace("issue-01", "issue-02"), encoding="utf-8"
        )
        pages = root / "pages" / "issue-02"
        pages.mkdir()
        for index in range(1, 5):
            (pages / f"page-{index:02d}.jpg").write_bytes(PASS_PAGE)
        result = self.run_ready(root, archive, "--all")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 2, result.stdout)
        self.assertEqual(lines[0], "issue-01: ready")
        self.assertTrue(
            lines[1].startswith(
                "issue-02: not ready: first missing is lettering: "
                "lettering/issue-02.md: issue-02 page 1 panel 1: missing "
                "lettering entry"
            ),
            result.stdout,
        )

    def test_all_exit_zero_when_every_issue_is_ready(self):
        root, archive = self.make_repo()
        result = self.run_ready(root, archive, "--all")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "issue-01: ready")

    def test_help_and_bad_arguments(self):
        root, archive = self.make_repo()
        help_result = self.run_ready(root, archive, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage", help_result.stdout)
        self.assertEqual(help_result.stderr, "")
        for args in (
            ("--bogus",),
            ("--issue",),
            ("--report",),
            (),
            ("--issue", "issue-01", "--all"),
            ("--help", "--bogus"),
        ):
            with self.subTest(args=args):
                result = self.run_ready(root, archive, *args)
                self.assert_one_error(result, "Error:"[7:])


if __name__ == "__main__":
    unittest.main()
