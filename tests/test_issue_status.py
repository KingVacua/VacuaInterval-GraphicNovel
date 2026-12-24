"""Tests for scripts/issue_status.py, the one-issue next-step guide."""

import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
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

NO_PAGE_SCRIPT = """# Issue 02: Placeholder

Status: outline
Page count: 0
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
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

    def add_art(
        self, root, panel, stage="pencils", size=(1632, 1224), issue="issue-01"
    ):
        panels = root / "panels" / issue
        panels.mkdir(parents=True, exist_ok=True)
        path = panels / f"{issue}_p{panel:02d}_{stage}.png"
        path.write_bytes(make_png(*size))
        return path

    def add_lettering(self, root, text=LETTERING, issue="issue-01"):
        (root / "lettering" / f"{issue}.md").write_text(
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
        import contextlib
        import io
        import runpy
        import traceback

        out = io.StringIO()
        err = io.StringIO()
        code = 0
        old_cwd = os.getcwd()
        old_argv = sys.argv
        old_path = list(sys.path)
        saved_env = {"CANON_ARCHIVE_URL": os.environ.get("CANON_ARCHIVE_URL")}
        os.environ.pop("CANON_ARCHIVE_URL", None)
        if env:
            for key, value in env.items():
                saved_env[key] = os.environ.get(key)
                os.environ[key] = value
        try:
            os.chdir(root)
            sys.argv = [str(STATUS), *args]
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    runpy.run_path(str(STATUS), run_name="__main__")
                except SystemExit as exc:
                    if exc.code is None:
                        code = 0
                    elif isinstance(exc.code, int):
                        code = exc.code
                    else:
                        code = 1
                except BaseException:
                    traceback.print_exc(file=err)
                    code = 1
        finally:
            sys.argv = old_argv
            sys.path[:] = old_path
            try:
                os.chdir(old_cwd)
            except OSError:
                pass
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            for name, module in list(sys.modules.items()):
                filename = getattr(module, "__file__", None)
                if not filename:
                    continue
                try:
                    parent = Path(filename).resolve().parent
                except (OSError, RuntimeError):
                    continue
                if parent.name == "scripts":
                    del sys.modules[name]
        return subprocess.CompletedProcess(
            [sys.executable, str(STATUS), *args],
            code,
            out.getvalue(),
            err.getvalue(),
        )

    def assert_one_plain_error(self, result, needle):
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, combined)
        self.assertNotIn("Traceback", combined)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, combined)
        self.assertIn(needle, lines[0])
        self.assertEqual(result.stderr.strip(), "", combined)
        self.assertFalse(lines[0].lstrip().startswith(("{", "[")), combined)

    @staticmethod
    def tree_snapshot(root):
        files = {}
        dirs = set()
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root).as_posix()
            if path.is_dir():
                dirs.add(rel)
            elif path.is_file():
                info = path.stat()
                files[rel] = (info.st_size, info.st_mtime_ns)
        return files, dirs

    def test_empty_book_lists_none_and_next(self):
        root = self.make_repo()
        result = self.run_status(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("No issues found.", result.stdout)
        self.assertIn(
            "Next: run python3 scripts/new_issue.py issue-01 to start issue 1.",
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


    def test_odd_issue_folders_plain_sorted_and_exact_names(self):
        root = self.make_repo()
        self.add_script(root, SCRIPT, issue="issue café")
        (root / "script" / "issue-2").mkdir()
        (root / "script" / "issue-003").mkdir()
        (root / "script" / "issue-03").mkdir()
        (root / "script" / "3").mkdir()
        (root / "script" / "issue-04").mkdir()
        self.add_script(root, SCRIPT, issue="issue-05")
        self.add_script(root, SCRIPT, issue="issue-06")
        extra = root / "script" / "issue-06"
        (extra / "notes.txt").write_text("unrelated\n", encoding="utf-8")
        (extra / "sub").mkdir()
        (extra / "sub" / "data.bin").write_bytes(b"\x00\x01")
        (extra / ".hidden").write_text("hidden\n", encoding="utf-8")
        (root / "script" / "issue-07").mkdir()
        panels = root / "panels" / "issue-07"
        panels.mkdir(parents=True)
        (panels / "issue-07_p01_pencils.png").write_bytes(
            make_png(1632, 1224)
        )
        (root / "lettering" / "issue-07.md").write_text(
            "# Lettering: issue-07\n\n## Page 1\n### Panel 1\n"
            "- Balloons: Placeholder.\n",
            encoding="utf-8",
        )
        self.add_script(root, SCRIPT, issue="issue-10")

        listing = self.run_status(root)
        self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)
        self.assertEqual(listing.stderr.strip(), "")
        self.assertNotIn("Traceback", listing.stdout + listing.stderr)
        lines = listing.stdout.splitlines()
        self.assertEqual(lines[0], "Issues: 10")
        self.assertEqual(len(lines), 11)
        expected_order = [
            "issue-2",
            "3",
            "issue-003",
            "issue-03",
            "issue-04",
            "issue-05",
            "issue-06",
            "issue-07",
            "issue-10",
            "issue café",
        ]
        folders = [line.split(":", 1)[0] for line in lines[1:]]
        self.assertEqual(folders, expected_order)
        by_folder = {
            line.split(":", 1)[0]: line for line in lines[1:]
        }
        for line in lines[1:]:
            self.assertEqual(line.count("Next:"), 1, line)
        self.assertIn(
            "Next: add script/issue-04/script.md", by_folder["issue-04"]
        )
        self.assertIn(
            "Next: add script/issue-07/script.md", by_folder["issue-07"]
        )
        self.assertIn(
            "Next: add pencil art for page 1 panel 1 under panels/issue-05/.",
            by_folder["issue-05"],
        )
        self.assertIn(
            "Next: add pencil art for page 1 panel 1 under panels/issue-06/.",
            by_folder["issue-06"],
        )
        self.assertIn(
            "Next: add pencil art for page 1 panel 1 under panels/issue café/.",
            by_folder["issue café"],
        )
        for name in ("issue-003", "issue-03", "3", "issue-2"):
            self.assertIn(
                f"Next: add script/{name}/script.md", by_folder[name]
            )

        cafe = self.run_status(root, "--issue", "issue café")
        self.assertEqual(cafe.returncode, 0, cafe.stdout + cafe.stderr)
        self.assertEqual(cafe.stderr.strip(), "")
        self.assertIn("Issue issue café", cafe.stdout)
        self.assertIn(
            "Next: add pencil art for page 1 panel 1 under panels/issue café/.",
            cafe.stdout,
        )

        exact = self.run_status(root, "--issue", "issue-003")
        self.assertEqual(exact.returncode, 0, exact.stdout + exact.stderr)
        self.assertIn("Issue issue-003", exact.stdout)
        self.assertIn(
            "Next: add script/issue-003/script.md", exact.stdout
        )

        canonical = self.run_status(root, "--issue", "issue-03")
        self.assertEqual(
            canonical.returncode, 0, canonical.stdout + canonical.stderr
        )
        self.assertIn("Issue issue-03", canonical.stdout)

        bare = self.run_status(root, "--issue", "3")
        self.assertEqual(bare.returncode, 0, bare.stdout + bare.stderr)
        self.assertIn("Issue 3", bare.stdout)
        self.assertIn("Next: add script/3/script.md", bare.stdout)

        file_root = self.make_repo()
        (file_root / "script" / "issue-08").write_text(
            "not a folder\n", encoding="utf-8"
        )
        for args in (
            (),
            ("--issue", "8"),
            ("--issue", "issue-08"),
            ("--issue", "8", "--json"),
        ):
            with self.subTest(file_args=args):
                result = self.run_status(file_root, *args)
                self.assert_one_plain_error(
                    result, "script/issue-08 is not a folder"
                )

    def test_bad_arguments_one_plain_error_line(self):
        root = self.make_repo()
        cases = (
            (("--issue", "99"), "script/issue-99 is not found"),
            (("--issue", "0"), "must be 1 or more"),
            (("--issue", "-1"), "invalid issue"),
            (("--issue", "abc"), "script/abc is not found"),
            (("--issue", "../outside"), "invalid issue"),
            (("--issue", "issue-01/../../secret"), "invalid issue"),
            (("--issue", "/tmp/outside"), "invalid issue"),
            (("--issue", "..\\outside"), "invalid issue"),
            (("--issue", "."), "invalid issue"),
            (("--issue", ""), "invalid issue"),
            (("--issue", "1", "--json"), "script/issue-01 is not found"),
            (("--issue", "99", "--json"), "script/issue-99 is not found"),
            (("--json", "--issue", "99"), "script/issue-99 is not found"),
            (("--bogus",), "unrecognized arguments"),
            (("--json", "--bogus"), "unrecognized arguments"),
            (("extra",), "unrecognized arguments"),
            (("--issue",), "expected one argument"),
            (("--issue", "1", "extra"), "unrecognized arguments"),
            (("--issue", "1", "--bogus"), "unrecognized arguments"),
        )
        for args, needle in cases:
            with self.subTest(args=args):
                result = self.run_status(root, *args)
                self.assert_one_plain_error(result, needle)
                self.assertNotIn("{", result.stdout)
                self.assertNotIn("usage:", result.stdout + result.stderr)

    def test_output_truth_and_json_stability(self):
        root = self.make_repo()
        (root / "script" / "issue-01").mkdir()
        self.add_script(root, NO_PAGE_SCRIPT, issue="issue-02")
        self.add_script(
            root,
            SCRIPT.replace("### Panel 2", "### Panel 3", 1),
            issue="issue-03",
        )
        self.add_script(root, SCRIPT, issue="issue-04")
        self.add_script(root, SCRIPT, issue="issue-05")
        self.add_art(root, 1, "pencils", issue="issue-05")
        self.add_script(root, SCRIPT, issue="issue-06")
        self.add_art(root, 1, "pencils", issue="issue-06")
        self.add_art(root, 2, "pencils", issue="issue-06")
        self.add_script(root, SCRIPT, issue="issue-07")
        self.add_art(root, 1, "pencils", issue="issue-07")
        self.add_art(root, 2, "pencils", issue="issue-07")
        self.add_lettering(
            root,
            LETTERING.replace("issue-01", "issue-07"),
            issue="issue-07",
        )
        self.add_script(
            root,
            SCRIPT.replace("Status: script", "Status: final"),
            issue="issue-08",
        )
        self.add_art(root, 1, "pencils", issue="issue-08")
        self.add_art(root, 2, "pencils", issue="issue-08")

        expected_next = {
            "issue-01": (
                "add script/issue-01/script.md "
                "(see docs/FIRST-ISSUE.md)."
            ),
            "issue-02": (
                "add pages and panels to script/issue-02/script.md "
                "(see docs/FIRST-ISSUE.md)."
            ),
            "issue-03": "fix script/issue-03/script.md:",
            "issue-04": (
                "add pencil art for page 1 panel 1 "
                "under panels/issue-04/."
            ),
            "issue-05": (
                "add pencil art for page 1 panel 2 "
                "under panels/issue-05/."
            ),
            "issue-06": (
                "add lettering for page 1 panel 1 "
                "in lettering/issue-06.md."
            ),
            "issue-07": (
                "run python3 scripts/check_all.py to confirm every check "
                "passes."
            ),
            "issue-08": (
                "add color art for page 1 panel 1 "
                "under panels/issue-08/."
            ),
        }
        top_keys = [
            "issue",
            "label",
            "script",
            "roles",
            "pages",
            "panels",
            "panels_with_script",
            "art",
            "lettering",
            "canon",
            "preview",
            "next",
        ]
        nested_keys = {
            "script": ["exists", "ok", "problems"],
            "roles": ["ok", "problems"],
            "art": ["pencil", "ink", "color", "problems"],
            "lettering": ["panels", "problems"],
            "canon": [
                "found",
                "matched",
                "missing",
                "unreachable",
                "reason",
            ],
            "preview": ["ok", "error"],
        }
        next_by_folder = {}
        for number, folder in enumerate(sorted(expected_next), start=1):
            with self.subTest(folder=folder):
                text1 = self.run_status(root, "--issue", str(number))
                text2 = self.run_status(root, "--issue", str(number))
                json1 = self.run_status(
                    root, "--issue", str(number), "--json"
                )
                json2 = self.run_status(
                    root, "--issue", str(number), "--json"
                )
                for result in (text1, text2, json1, json2):
                    self.assertEqual(
                        result.returncode,
                        0,
                        result.stdout + result.stderr,
                    )
                    self.assertEqual(result.stderr.strip(), "")
                    self.assertNotIn(str(root), result.stdout)
                    self.assertNotIn("Traceback", result.stdout)
                self.assertEqual(text1.stdout, text2.stdout)
                self.assertEqual(json1.stdout, json2.stdout)
                data = json.loads(json1.stdout)
                self.assertEqual(list(data.keys()), top_keys)
                for key, keys in nested_keys.items():
                    self.assertEqual(list(data[key].keys()), keys)
                self.assertEqual(json.loads(json2.stdout), data)
                self.assertEqual(data["issue"], folder)
                next_lines = [
                    line
                    for line in text1.stdout.splitlines()
                    if line.startswith("Next:")
                ]
                self.assertEqual(len(next_lines), 1, text1.stdout)
                next_text = next_lines[0][len("Next: ") :]
                self.assertEqual(data["next"], next_text)
                self.assertTrue(
                    next_text.startswith(expected_next[folder]),
                    (folder, next_text),
                )
                facts = (
                    f"Pages: {data['pages']}",
                    f"Panels: {data['panels']}",
                    f"Panels with script: {data['panels_with_script']}",
                    f"Panels with pencil art: {data['art']['pencil']}",
                    f"Panels with ink art: {data['art']['ink']}",
                    f"Panels with color art: {data['art']['color']}",
                    f"Panels with lettering: {data['lettering']['panels']}",
                )
                for fact in facts:
                    self.assertIn(fact, text1.stdout, fact)
                next_by_folder[folder] = next_text

        listing1 = self.run_status(root)
        listing2 = self.run_status(root)
        self.assertEqual(
            listing1.returncode, 0, listing1.stdout + listing1.stderr
        )
        self.assertEqual(listing1.stderr.strip(), "")
        self.assertEqual(listing1.stdout, listing2.stdout)
        self.assertNotIn(str(root), listing1.stdout)
        lines = listing1.stdout.splitlines()
        self.assertEqual(lines[0], "Issues: 8")
        expected_folders = [f"issue-{n:02d}" for n in range(1, 9)]
        self.assertEqual(
            [line.split(":", 1)[0] for line in lines[1:]],
            expected_folders,
        )
        for line in lines[1:]:
            folder = line.split(":", 1)[0]
            self.assertTrue(
                line.endswith("Next: " + next_by_folder[folder]), line
            )

        list_json1 = self.run_status(root, "--json")
        list_json2 = self.run_status(root, "--json")
        self.assertEqual(
            list_json1.returncode,
            0,
            list_json1.stdout + list_json1.stderr,
        )
        self.assertEqual(list_json1.stdout, list_json2.stdout)
        self.assertNotIn(str(root), list_json1.stdout)
        list_data = json.loads(list_json1.stdout)
        self.assertEqual(
            [item["issue"] for item in list_data], expected_folders
        )
        self.assertEqual(
            [item["next"] for item in list_data],
            [next_by_folder[folder] for folder in expected_folders],
        )

    def test_large_book_500_issues_lists_quickly(self):
        root = self.make_repo()
        for number in range(1, 501):
            self.add_script(root, SCRIPT, issue=f"issue-{number:02d}")
        started = time.monotonic()
        result = self.run_status(root)
        elapsed = time.monotonic() - started
        self.assertEqual(
            result.returncode, 0, result.stdout[:500] + result.stderr
        )
        self.assertEqual(result.stderr.strip(), "")
        self.assertNotIn("RecursionError", result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 501)
        self.assertEqual(lines[0], "Issues: 500")
        for number in range(1, 501):
            folder = f"issue-{number:02d}"
            self.assertTrue(
                lines[number].startswith(folder + ":"),
                lines[number][:100],
            )
            self.assertIn(
                "Next: add pencil art for page 1 panel 1 under panels/",
                lines[number],
            )
        self.assertLess(elapsed, 5.0, f"listing 500 issues took {elapsed:.2f}s")

    def test_never_writes_files_on_any_command(self):
        root = self.make_repo()
        self.add_script(root)
        self.add_art(root, 1, "pencils")
        self.add_lettering(root)
        (root / "script" / "issue-02").mkdir()
        self.add_script(root, SCRIPT, issue="issue-03")
        self.add_art(root, 1, "pencils", issue="issue-03")
        self.add_art(root, 2, "pencils", issue="issue-03")
        self.add_lettering(
            root,
            LETTERING.replace("issue-01", "issue-03"),
            issue="issue-03",
        )
        commands = (
            (),
            ("--json",),
            ("--issue", "1"),
            ("--issue", "1", "--json"),
            ("--issue", "issue-01"),
            ("--issue", "2"),
            ("--issue", "2", "--json"),
            ("--issue", "3"),
            ("--issue", "3", "--json"),
            ("--issue", "99"),
            ("--issue", "99", "--json"),
            ("--issue", "../outside", "--json"),
            (("--json", "--bogus")),
            (("--issue", "1", "--bogus")),
        )
        for args in commands:
            with self.subTest(args=args):
                before = self.tree_snapshot(root)
                result = self.run_status(root, *args)
                after = self.tree_snapshot(root)
                self.assertEqual(
                    before,
                    after,
                    f"files changed for {args}: "
                    f"{result.stdout} {result.stderr}",
                )
                self.assertNotIn("Traceback", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
