"""Tests for scripts/publish_check.py and scripts/publish_pack.py."""

import importlib.util
import json
import math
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
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
PACK_SCRIPT = REPO / "scripts" / "publish_pack.py"

GUARD_SOURCE = '''\
import socket


def _blocked(*args, **kwargs):
    raise OSError("network use is blocked")


socket.getaddrinfo = _blocked
socket.create_connection = _blocked
_original_socket = socket.socket


class _BlockedSocket(_original_socket):
    def connect(self, *args, **kwargs):
        raise OSError("network use is blocked")

    def connect_ex(self, *args, **kwargs):
        raise OSError("network use is blocked")


socket.socket = _BlockedSocket
'''

STEP_NAMES = (
    "issue ready",
    "print order and spreads",
    "PDF build and PDF check",
    "print handoff",
    "EPUB build",
    "EPUB access",
    "reader build",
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
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY fake caption.
- Dialogue (CHARACTER):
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
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake line three.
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

FAKE_LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Captions: TEST FIXTURE ONLY fake caption.

### Panel 2
- Balloons: TEST FIXTURE ONLY fake line two.

## Page 2
### Panel 1
- Balloons: TEST FIXTURE ONLY fake line three.
"""

_PNG_CACHE = {}


def read_rules():
    return json.loads(
        (REPO / "spec" / "print_rules.json").read_text(encoding="utf-8")
    )


def page_png():
    if "page" not in _PNG_CACHE:
        rules = read_rules()
        ppi = float(rules["required_ppi"])
        width = math.ceil(
            float(rules["page_size"]["width"]["in"]) * ppi - 1e-9
        )
        height = math.ceil(
            float(rules["page_size"]["height"]["in"]) * ppi - 1e-9
        )

        def chunk(kind, data):
            crc = zlib.crc32(kind + data) & 0xFFFFFFFF
            return (
                struct.pack(">I", len(data))
                + kind
                + data
                + struct.pack(">I", crc)
            )

        row = b"\x00" + bytes([128]) * (width * 3)
        raw = row * height
        _PNG_CACHE["page"] = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(
                b"IHDR",
                struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
            )
            + chunk(b"IDAT", zlib.compress(raw, 1))
            + chunk(b"IEND", b"")
        )
    return _PNG_CACHE["page"]


def panel_png():
    if "panel" not in _PNG_CACHE:
        width = height = 64
        row = b"\x00" + bytes([200]) * (width * 3)
        raw = row * height

        def chunk(kind, data):
            crc = zlib.crc32(kind + data) & 0xFFFFFFFF
            return (
                struct.pack(">I", len(data))
                + kind
                + data
                + struct.pack(">I", crc)
            )

        _PNG_CACHE["panel"] = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(
                b"IHDR",
                struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
            )
            + chunk(b"IDAT", zlib.compress(raw, 1))
            + chunk(b"IEND", b"")
        )
    return _PNG_CACHE["panel"]


def trim_page_png():
    rules = read_rules()
    ppi = float(rules["required_ppi"])
    width = math.ceil(float(rules["trim"]["width"]["in"]) * ppi - 1e-9)
    height = math.ceil(float(rules["trim"]["height"]["in"]) * ppi - 1e-9)
    row = b"\x00" + bytes([128]) * (width * 3)
    raw = row * height

    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


class PublishCheckCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b77-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.make_repo(self.repo, with_issue=True)
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()
        self.canon_archive = self.base / "fixture-canon.zip"
        with zipfile.ZipFile(self.canon_archive, "w") as archive:
            archive.writestr(
                "VacuaInterval-Canon-main/README.md", "# Fixture canon\n"
            )
            archive.writestr(
                "VacuaInterval-Canon-main/characters/fixture.md",
                "# Fixture\n\nCanon ID: CHR-901\n",
            )

    def make_repo(self, repo, with_issue=True):
        repo.mkdir(parents=True)
        shutil.copytree(
            REPO / "scripts",
            repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", repo / "spec")
        shutil.copy2(REPO / "roles.json", repo / "roles.json")
        shutil.copy2(REPO / "README.md", repo / "README.md")
        shutil.copy2(REPO / ".gitattributes", repo / ".gitattributes")
        (repo / "docs").mkdir()
        shutil.copy2(
            REPO / "docs" / "CANON-BASELINE.json",
            repo / "docs" / "CANON-BASELINE.json",
        )
        (repo / "script").mkdir()
        shutil.copy2(
            REPO / "script" / "_ISSUE_TEMPLATE.md",
            repo / "script" / "_ISSUE_TEMPLATE.md",
        )
        if not with_issue:
            return
        issue_dir = repo / "script" / "issue-01"
        issue_dir.mkdir(parents=True)
        (issue_dir / "script.md").write_text(FAKE_SCRIPT, encoding="utf-8")
        (repo / "lettering").mkdir()
        (repo / "lettering" / "issue-01.md").write_text(
            FAKE_LETTERING, encoding="utf-8"
        )
        pages = repo / "pages" / "issue-01"
        pages.mkdir(parents=True)
        data = page_png()
        for index in range(1, 5):
            (pages / f"page-{index:02d}.png").write_bytes(data)
        panels = repo / "panels" / "issue-01"
        panels.mkdir(parents=True)
        panel_data = panel_png()
        for index in range(1, 6):
            (panels / f"issue-01_p{index:02d}_inks.png").write_bytes(
                panel_data
            )

    def env(self):
        env = os.environ.copy()
        env["TMPDIR"] = str(self.tmpdir)
        env["TEMP"] = str(self.tmpdir)
        env["TMP"] = str(self.tmpdir)
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["CANON_ARCHIVE_URL"] = self.canon_archive.as_uri()
        for key in (
            "http_proxy",
            "https_proxy",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
        ):
            env[key] = "http://127.0.0.1:9"
        env.pop("NO_PROXY", None)
        env.pop("no_proxy", None)
        return env

    def run_tool(self, script, *args, env=None, repo=None, timeout=180):
        target_repo = repo or self.repo
        return subprocess.run(
            [
                sys.executable,
                str(target_repo / "scripts" / script),
                *args,
            ],
            cwd=target_repo,
            env=env or self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )

    def assert_one_error_line(self, result, expected):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(lines, [expected], text)
        self.assertNotIn("Traceback", text)

    def test_clean_issue_passes_every_step_and_exits_zero(self):
        result = self.run_tool("publish_check.py", "issue-01")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        expected = [f"{step}: PASS" for step in STEP_NAMES]
        expected.append(
            "PUBLISH: issue-01 ready to ship (print pack, EPUB, reader)"
        )
        self.assertEqual(lines, expected, result.stdout)
        self.assertNotIn("FAIL", result.stdout)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_publish_pack_writes_folder_and_ship_note_sizes(self):
        result = self.run_tool("publish_pack.py", "issue-01")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(lines[: len(STEP_NAMES)], [
            f"{step}: PASS" for step in STEP_NAMES
        ])
        self.assertRegex(
            lines[-2],
            r"^PACK: build/publish/issue-01 written \([0-9]+ files, [0-9]+ bytes\)$",
        )
        self.assertEqual(
            lines[-1],
            "PUBLISH: issue-01 ready to ship (print pack, EPUB, reader)",
        )
        folder = self.repo / "build" / "publish" / "issue-01"
        self.assertTrue(folder.is_dir())
        names = sorted(path.name for path in folder.iterdir())
        self.assertEqual(
            names,
            [
                "checklist.txt",
                "delivery-note.txt",
                "issue-01.pdf",
                "reader.html",
                "ship-note.txt",
                "unacceptable.epub",
            ],
        )
        handoff = self.repo / "build" / "handoff" / "issue-01"
        for name in ("checklist.txt", "delivery-note.txt", "issue-01.pdf"):
            self.assertEqual(
                (folder / name).read_bytes(),
                (handoff / name).read_bytes(),
                name,
            )
        self.assertEqual(
            (folder / "unacceptable.epub").read_bytes(),
            (self.repo / "build" / "unacceptable.epub").read_bytes(),
        )
        self.assertEqual(
            (folder / "reader.html").read_bytes(),
            (self.repo / "build" / "reader.html").read_bytes(),
        )
        note = (folder / "ship-note.txt").read_text(encoding="utf-8")
        for path in sorted(folder.iterdir()):
            self.assertIn(
                f"- {path.name}: {path.stat().st_size} bytes", note
            )
        self.assertIn(
            f"Total: 6 files, {sum(path.stat().st_size for path in folder.iterdir())} bytes",
            note,
        )
        self.assertEqual(
            [path.name for path in (self.repo / "build" / "publish").iterdir()],
            ["issue-01"],
        )
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_empty_state_prints_exact_line_and_exits_zero(self):
        empty = self.base / "empty"
        self.make_repo(empty, with_issue=False)
        expected = "PUBLISH: nothing to ship (0 issues, 0 folders written)\n"
        for script in ("publish_check.py", "publish_pack.py"):
            with self.subTest(script=script):
                result = self.run_tool(script, repo=empty)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout, expected)
                self.assertEqual(result.stderr, "")
                self.assertFalse((empty / "build").exists())

    def test_path_outside_repo_and_dotdot_names_are_refused(self):
        for script in ("publish_check.py", "publish_pack.py"):
            for raw in ("../outside", "issue-01/../issue-02"):
                with self.subTest(script=script, raw=raw):
                    result = self.run_tool(script, raw)
                    self.assert_one_error_line(
                        result,
                        f"Error: {raw}: path is outside the repository",
                    )
        absolute = self.base / "outside-issue"
        result = self.run_tool("publish_check.py", str(absolute))
        self.assert_one_error_line(
            result,
            "Error: outside-issue: path is outside the repository",
        )

    def test_unknown_issue_is_refused_with_one_line(self):
        for script in ("publish_check.py", "publish_pack.py"):
            with self.subTest(script=script):
                result = self.run_tool(script, "issue-99")
                self.assert_one_error_line(
                    result,
                    "Error: unknown issue 'issue-99': "
                    "script/issue-99/script.md is not found",
                )

    def test_symlink_inputs_and_build_folder_are_refused(self):
        issue_dir = self.repo / "script" / "issue-01"
        moved = self.base / "real-issue"
        issue_dir.rename(moved)
        issue_dir.symlink_to(moved, target_is_directory=True)
        result = self.run_tool("publish_check.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: script/issue-01: path is a symlink; refusing to read "
            "outside the repo",
        )
        issue_dir.unlink()
        moved.rename(issue_dir)

        pages = self.repo / "pages" / "issue-01"
        moved_pages = self.base / "real-pages"
        pages.rename(moved_pages)
        pages.symlink_to(moved_pages, target_is_directory=True)
        result = self.run_tool("publish_pack.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: pages/issue-01: path is a symlink; refusing to read "
            "outside the repo",
        )
        pages.unlink()
        moved_pages.rename(pages)

        build = self.repo / "build"
        build.mkdir()
        (build / "publish").symlink_to(self.base, target_is_directory=True)
        result = self.run_tool("publish_pack.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/publish/issue-01: build/publish: "
            "path is a symlink; refusing to write through it",
        )

    def test_unwritable_build_folder_is_refused_with_one_line(self):
        build = self.repo / "build"
        build.mkdir()
        build.chmod(0o555)
        try:
            result = self.run_tool("publish_pack.py", "issue-01")
            self.assert_one_error_line(
                result,
                "Error: cannot write build/publish/issue-01: folder is "
                "read-only",
            )
            result = self.run_tool("publish_check.py", "issue-01")
            self.assert_one_error_line(
                result, "Error: cannot write build/: folder is read-only"
            )
        finally:
            build.chmod(0o755)

    def test_failed_step_stops_before_folder_write_and_exits_one(self):
        page_one = self.repo / "pages" / "issue-01" / "page-01.png"
        page_one.write_bytes(trim_page_png())
        result = self.run_tool("publish_pack.py", "issue-01")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertTrue(
            lines[0].startswith(
                "issue ready: FAIL: page images: not ready: "
                "pages/issue-01/page-01.png: no bleed area:"
            ),
            result.stdout,
        )
        self.assertTrue(
            lines[-1].startswith(
                "PUBLISH: issue-01 not ready: page images: not ready: "
                "pages/issue-01/page-01.png: no bleed area:"
            ),
            result.stdout,
        )
        self.assertEqual(
            len([line for line in lines if line.startswith("PUBLISH:")]),
            1,
            result.stdout,
        )
        self.assertNotIn("PDF build and PDF check: PASS", result.stdout)
        self.assertNotIn(
            "PUBLISH: issue-01 ready to ship", result.stdout
        )
        self.assertFalse((self.repo / "build" / "publish").exists())
        self.assertFalse(
            any(
                path.name.endswith(".tmp")
                for path in self.repo.rglob("*")
            )
        )
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_pack_cleans_temp_and_restores_old_folder_on_write_failure(self):
        build = self.repo / "build"
        handoff = build / "handoff" / "issue-01"
        handoff.mkdir(parents=True)
        (handoff / "checklist.txt").write_bytes(b"check\n")
        (handoff / "delivery-note.txt").write_bytes(b"note\n")
        (handoff / "issue-01.pdf").write_bytes(b"pdf\n")
        (build / "unacceptable.epub").write_bytes(b"epub\n")
        (build / "reader.html").write_bytes(b"html\n")
        target = build / "publish" / "issue-01"
        target.mkdir(parents=True)
        (target / "old.txt").write_bytes(b"old publish\n")

        spec = importlib.util.spec_from_file_location(
            "b77_publish_pack_module", PACK_SCRIPT
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch.object(
            module, "_copy_file", side_effect=OSError(28, "disk full")
        ):
            with self.assertRaises(module.PackError) as caught:
                module.pack_issue(self.repo, "issue-01")
        self.assertIn("disk full", str(caught.exception))
        self.assertEqual(
            (target / "old.txt").read_bytes(), b"old publish\n"
        )
        leftovers = [
            path.name
            for path in (build / "publish").iterdir()
            if path.name != "issue-01"
        ]
        self.assertEqual(leftovers, [])
        with self.assertRaises(module.PackError) as caught:
            module.pack_issue(self.repo, "issue-01", max_bytes=10)
        self.assertIn("folder is too large", str(caught.exception))
        self.assertEqual(
            (target / "old.txt").read_bytes(), b"old publish\n"
        )
        self.assertEqual(
            [path.name for path in (build / "publish").iterdir()],
            ["issue-01"],
        )
        shutil.rmtree(target)
        file_count, total_bytes = module.pack_issue(self.repo, "issue-01")
        self.assertEqual(file_count, 6)
        self.assertGreater(total_bytes, 0)

    def test_help_bad_arguments_and_socket_guard(self):
        for script in ("publish_check.py", "publish_pack.py"):
            with self.subTest(script=script):
                help_result = self.run_tool(script, "--help")
                self.assertEqual(help_result.returncode, 0, help_result.stdout)
                self.assertIn("Usage: python scripts/", help_result.stdout)
                bad = self.run_tool(script, "--bogus")
                self.assert_one_error_line(
                    bad, "Error: unknown option '--bogus'"
                )
        code = (
            "import socket\n"
            "try:\n"
            "    socket.getaddrinfo('example.invalid', 80)\n"
            "except OSError as exc:\n"
            "    print(exc)\n"
            "    raise SystemExit(7)\n"
            "raise SystemExit(0)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertIn("network use is blocked", result.stdout)


if __name__ == "__main__":
    unittest.main()
