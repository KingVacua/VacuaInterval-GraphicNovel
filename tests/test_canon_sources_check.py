"""Tests for scripts/canon_sources_check.py, the canon source map check."""

import io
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
CHECK = REPO / "scripts" / "canon_sources_check.py"

BOOK_PATHS = (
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

CANON_PATHS = (
    "README.md",
    "BOUNDARIES.md",
    "characters/_TEMPLATE.md",
    "factions/README.md",
    "CANON-CHANGELOG.md",
    "roles.json",
)


def make_zip(prefix, paths):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path in paths:
            archive.writestr(f"{prefix}/{path}", "placeholder\n")
    return data.getvalue()


class TestCanonSourcesCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.book_archive = make_zip("VacuaInterval-main", BOOK_PATHS)
        self.canon_archive = make_zip("VacuaInterval-Canon-main", CANON_PATHS)
        self.server = self.start_server()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def start_server(self):
        test = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                files = {
                    "/book.zip": test.book_archive,
                    "/canon.zip": test.canon_archive,
                }
                if parsed.path in files:
                    data = files[parsed.path]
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

    def urls(self):
        port = self.server.server_address[1]
        return (
            f"http://127.0.0.1:{port}/book.zip",
            f"http://127.0.0.1:{port}/canon.zip",
        )

    def run_check(self, book_url=None, canon_url=None):
        book_url, canon_url = self.urls()
        env = os.environ.copy()
        env["VACUAINTERVAL_ARCHIVE_URL"] = book_url
        env["CANON_ARCHIVE_URL"] = canon_url
        return subprocess.run(
            [sys.executable, str(CHECK)],
            cwd=self.base,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_all_paths_present_passes(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed all checks", result.stdout)

    def test_missing_path_fails_and_names_it(self):
        cases = (
            (
                "KingVacua/VacuaInterval",
                "projects/BOOK-VACUA/WORKING-BIBLE.md",
                BOOK_PATHS,
                "VacuaInterval-main",
            ),
            (
                "KingVacua/VacuaInterval-Canon",
                "BOUNDARIES.md",
                CANON_PATHS,
                "VacuaInterval-Canon-main",
            ),
        )
        for repo, missing, paths, prefix in cases:
            with self.subTest(repo=repo, missing=missing):
                if repo == "KingVacua/VacuaInterval":
                    self.book_archive = make_zip(
                        prefix, [p for p in paths if p != missing]
                    )
                else:
                    self.canon_archive = make_zip(
                        prefix, [p for p in paths if p != missing]
                    )
                result = self.run_check()
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"{repo}: {missing} is missing", result.stdout)

    def test_unreachable_repo_fails_with_its_line(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        bad_url = f"http://127.0.0.1:{port}/missing.zip"
        for key in ("VACUAINTERVAL_ARCHIVE_URL", "CANON_ARCHIVE_URL"):
            with self.subTest(key=key):
                book_url, canon_url = self.urls()
                env = os.environ.copy()
                env["VACUAINTERVAL_ARCHIVE_URL"] = (
                    bad_url if key == "VACUAINTERVAL_ARCHIVE_URL" else book_url
                )
                env["CANON_ARCHIVE_URL"] = (
                    bad_url if key == "CANON_ARCHIVE_URL" else canon_url
                )
                result = subprocess.run(
                    [sys.executable, str(CHECK)],
                    cwd=self.base,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 1)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn("cannot be reached", lines[0])
                repo = (
                    "KingVacua/VacuaInterval"
                    if key == "VACUAINTERVAL_ARCHIVE_URL"
                    else "KingVacua/VacuaInterval-Canon"
                )
                self.assertIn(repo, lines[0])


if __name__ == "__main__":
    unittest.main()
