"""Tests for scripts/canon_ref_check.py, the canon reference check."""

import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "canon_ref_check.py"

CANON_FILES = {
    "README.md": "# VacuaInterval Canon\n",
    "characters/_TEMPLATE.md": "# Character Name\n\nCanon ID: CHR-000\n",
    "characters/vacua.md": "# Vacua\n\nStatus: approved\nCanon ID: CHR-001\n",
    "factions/README.md": "# Factions\n",
    "factions/ashen.md": "# Ashen\n",
    "factions/drift.md": "# Drift\n",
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


class TestCanonRefCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.fixture = Path(temp.name) / "canon"
        for rel, text in CANON_FILES.items():
            path = self.fixture / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.server = self.start_server(self.fixture)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.api_base = f"http://127.0.0.1:{self.server.server_address[1]}"

    @staticmethod
    def start_server(fixture):
        root = fixture.resolve()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/git/trees/main":
                    tree = []
                    for path in sorted(fixture.rglob("*")):
                        if path.is_file():
                            rel = path.relative_to(fixture).as_posix()
                            tree.append({"path": rel, "type": "blob"})
                    self.send_json({"tree": tree, "truncated": False})
                    return
                prefix = "/contents/"
                if parsed.path.startswith(prefix):
                    rel = urllib.parse.unquote(parsed.path[len(prefix):])
                    target = (fixture / rel).resolve()
                    if root not in target.parents or not target.is_file():
                        self.send_error(404)
                        return
                    content = base64.b64encode(target.read_bytes()).decode("ascii")
                    self.send_json({"encoding": "base64", "content": content})
                    return
                self.send_error(404)

            def send_json(self, payload):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server

    def make_repo(self, refs=None, empty_script=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "script").mkdir()
        if refs is not None or empty_script:
            issue = root / "script" / "issue-01"
            issue.mkdir()
            if empty_script:
                (issue / "script.md").write_text("", encoding="utf-8")
            else:
                (issue / "script.md").write_text(
                    SCRIPT.format(refs=refs), encoding="utf-8"
                )
        return root

    def run_check(self, root, api_base=None):
        env = os.environ.copy()
        env["CANON_API_BASE"] = api_base or self.api_base
        return subprocess.run(
            [sys.executable, str(CHECK)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_real_references_pass(self):
        root = self.make_repo("CHR-001, vacua, ashen")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_made_up_reference_fails_with_its_name(self):
        root = self.make_repo("CHR-001, CHR-999")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue-01", result.stdout)
        self.assertIn("CHR-999", result.stdout)
        self.assertIn("does not exist", result.stdout)
        self.assertNotIn("CHR-001", result.stdout)

    def test_reference_must_match_exactly(self):
        root = self.make_repo("chr-001, Ashen, CHR-01, ashe")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        for bad in ("chr-001", "Ashen", "CHR-01", "ashe"):
            self.assertIn(bad, result.stdout)

    def test_template_placeholder_not_accepted(self):
        root = self.make_repo("CHR-000")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("CHR-000", result.stdout)
        self.assertIn("does not exist", result.stdout)

    def test_empty_repo_passes(self):
        root = self.make_repo()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_empty_reference_section_passes(self):
        root = self.make_repo("")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_none_reference_passes(self):
        root = self.make_repo("none")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_empty_script_passes(self):
        root = self.make_repo(empty_script=True)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unreachable_source_fails_with_plain_line(self):
        root = self.make_repo("CHR-001")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        result = self.run_check(root, api_base=f"http://127.0.0.1:{port}")
        self.assertEqual(result.returncode, 1)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(
            lines[0].startswith("Error: canon source cannot be reached:"),
            lines[0],
        )


if __name__ == "__main__":
    unittest.main()
