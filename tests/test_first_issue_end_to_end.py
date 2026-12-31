"""End-to-end test for docs/FIRST-ISSUE.md on a throwaway copy."""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import run_python_script, write_support  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
CHILD_ENV = "FIRST_ISSUE_E2E_CHILD"

BOOK_ARCHIVE_PATHS = (
    "canon/BRAIN.md",
    "canon/BOOK-VACUA-TRUSTED-INJECTIONS.md",
    "projects/BOOK-VACUA/WORKING-BIBLE.md",
    "projects/BOOK-VACUA/LIVING-WORLD-AND-DIVINITY-ADDENDUM.md",
    "projects/BOOK-VACUA/THREE-PRESENCES-ADDENDUM.md",
    "projects/BOOK-VACUA/FITTER-AND-CHARACTER-ECOSYSTEM-ADDENDUM-20261118.md",
    "projects/BOOK-VACUA/BLACK-ARMY-AND-VHAEROK-ADDENDUM-20261121.md",
    "projects/BOOK-VACUA/HELENA-ARC-RECOVERY-20261031.md",
    "projects/BOOK-VACUA/HILT-LORE-RECOVERY.md",
    "projects/BOOK-VACUA/NEPHRA-RECOVERY-20261031.md",
    "projects/BOOK-VACUA/RHORIC-DEVELOPMENT-AND-ESCAPE-20261031.md",
    "projects/BOOK-VACUA/WORLD-INTEGRATION-20261031.md",
    "projects/BOOK-VACUA/WORKING-BIBLE-HILT-CONFLICT.md",
    "contexts/BOOK-VACUA/INDEX.md",
)

CANON_ARCHIVE_PATHS = (
    "README.md",
    "BOUNDARIES.md",
    "characters/_TEMPLATE.md",
    "factions/README.md",
    "CANON-CHANGELOG.md",
    "roles.json",
)

CANON_ROLES = {
    "roles": {
        "founder": {"title": "Owner", "perms": ["*"]},
        "writer": {"title": "Writer", "perms": ["lore.propose"]},
        "game_designer": {"title": "Game Designer", "perms": ["repo.read"]},
        "artist": {"title": "Visual Artist", "perms": ["style.propose"]},
        "guest": {"title": "Observer", "perms": ["repo.read"]},
    },
    "members": {"FixtureOwner": {"role": "founder"}},
}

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

FAKE_SCRIPT = """# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 4
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. This is fake test text, not story text and not canon.

## Page 1
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY fake caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake dialogue line.
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 2
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action three.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action four.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 3
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action five.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action six.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 4
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action seven.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action eight.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

FAKE_LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Captions: TEST FIXTURE ONLY fake caption.

### Panel 2
- Balloons: TEST FIXTURE ONLY fake dialogue line.
"""


