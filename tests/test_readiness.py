"""Tests for scripts/readiness.py, the first-issue readiness report."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "readiness.py"

BOOK_ROLES = {
    "roles": {
        "founder": {"title": "Owner", "perms": ["*"]},
        "writer": {"title": "Writer", "perms": ["script.write", "outline.write"]},
        "penciller": {"title": "Penciller", "perms": ["panels.write"]},
        "inker": {"title": "Inker", "perms": ["panels.write"]},
        "colorist": {"title": "Colorist", "perms": ["panels.write"]},
        "letterer": {"title": "Letterer", "perms": ["lettering.write"]},
    },
    "members": {"KingVacua": {"role": "founder"}},
}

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

ISSUE_SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 2
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Page 1
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action one.

### Panel 2
- Shot / framing: Close shot
- Action: Placeholder action two.

## Page 2
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action three.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Balloons: Placeholder.

### Panel 2
- SFX: Placeholder.
"""


class TestReadiness(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        canon = self.base / "canon"
        (canon / "characters").mkdir(parents=True)
        (canon / "factions").mkdir()
        (canon / "characters" / "_TEMPLATE.md").write_text(
            "# Character Name\n\nCanon ID: CHR-000\n", encoding="utf-8"
        )
        (canon / "factions" / "README.md").write_text(
            "# Factions\n", encoding="utf-8"
        )
        (canon / "CANON-CHANGELOG.md").write_text(
            "# Canon Changelog\n", encoding="utf-8"
        )
        (canon / "roles.json").write_text(
            json.dumps(CANON_ROLES), encoding="utf-8"
        )
        archive_path = self.base / "canon.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            for path in sorted(canon.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(canon).as_posix()
                    archive.write(path, f"VacuaInterval-Canon-main/{rel}")
        self.archive_bytes = archive_path.read_bytes()
        self.server = self.start_server()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        port = self.server.server_address[1]
        self.archive_url = (
            f"http://127.0.0.1:{port}/archive/refs/heads/main.zip"
        )

    def start_server(self):
        test = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/archive/refs/heads/main.zip":
                    data = test.archive_bytes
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
        return server

    def rewrite_canon_roles(self, text):
        canon = self.base / "canon"
        (canon / "roles.json").write_text(text, encoding="utf-8")
        archive_path = self.base / "canon.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            for path in sorted(canon.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(canon).as_posix()
                    archive.write(path, f"VacuaInterval-Canon-main/{rel}")
        self.archive_bytes = archive_path.read_bytes()

    def make_book(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        (root / "panels").mkdir()
        (root / "lettering").mkdir()
        (root / "roles.json").write_text(
            json.dumps(BOOK_ROLES), encoding="utf-8"
        )
        return root

    def add_scripted_issue(self, root):
        issue = root / "script" / "issue-01"
        issue.mkdir()
        (issue / "script.md").write_text(ISSUE_SCRIPT, encoding="utf-8")
        panels = root / "panels" / "issue-01"
        panels.mkdir()
        (panels / "issue-01_p01_inks.png").write_bytes(b"placeholder")
        (root / "lettering" / "issue-01.md").write_text(
            LETTERING, encoding="utf-8"
        )

    def run_check(self, root, archive_url=None):
        env = os.environ.copy()
        env["CANON_ARCHIVE_URL"] = archive_url or self.archive_url
        return subprocess.run(
            [sys.executable, str(CHECK)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_empty_book_reports_missing_canon_and_roles_first(self):
        root = self.make_book()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Canon entries: 0 characters, 0 factions exist.", result.stdout)
        self.assertIn(
            "Roles in book roles.json: KingVacua (founder).", result.stdout
        )
        self.assertIn(
            "Roles still empty in book: writer, penciller, inker, colorist, letterer.",
            result.stdout,
        )
        self.assertIn("1. Canon has no characters or factions", result.stdout)
        self.assertIn(
            "2. Roles are still empty in the book "
            "(writer, penciller, inker, colorist, letterer)",
            result.stdout,
        )
        self.assertIn("3. No issue exists", result.stdout)
        self.assertLess(
            result.stdout.index("1. Canon has no characters or factions"),
            result.stdout.index("2. Roles are still empty in the book"),
        )

    def test_one_scripted_issue_reports_counts(self):
        root = self.make_book()
        self.add_scripted_issue(root)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Issues: 1 issue exists.", result.stdout)
        self.assertIn(
            "Issue issue-01: 2 pages, 3 panels, 1 panel with art, "
            "2 panels with lettering, Status not final (script).",
            result.stdout,
        )

    def test_unreachable_canon_reports_line_and_book_side(self):
        root = self.make_book()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/archive/refs/heads/main.zip"
        result = self.run_check(root, archive_url=url)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        canon_lines = [
            line
            for line in result.stdout.splitlines()
            if line.startswith("Canon source:")
        ]
        self.assertEqual(len(canon_lines), 1, result.stdout)
        self.assertIn("cannot be reached", canon_lines[0])
        self.assertIn(
            "Roles in book roles.json: KingVacua (founder).", result.stdout
        )
        self.assertIn("Issues: 0 issues exist.", result.stdout)

    def test_missing_own_roles_json_exits_1(self):
        root = self.make_book()
        (root / "roles.json").unlink()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read own repo", result.stdout)

    def test_bad_canon_roles_json_exits_1(self):
        root = self.make_book()
        self.rewrite_canon_roles("not valid json\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("canon roles.json is not usable", result.stdout)
        self.assertIn("roles.json:", result.stdout)


if __name__ == "__main__":
    unittest.main()
