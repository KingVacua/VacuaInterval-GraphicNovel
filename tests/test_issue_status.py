"""Tests for scripts/issue_status.py, the one-issue next-step guide."""

import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
STATUS = REPO / "scripts" / "issue_status.py"

SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 1
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Page 1
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action one.
- Caption: Placeholder caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes:

### Panel 2
- Shot / framing: Close shot
- Action: Placeholder action two.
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
### Panel 1
- Captions: Placeholder caption.

### Panel 2
- Balloons: Placeholder line.
"""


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


class TestIssueStatus(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        (root / "panels").mkdir()
        (root / "lettering").mkdir()
        (root / "roles.json").write_text(
            (REPO / "roles.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        return root

    def add_script(self, root, text=SCRIPT, issue="issue-01"):
        issue_dir = root / "script" / issue
        issue_dir.mkdir(parents=True, exist_ok=True)
        (issue_dir / "script.md").write_text(text, encoding="utf-8")

    def add_art(self, root, panel, stage="pencils", size=(1632, 1224)):
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True, exist_ok=True)
        path = panels / f"issue-01_p{panel:02d}_{stage}.png"
        path.write_bytes(make_png(*size))
        return path

    def add_lettering(self, root, text=LETTERING):
        (root / "lettering" / "issue-01.md").write_text(
            text, encoding="utf-8"
        )

    def start_canon_server(self, files):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        canon = base / "canon"
        for rel, text in files.items():
            path = canon / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        archive_path = base / "canon.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            for path in sorted(canon.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(canon).as_posix()
                    archive.write(path, f"VacuaInterval-Canon-main/{rel}")
        data = archive_path.read_bytes()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/archive/refs/heads/main.zip":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_error(404)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        return f"http://127.0.0.1:{port}/archive/refs/heads/main.zip"

    @staticmethod
    def run_status(root, *args, env=None):
        run_env = os.environ.copy()
        run_env.pop("CANON_ARCHIVE_URL", None)
        if env:
            run_env.update(env)
        return subprocess.run(
            [sys.executable, str(STATUS), *args],
            cwd=root,
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_empty_book_lists_none_and_next(self):
        root = self.make_repo()
        result = self.run_status(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("No issues found.", result.stdout)
        self.assertIn(
            "Next: run python3 scripts/new_issue.py 1 to start issue 1.",
            result.stdout,
        )
        self.assertFalse((root / "build").exists())

    def test_missing_or_malformed_issue_refuses_one_line(self):
        root = self.make_repo()
        missing = self.run_status(root, "--issue", "1")
        self.assertEqual(missing.returncode, 1)
        lines = missing.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, missing.stdout)
        self.assertIn("script/issue-01 is not found", lines[0])

        bad = self.run_status(root, "--issue", "../outside")
        self.assertEqual(bad.returncode, 1)
        lines = bad.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, bad.stdout)
        self.assertIn("invalid issue", lines[0])

        (root / "script" / "issue-02").write_text(
            "not a folder\n", encoding="utf-8"
        )
        malformed = self.run_status(root)
        self.assertEqual(malformed.returncode, 1)
        lines = malformed.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, malformed.stdout)
        self.assertIn("script/issue-02 is not a folder", lines[0])

    def test_script_only_reports_counts_and_next(self):
        root = self.make_repo()
        self.add_script(root)
        result = self.run_status(root, "--issue", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for line in (
            "Issue issue-01",
            "Script: OK.",
            "Pages: 1",
            "Panels: 2",
            "Panels with script: 2",
            "Panels with pencil art: 0",
            "Panels with ink art: 0",
            "Panels with color art: 0",
            "Panels with lettering: 0",
            "Canon references: none found.",
            "Preview: would build now.",
            "Next: add pencil art for page 1 panel 1 under panels/issue-01/.",
        ):
            self.assertIn(line, result.stdout, line)
        next_lines = [
            line
            for line in result.stdout.splitlines()
            if line.startswith("Next:")
        ]
        self.assertEqual(len(next_lines), 1, result.stdout)
        self.assertFalse((root / "build").exists())

    def test_art_partially_reports_missing_panel(self):
        root = self.make_repo()
        self.add_script(root)
        self.add_art(root, 1, "pencils")
        result = self.run_status(root, "--issue", "issue-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Panels with pencil art: 1", result.stdout)
        self.assertIn("Panels with ink art: 0", result.stdout)
        self.assertIn("Panels with color art: 0", result.stdout)
        self.assertIn(
            "Next: add pencil art for page 1 panel 2 under panels/issue-01/.",
            result.stdout,
        )

    def test_lettering_done_next_runs_check_all(self):
        root = self.make_repo()
        self.add_script(root)
        self.add_art(root, 1, "pencils")
        self.add_art(root, 2, "pencils")
        self.add_lettering(root)
        result = self.run_status(root, "--issue", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Panels with pencil art: 2", result.stdout)
        self.assertIn("Panels with lettering: 2", result.stdout)
        self.assertIn("Preview: would build now.", result.stdout)
        self.assertIn(
            "Next: run python3 scripts/check_all.py to confirm every check "
            "passes.",
            result.stdout,
        )
        self.assertFalse((root / "build").exists())

    def test_broken_script_reports_problem_and_next_fix(self):
        root = self.make_repo()
        self.add_script(root, SCRIPT.replace("### Panel 2", "### Panel 3", 1))
        result = self.run_status(root, "--issue", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Script: 1 problem:", result.stdout)
        self.assertIn("panel number gap", result.stdout)
        self.assertIn("Next: fix script/issue-01/script.md:", result.stdout)
        self.assertNotIn("run python3 scripts/check_all.py", result.stdout)

    def test_missing_canon_file_reports_mismatch(self):
        root = self.make_repo()
        self.add_script(
            root,
            SCRIPT.replace(
                "Canon references (character and faction IDs): none",
                "Canon references (character and faction IDs): CHR-001",
            ),
        )
        url = self.start_canon_server(
            {
                "README.md": "# Canon\n",
                "characters/_TEMPLATE.md": (
                    "# Character Name\n\nCanon ID: CHR-000\n"
                ),
            }
        )
        result = self.run_status(
            root, "--issue", "1", env={"CANON_ARCHIVE_URL": url}
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Canon references: 1 found; 1 does not match canon: CHR-001.",
            result.stdout,
        )
        self.assertIn(
            "Next: fix the canon reference in script/issue-01/script.md: "
            "CHR-001 does not exist in KingVacua/VacuaInterval-Canon.",
            result.stdout,
        )

    def test_matching_canon_file_passes(self):
        root = self.make_repo()
        self.add_script(
            root,
            SCRIPT.replace(
                "Canon references (character and faction IDs): none",
                "Canon references (character and faction IDs): CHR-001",
            ),
        )
        url = self.start_canon_server(
            {
                "README.md": "# Canon\n",
                "characters/vacua.md": (
                    "# Vacua\n\nStatus: approved\nCanon ID: CHR-001\n"
                ),
            }
        )
        result = self.run_status(
            root, "--issue", "1", env={"CANON_ARCHIVE_URL": url}
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Canon references: 1 found; all match canon.", result.stdout
        )

    def test_broken_rule_is_not_reported_as_done(self):
        root = self.make_repo()
        self.add_script(root)
        self.add_art(root, 1, "pencils", size=(1600, 1200))
        self.add_art(root, 2, "pencils")
        self.add_lettering(root)
        result = self.run_status(root, "--issue", "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Panels with pencil art: 1", result.stdout)
        self.assertIn("Next: fix the art in panels/issue-01/:", result.stdout)
        self.assertIn("needs 1632 x 1224 pixels", result.stdout)
        self.assertNotIn("run python3 scripts/check_all.py", result.stdout)

    def test_json_output(self):
        root = self.make_repo()
        self.add_script(root)
        result = self.run_status(root, "--issue", "1", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["issue"], "issue-01")
        self.assertEqual(data["pages"], 1)
        self.assertEqual(data["panels"], 2)
        self.assertEqual(data["panels_with_script"], 2)
        self.assertEqual(data["art"]["pencil"], 0)
        self.assertEqual(data["lettering"]["panels"], 0)
        self.assertEqual(data["canon"]["found"], 0)
        self.assertTrue(data["preview"]["ok"])
        self.assertIn("Next:", "Next: " + data["next"])
        empty_root = self.make_repo()
        empty = self.run_status(empty_root, "--json")
        self.assertEqual(empty.returncode, 0, empty.stdout + empty.stderr)
        self.assertEqual(json.loads(empty.stdout), [])


if __name__ == "__main__":
    unittest.main()
