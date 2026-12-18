"""Tests for scripts/write_status.py, the self-writing status page."""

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

REPO = Path(__file__).resolve().parents[1]
SCRIPT = "scripts/write_status.py"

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
    "members": {"KingVacua": {"role": "founder"}},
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
Page count: 2
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. This is fake test text, not story text and not canon.

## Page 1
### Panel 1
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY fake caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake dialogue line.
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 2
### Panel 1
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action three.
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


class TestWriteStatus(unittest.TestCase):
    def setUp(self):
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
        for pattern in (
            "script/issue-*",
            "panels/issue-*",
            "lettering/issue-*.md",
        ):
            for path in self.repo.glob(pattern):
                if path.is_dir():
                    shutil.rmtree(path)
                else:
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
        canon_files = {path: "placeholder\n" for path in CANON_ARCHIVE_PATHS}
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
        for key in (
            "CANON_REPO_PATH",
            "CANON_CLONE",
            "CANON_PATH",
            "CANON_DIR",
            "CANON_LIVE_PATH",
            "STATUS_INCLUDE_TESTS",
        ):
            env.pop(key, None)
        env["CANON_ARCHIVE_URL"] = self.canon_archive.as_uri()
        env["VACUAINTERVAL_ARCHIVE_URL"] = self.book_archive.as_uri()
        env.update(extra)
        return env

    def run_status(self, *args, env=None):
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            cwd=self.repo,
            env=env or self.env(),
            capture_output=True,
            text=True,
            check=False,
        )

    def status_path(self):
        return self.repo / "docs" / "STATUS.md"

    def read_status(self):
        return self.status_path().read_text(encoding="utf-8")

    def add_fake_issue(self):
        issue_dir = self.repo / "script" / "issue-01"
        issue_dir.mkdir()
        (issue_dir / "script.md").write_text(FAKE_SCRIPT, encoding="utf-8")
        panels_dir = self.repo / "panels" / "issue-01"
        panels_dir.mkdir(parents=True)
        for index in (1, 2, 3):
            size = (1632, 1224) if index in (1, 2) else (3384, 2538)
            (panels_dir / f"issue-01_p{index:02d}_inks.png").write_bytes(
                make_png(*size)
            )
        (self.repo / "lettering" / "issue-01.md").write_text(
            FAKE_LETTERING, encoding="utf-8"
        )
        self.run_git("add", "-A")

    def test_empty_book_writes_zeros_and_three_next_steps(self):
        result = self.run_status()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = self.read_status()
        self.assertIn(
            "Canon entries: 0 characters, 0 factions exist. None yet.", text
        )
        self.assertIn(
            "Issues: 0 issues, 0 pages, 0 panels scripted. None yet.", text
        )
        self.assertIn("PASS: ", text)
        self.assertIn("FAIL: none", text)
        self.assertIn(
            "- [AI workforce](proposals/AI-WORKFORCE.md): "
            "OPEN, waiting for Jermont.",
            text,
        )
        self.assertIn("1. Canon has no characters or factions", text)
        self.assertIn("2. Roles are still empty in the book", text)
        self.assertIn("3. No issue exists", text)
        self.assertLessEqual(len(text.splitlines()), 30)
        self.assertNotIn("|", text)
        canon_at = text.index("Canon entries:")
        issues_at = text.index("Issues:")
        proposals_at = text.index("## Proposals")
        checks_at = text.index("## Checks")
        next_at = text.index("## Next steps")
        steps_at = text.index("1. Canon has no characters or factions")
        self.assertLess(canon_at, issues_at)
        self.assertLess(issues_at, proposals_at)
        self.assertLess(proposals_at, checks_at)
        self.assertLess(checks_at, next_at)
        self.assertLess(next_at, steps_at)

    def test_one_fake_issue_reports_counts(self):
        self.add_fake_issue()
        result = self.run_status()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = self.read_status()
        self.assertIn("Issues: 1 issue, 2 pages, 3 panels scripted.", text)
        self.assertNotIn("Issues: 0 issues", text)
        self.assertIn("FAIL: none", text)
        self.assertLessEqual(len(text.splitlines()), 30)

    def test_check_failure_is_listed_with_its_name(self):
        issue_dir = self.repo / "script" / "issue-01"
        issue_dir.mkdir()
        (issue_dir / "script.md").write_text(
            "# Issue 01: Broken fixture, not story text.\n\n"
            "Status: outline\n"
            "Page count: 0\n"
            "Canon references (character and faction IDs): none\n",
            encoding="utf-8",
        )
        result = self.run_status()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = self.read_status()
        fail_lines = [
            line for line in text.splitlines() if line.startswith("FAIL:")
        ]
        self.assertEqual(fail_lines, ["FAIL: issue scripts"])
        self.assertIn("PASS: ", text)

    def test_write_failure_exits_1(self):
        if self.status_path().is_file():
            self.status_path().unlink()
        self.status_path().mkdir(parents=True)
        result = self.run_status()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("cannot write", result.stdout)
        self.assertNotIn("Wrote ", result.stdout)


if __name__ == "__main__":
    unittest.main()