class TestFirstIssueEndToEnd(unittest.TestCase):
    def setUp(self):
        if os.environ.get(CHILD_ENV) == "1":
            self.skipTest("nested end-to-end run")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        shutil.copytree(
            REPO,
            self.repo,
            ignore=shutil.ignore_patterns(
                ".git", "build", "__pycache__", "*.pyc"
            ),
        )
        for issue in ("issue-01", "issue-02", "issue-03"):
            for rel in (
                f"script/{issue}",
                f"panels/{issue}",
                f"lettering/{issue}.md",
                f"poses/{issue}.json",
                f"scenes/{issue}.json",
                f"scenes/{issue}-prompts.md",
                f"docs/art-review/{issue}.json",
            ):
                path = self.repo / rel
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
        self.run_git("init", "-q")
        self.run_git("add", "-A")
        self.book_archive = self.base / "book.zip"
        self.canon_archive = self.base / "canon.zip"
        self.write_archive(
            self.book_archive,
            "VacuaInterval-main",
            {path: "placeholder\n" for path in BOOK_ARCHIVE_PATHS},
        )
        canon_files = {
            path: "placeholder\n" for path in CANON_ARCHIVE_PATHS
        }
        canon_files["roles.json"] = json.dumps(CANON_ROLES)
        self.write_archive(
            self.canon_archive,
            "VacuaInterval-Canon-main",
            canon_files,
        )

    def run_git(self, *args):
        subprocess.run(
            ["git", *args],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        )

    @staticmethod
    def write_archive(path, prefix, files):
        with zipfile.ZipFile(path, "w") as archive:
            for rel, content in files.items():
                archive.writestr(f"{prefix}/{rel}", content)

    def env(self, **extra):
        env = os.environ.copy()
        env["CANON_ARCHIVE_URL"] = self.canon_archive.as_uri()
        env["VACUAINTERVAL_ARCHIVE_URL"] = self.book_archive.as_uri()
        env[CHILD_ENV] = "1"
        env.update(extra)
        return env

    def run_script(self, *args, env=None):
        script = self.repo / args[0]
        run_env = env or self.env()
        run_env["PYTHONDONTWRITEBYTECODE"] = "1"
        return run_python_script(
            script,
            self.repo,
            args=tuple(args[1:]),
            env=run_env,
        )

    def prepare_passing_issue(self):
        result = self.run_script("scripts/new_issue.py", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("NEW ISSUE: issue-01 ready: 2 files written", result.stdout)
        script = self.repo / "script" / "issue-01" / "script.md"
        script.write_text(FAKE_SCRIPT, encoding="utf-8")
        panels = self.repo / "panels" / "issue-01"
        panels.mkdir(parents=True, exist_ok=True)
        png = make_png(1632, 1224)
        for index in range(1, 9):
            (panels / f"issue-01_p{index:02d}_inks.png").write_bytes(png)
        (self.repo / "lettering" / "issue-01.md").write_text(
            FAKE_LETTERING, encoding="utf-8"
        )
        write_support(self.repo, "issue-01", FAKE_SCRIPT)
        result = self.run_script("scripts/art_review.py", "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_script("scripts/art_queue.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_script("scripts/art_drift.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_script("scripts/art_record_fault_scan.py", "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_script("scripts/art_repair_queue.py", "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_script("scripts/art_character_check.py", "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_script("scripts/art_answer_sheet.py", "--write")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.run_git("add", "-A")

    def assert_check_fails(self, result, *needles):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for needle in needles:
            self.assertIn(needle, result.stdout)

    def test_walkthrough_passes_on_empty_copy(self):
        self.prepare_passing_issue()

        check = self.run_script(
            "scripts/check_all.py",
            env=self.env(CHECK_ALL_SKIP_TESTS="1"),
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("SKIP tests (CHECK_ALL_SKIP_TESTS=1)", check.stdout)
        self.assertNotIn("PASS tests", check.stdout)
        pass_names = [
            line[5:].strip()
            for line in check.stdout.splitlines()
            if line.startswith("PASS ")
        ]
        self.assertEqual(len(pass_names), 14, check.stdout)
        self.assertIn(
            "OK: 14 of 15 checks passed "
            "(tests skipped by CHECK_ALL_SKIP_TESTS=1)",
            check.stdout,
        )

        preview = self.run_script("scripts/build_preview.py")
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertIn("Built build/issue-01.html", preview.stdout)
        html = (self.repo / "build" / "issue-01.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("TEST FIXTURE ONLY fake action one.", html)
        self.assertIn("TEST FIXTURE ONLY fake dialogue line.", html)

        summary = self.run_script("scripts/book_summary.py")
        self.assertEqual(summary.returncode, 0, summary.stdout + summary.stderr)
        self.assertIn(
            "Summary: 1 issue, 4 pages, 8 panels scripted, "
            "8 panels with art, 2 panels with lettering.",
            summary.stdout,
        )

    def test_panel_number_gap_fails_issue_script_check(self):
        self.prepare_passing_issue()
        script = self.repo / "script" / "issue-01" / "script.md"
        script.write_text(
            script.read_text(encoding="utf-8").replace(
                "### Panel 2", "### Panel 3", 1
            ),
            encoding="utf-8",
        )
        result = self.run_script("scripts/issue_script_check.py")
        self.assert_check_fails(
            result,
            "script/issue-01/script.md",
            "panel number gap: expected panel 2, found panel 3",
        )

    def test_missing_panel_image_fails_art_check(self):
        self.prepare_passing_issue()
        (self.repo / "panels" / "issue-01" / "issue-01_p02_inks.png").unlink()
        result = self.run_script("scripts/art_check.py")
        self.assert_check_fails(
            result,
            "panels/issue-01",
            "issue-01 page 1 panel 2",
            "missing panel image",
            "p02",
        )

    def test_extra_lettering_entry_fails_lettering_check(self):
        self.prepare_passing_issue()
        lettering = self.repo / "lettering" / "issue-01.md"
        lettering.write_text(
            lettering.read_text(encoding="utf-8")
            + "\n### Panel 9\n- Balloons: TEST FIXTURE ONLY fake extra.\n",
            encoding="utf-8",
        )
        result = self.run_script("scripts/lettering_check.py")
        self.assert_check_fails(
            result,
            "lettering/issue-01.md",
            "issue-01 page 1 panel 9",
            "extra lettering entry",
            "panel does not exist in script",
        )

    def test_made_up_canon_reference_fails_canon_ref_check(self):
        self.prepare_passing_issue()
        script = self.repo / "script" / "issue-01" / "script.md"
        script.write_text(
            script.read_text(encoding="utf-8").replace(
                "Canon references (character and faction IDs): none",
                "Canon references (character and faction IDs): CHR-999",
            ),
            encoding="utf-8",
        )
        result = self.run_script("scripts/canon_ref_check.py")
        self.assert_check_fails(
            result,
            "script/issue-01/script.md",
            "issue-01",
            "canon reference 'CHR-999' does not exist in "
            "KingVacua/VacuaInterval-Canon",
        )

    def test_missing_role_name_fails_roles_check(self):
        self.prepare_passing_issue()
        result = self.run_script(
            "scripts/roles_check.py",
            "--actor",
            "MissingFixtureName",
            "script/issue-01/script.md",
        )
        self.assert_check_fails(
            result,
            "roles.json",
            "member 'MissingFixtureName' is not listed (missing role)",
        )


if __name__ == "__main__":
    unittest.main()
