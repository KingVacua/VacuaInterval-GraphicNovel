"""Tests for scripts/print_handoff.py and scripts/handoff_check.py."""

import contextlib
import errno
import importlib.util
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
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

_PNG_CACHE = {}


def read_rules():
    return json.loads(
        (REPO / "spec" / "print_rules.json").read_text(encoding="utf-8")
    )


def page_pixels(rules):
    ppi = float(rules["required_ppi"])
    width = math.ceil(float(rules["page_size"]["width"]["in"]) * ppi - 1e-9)
    height = math.ceil(float(rules["page_size"]["height"]["in"]) * ppi - 1e-9)
    return width, height


def make_png(width, height, value=128):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    row = b"\x00" + bytes([value]) * (width * 3)
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


def full_page_pngs():
    if "pages" not in _PNG_CACHE:
        width, height = page_pixels(read_rules())
        _PNG_CACHE["pages"] = [
            make_png(width, height, value)
            for value in (80, 110, 140, 170)
        ]
    return _PNG_CACHE["pages"]


def make_script():
    lines = [
        "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT",
        "",
        "Status: script",
        "Page count: 4",
        "Canon references (character and faction IDs): none",
        "Game tie-in (class, ability, level), if any:",
        "",
        "## Summary",
        "TEST FIXTURE ONLY. This is fake test text, not story text and not canon.",
        "",
    ]
    for number in range(1, 5):
        lines.extend(
            [
                f"## Page {number}",
                "### Panel 1",
                "- Shape: full width",
                "- Shot / framing: TEST FIXTURE ONLY fake shot.",
                "- Action: TEST FIXTURE ONLY fake action.",
                "- Caption:",
                "- Dialogue (CHARACTER):",
                "- SFX:",
                "- Art notes: TEST FIXTURE ONLY fake art note.",
                "",
            ]
        )
    lines.extend(
        [
            "## Continuity checks",
            "- [ ] Characters match Canon files",
            "- [ ] Timeline matches Canon timeline",
            "- [ ] New canon facts logged in CANON-CHANGELOG.md",
            "",
        ]
    )
    return "\n".join(lines)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestPrintHandoff(unittest.TestCase):
    handoff_cache = {}

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b73-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        shutil.copytree(
            REPO / "scripts",
            self.repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", self.repo / "spec")
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()
        self.rules = read_rules()
        self.make_issue()

    def make_issue(self):
        script_dir = self.repo / "script" / "issue-01"
        script_dir.mkdir(parents=True, exist_ok=True)
        (script_dir / "script.md").write_text(make_script(), encoding="utf-8")
        pages_dir = self.repo / "pages" / "issue-01"
        pages_dir.mkdir(parents=True, exist_ok=True)
        for index, data in enumerate(full_page_pngs(), start=1):
            (pages_dir / f"page-{index:02d}.png").write_bytes(data)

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
        return env

    def run_tool(self, script, *args):
        result = subprocess.run(
            [sys.executable, str(self.repo / "scripts" / script), *args],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        text = result.stdout + result.stderr
        self.assertEqual(
            list(self.tmpdir.iterdir()), [], "temporary files left behind"
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        return result

    def assert_single_error(self, result, expected=None):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn(str(self.base), lines[0])
        if expected is not None:
            self.assertEqual(lines[0], expected)
        return lines[0]

    def assert_ok(self, result, expected):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(result.stdout.strip(), expected, text)
        self.assertNotIn(str(self.base), text)

    def run_inprocess(self, module, argv):
        out = io.StringIO()
        err = io.StringIO()
        old = os.getcwd()
        try:
            os.chdir(self.repo)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(
                err
            ):
                code = module.main(argv)
        finally:
            os.chdir(old)
        self.assertEqual(
            list(self.tmpdir.iterdir()), [], "temporary files left behind"
        )
        return code, out.getvalue(), err.getvalue()

    def load_script(self, script, name):
        return load_module(name, self.repo / "scripts" / script)

    def assert_inprocess_error(self, code, out, err, expected=None):
        text = out + err
        self.assertEqual(code, 1, text)
        self.assertEqual(err, "", text)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        self.assertTrue(lines[0].startswith("Error: "), out)
        self.assertNotIn(str(self.base), lines[0])
        if expected is not None:
            self.assertEqual(lines[0], expected)
        return lines[0]

    def assert_inprocess_ok(self, code, out, err, expected):
        text = out + err
        self.assertEqual(code, 0, text)
        self.assertEqual(err, "", text)
        self.assertEqual(out.strip(), expected, text)
        self.assertNotIn(str(self.base), text)

    def handoff_dir(self):
        return self.repo / "build" / "handoff" / "issue-01"

    def note_path(self):
        return self.handoff_dir() / "delivery-note.txt"

    def snapshot(self):
        folder = self.handoff_dir()
        return {
            path.name: path.read_bytes()
            for path in sorted(folder.iterdir())
        }

    def clean_handoff(self):
        result = self.run_tool("print_handoff.py")
        self.assert_ok(result, "ok (1 issues, 1 folders written)")
        return self.handoff_dir()

    def seed_handoff(self):
        if "files" not in self.handoff_cache:
            folder = self.clean_handoff()
            self.handoff_cache["files"] = {
                path.name: path.read_bytes()
                for path in sorted(folder.iterdir())
            }
        folder = self.handoff_dir()
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in self.handoff_cache["files"].items():
            (folder / name).write_bytes(data)
        pdf_dir = self.repo / "build" / "pdf"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        (pdf_dir / "issue-01.pdf").write_bytes(
            self.handoff_cache["files"]["issue-01.pdf"]
        )
        return folder

    def temp_entries(self):
        build = self.repo / "build"
        if not build.exists():
            return []
        return sorted(
            path.relative_to(self.repo).as_posix()
            for path in build.rglob("*")
            if ".tmp" in path.name
        )

    def test_full_handoff_ok_and_contents(self):
        folder = self.clean_handoff()
        self.assertEqual(
            sorted(path.name for path in folder.iterdir()),
            ["checklist.txt", "delivery-note.txt", "issue-01.pdf"],
        )
        note = (folder / "delivery-note.txt").read_bytes()
        lines = note.decode("utf-8").splitlines()
        self.assertEqual(len(lines), 11)
        self.assertEqual(
            lines[:7],
            [
                "Issue: issue-01",
                "Page count: 4",
                "Trim size: 6.625 x 10.187 in "
                "(168.275 x 258.7498 mm)",
                "Bleed: 0.125 in (3.175 mm)",
                "Pixels per inch: 300",
                "Paper side: left pages even, right pages odd",
                "Spread rule: saddle-stitch, page count must be a "
                "multiple of 4",
            ],
        )
        self.assertRegex(lines[7], r"^Date: [0-9]{4}-[0-9]{2}-[0-9]{2}$")
        sizes = {
            path.name: path.stat().st_size
            for path in folder.iterdir()
        }
        self.assertEqual(len(note), sizes["delivery-note.txt"])
        for line in lines[8:]:
            match = re.fullmatch(
                r"File: (.+) size: ([0-9]+) bytes", line
            )
            self.assertIsNotNone(match, line)
            name, size = match.groups()
            self.assertEqual(int(size), sizes[name])
        checklist = (folder / "checklist.txt").read_text(encoding="utf-8")
        lines = checklist.splitlines()
        self.assertEqual(lines[0], "Handoff checklist: issue-01")
        self.assertIn("Built PDF issue-01.pdf: present", lines)
        self.assertIn("Delivery note delivery-note.txt: present", lines)
        self.assertIn("Checklist checklist.txt: present", lines)
        check = self.run_tool("handoff_check.py")
        self.assert_ok(check, "ok (3 files, 11 note lines, 0 problems)")
        self.assertEqual(self.temp_entries(), [])

    def test_empty_repo_and_print_chain_keep_gate_at_15(self):
        shutil.rmtree(self.repo / "pages")
        shutil.rmtree(self.repo / "script")
        build_module = self.load_script(
            "print_handoff.py", "b73_empty_build"
        )
        check_module = self.load_script(
            "handoff_check.py", "b73_empty_check"
        )
        code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_ok(
            code, out, err, "ok (0 issues, 0 folders written)"
        )
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_ok(
            code, out, err, "ok (0 files, 0 note lines, 0 problems)"
        )
        self.assertFalse((self.repo / "build").exists())
        print_check = self.load_script(
            "print_check.py", "b73_print_chain"
        )
        ok, lines = print_check.handoff_build_lines(self.repo)
        self.assertTrue(ok, lines)
        self.assertEqual(lines, ["ok (0 issues, 0 folders written)"])
        ok, lines = print_check.handoff_check_lines(self.repo)
        self.assertTrue(ok, lines)
        self.assertEqual(
            lines, ["ok (0 files, 0 note lines, 0 problems)"]
        )
        check_all = load_module(
            "b73_check_all", self.repo / "scripts" / "check_all.py"
        )
        old = os.getcwd()
        try:
            os.chdir(self.repo)
            checks = check_all.build_checks()
        finally:
            os.chdir(old)
        self.assertEqual(len(checks), 15)
        wiring = load_module(
            "b73_wiring", self.repo / "scripts" / "wiring_check.py"
        )
        self.assertIn("print_handoff.py", wiring.NON_CHECK_SCRIPTS)
        self.assertIn("handoff_check.py", wiring.NON_CHECK_SCRIPTS)

    def test_outside_paths_and_symlinked_inputs_refused(self):
        build_module = self.load_script(
            "print_handoff.py", "b73_outside_build"
        )
        check_module = self.load_script(
            "handoff_check.py", "b73_missing_extra_check"
        )
        outside = self.base / "outside"
        outside.mkdir()
        code, out, err = self.run_inprocess(
            build_module, ["--issue", "../outside"]
        )
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: ../outside: path is outside the repository",
        )
        code, out, err = self.run_inprocess(
            build_module, ["--issue", str(outside)]
        )
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: outside: path is outside the repository",
        )
        code, out, err = self.run_inprocess(
            check_module, ["--issue", "../outside"]
        )
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: ../outside: path is outside the repository",
        )
        self.assertFalse((self.repo / "build").exists())

        pages = self.repo / "pages" / "issue-01"
        saved_pages = self.base / "saved-pages"
        shutil.move(str(pages), str(saved_pages))
        pages.symlink_to(saved_pages, target_is_directory=True)
        code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: pages/issue-01: path is a symlink; refusing to read "
            "outside the repo",
        )
        self.assertFalse((self.repo / "build").exists())
        pages.unlink()
        shutil.move(str(saved_pages), str(pages))

        page = pages / "page-01.png"
        outside_png = self.base / "outside.png"
        original = page.read_bytes()
        outside_png.write_bytes(original)
        page.unlink()
        page.symlink_to(outside_png)
        code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: pages/issue-01/page-01.png: path is a symlink; "
            "refusing to read outside the repo",
        )
        self.assertEqual(outside_png.read_bytes(), original)
        self.assertFalse((self.repo / "build").exists())
        page.unlink()
        page.write_bytes(original)

    def test_unwritable_handoff_paths_and_symlinks_refused(self):
        build_module = self.load_script(
            "print_handoff.py", "b73_unwritable_build"
        )
        check_module = self.load_script(
            "handoff_check.py", "b73_unwritable_check"
        )
        build = self.repo / "build"
        build.mkdir()
        build.chmod(0o555)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01: folder is "
                "read-only",
            )
            self.assertEqual(list(build.iterdir()), [])
        finally:
            build.chmod(0o755)
            build.rmdir()

        folder = self.seed_handoff()
        original = self.snapshot()
        handoff_parent = folder.parent
        handoff_parent.chmod(0o555)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01: folder is "
                "read-only",
            )
            self.assertEqual(self.snapshot(), original)
        finally:
            handoff_parent.chmod(0o755)

        folder.chmod(0o555)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01: folder is "
                "read-only",
            )
            self.assertEqual(self.snapshot(), original)
        finally:
            folder.chmod(0o755)

        checklist = folder / "checklist.txt"
        checklist.chmod(0o444)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01/checklist.txt: "
                "file is read-only",
            )
            self.assertEqual(self.snapshot(), original)
        finally:
            checklist.chmod(0o644)

        outside_file = self.base / "outside.txt"
        outside_file.write_text("KEEP", encoding="utf-8")
        checklist.unlink()
        checklist.symlink_to(outside_file)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01/checklist.txt: "
                "path is a symlink; refusing to write through it",
            )
            self.assertEqual(outside_file.read_text(encoding="utf-8"), "KEEP")
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: build/handoff/issue-01/checklist.txt: path is a "
                "symlink; refusing to read outside the repo",
            )
            self.assertEqual(outside_file.read_text(encoding="utf-8"), "KEEP")
        finally:
            checklist.unlink()
            checklist.write_bytes(original["checklist.txt"])

        saved_folder = self.base / "saved-handoff"
        shutil.move(str(folder), str(saved_folder))
        outside_folder = self.base / "outside-folder"
        outside_folder.mkdir()
        folder.symlink_to(outside_folder, target_is_directory=True)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01: path is a "
                "symlink; refusing to write through it",
            )
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: build/handoff/issue-01: path is a symlink; "
                "refusing to read outside the repo",
            )
            self.assertEqual(list(outside_folder.iterdir()), [])
        finally:
            folder.unlink()
            shutil.move(str(saved_folder), str(folder))

        saved_parent = self.base / "saved-handoff-parent"
        shutil.move(str(handoff_parent), str(saved_parent))
        outside_parent = self.base / "outside-handoff"
        outside_parent.mkdir()
        handoff_parent.symlink_to(outside_parent, target_is_directory=True)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01: build/handoff: "
                "path is a symlink; refusing to write through it",
            )
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: build/handoff: path is a symlink; refusing to read "
                "outside the repo",
            )
            self.assertEqual(list(outside_parent.iterdir()), [])
        finally:
            handoff_parent.unlink()
            shutil.move(str(saved_parent), str(handoff_parent))

    def test_folder_size_cap_named_by_build_and_check(self):
        folder = self.seed_handoff()
        original = self.snapshot()
        total = sum(len(data) for data in original.values())

        build_module = load_module(
            "b73_print_handoff_cap",
            self.repo / "scripts" / "print_handoff.py",
        )
        build_module.MAX_HANDOFF_BYTES = 100
        with mock.patch.object(
            build_module,
            "run_pdf_build",
            return_value="ok (1 issues, 4 pages written)",
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines(),
            [
                f"Error: build/handoff/issue-01: folder is too large: "
                f"{total} bytes; cap is 100 bytes"
            ],
        )
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(
            sorted(path.name for path in folder.parent.iterdir()),
            ["issue-01"],
        )

        check_module = load_module(
            "b73_handoff_check_cap",
            self.repo / "scripts" / "handoff_check.py",
        )
        check_module.MAX_HANDOFF_BYTES = 100
        code, out, err = self.run_inprocess(check_module, [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines(),
            [
                f"Error: build/handoff/issue-01: folder is too large: "
                f"{total} bytes; cap is 100 bytes"
            ],
        )
        self.assertEqual(self.snapshot(), original)

        default_build = load_module(
            "b73_print_handoff_default_cap",
            self.repo / "scripts" / "print_handoff.py",
        )
        default_check = load_module(
            "b73_handoff_check_default_cap",
            self.repo / "scripts" / "handoff_check.py",
        )
        self.assertEqual(
            default_build.MAX_HANDOFF_BYTES, 300 * 1024 * 1024
        )
        self.assertEqual(default_check.MAX_HANDOFF_BYTES, 300 * 1024 * 1024)
        self.assertEqual(
            default_build.format_byte_cap(default_build.MAX_HANDOFF_BYTES),
            "300 MB",
        )

    def test_note_missing_and_wrong_lines_refused(self):
        self.seed_handoff()
        note_path = self.note_path()
        original = note_path.read_bytes()
        original_lines = original.decode("utf-8").splitlines()
        note_rel = "build/handoff/issue-01/delivery-note.txt"

        def error_text(lines):
            return "\n".join(lines) + "\n"

        cases = []
        cases.append(
            (
                "missing",
                error_text(
                    [
                        line
                        for line in original_lines
                        if not line.startswith("Pixels per inch:")
                    ]
                ),
                f"Error: {note_rel}: note line is missing: "
                "Pixels per inch",
            )
        )

        replacements = [
            (
                "Issue:",
                "Issue: issue-02",
                "Issue",
                "issue-02",
                "issue-01",
            ),
            (
                "Page count:",
                "Page count: 5",
                "Page count",
                "5",
                "4",
            ),
            (
                "Trim size:",
                "Trim size: 6.626 x 10.187 in "
                "(168.275 x 258.7498 mm)",
                "Trim size",
                "6.626 x 10.187 in (168.275 x 258.7498 mm)",
                "6.625 x 10.187 in (168.275 x 258.7498 mm)",
            ),
            (
                "Bleed:",
                "Bleed: 0.126 in (3.175 mm)",
                "Bleed",
                "0.126 in (3.175 mm)",
                "0.125 in (3.175 mm)",
            ),
            (
                "Pixels per inch:",
                "Pixels per inch: 150",
                "Pixels per inch",
                "150",
                "300",
            ),
            (
                "Paper side:",
                "Paper side: left pages odd, right pages odd",
                "Paper side",
                "left pages odd, right pages odd",
                "left pages even, right pages odd",
            ),
            (
                "Spread rule:",
                "Spread rule: saddle-stitch, page count must be a "
                "multiple of 3",
                "Spread rule",
                "saddle-stitch, page count must be a multiple of 3",
                "saddle-stitch, page count must be a multiple of 4",
            ),
        ]
        for prefix, replacement, key, actual, wanted in replacements:
            lines = [
                replacement if line.startswith(prefix) else line
                for line in original_lines
            ]
            cases.append(
                (
                    f"wrong {key}",
                    error_text(lines),
                    f"Error: {note_rel}: '{key}' is '{actual}'; expected "
                    f"'{wanted}'",
                )
            )

        cases.append(
            (
                "wrong date",
                error_text(
                    [
                        "Date: not-a-date"
                        if line.startswith("Date:")
                        else line
                        for line in original_lines
                    ]
                ),
                f"Error: {note_rel}: 'Date' is 'not-a-date'; expected "
                "YYYY-MM-DD",
            )
        )
        cases.append(
            (
                "malformed line",
                error_text(
                    ["Issue issue-01"]
                    + original_lines[1:]
                ),
                f"Error: {note_rel}: line 1 is not a plain 'name: value' "
                "line",
            )
        )
        cases.append(
            (
                "unknown line",
                error_text(
                    [
                        "Ppi: 300"
                        if line.startswith("Pixels per inch:")
                        else line
                        for line in original_lines
                    ]
                ),
                f"Error: {note_rel}: line 5 has unknown note line: Ppi",
            )
        )
        actual_checklist = (
            self.handoff_dir() / "checklist.txt"
        ).stat().st_size
        claimed = actual_checklist + 1
        cases.append(
            (
                "wrong file size",
                error_text(
                    [
                        f"File: checklist.txt size: {claimed} bytes"
                        if line.startswith("File: checklist.txt")
                        else line
                        for line in original_lines
                    ]
                ),
                f"Error: {note_rel}: file 'checklist.txt' size is "
                f"{claimed} bytes; actual size is {actual_checklist} bytes",
            )
        )
        cases.append(
            (
                "file name outside folder",
                error_text(
                    [
                        re.sub(
                            r"^File: checklist\.txt",
                            "File: ../outside.png",
                            line,
                        )
                        if line.startswith("File: checklist.txt")
                        else line
                        for line in original_lines
                    ]
                ),
                f"Error: {note_rel}: file name '../outside.png' is "
                "outside the folder",
            )
        )

        check_module = self.load_script(
            "handoff_check.py", "b73_note_lines_check"
        )
        for label, data, expected in cases:
            with self.subTest(case=label):
                note_path.write_bytes(data.encode("utf-8"))
                code, out, err = self.run_inprocess(check_module, [])
                note_path.write_bytes(original)
                self.assert_inprocess_error(code, out, err, expected)
                self.assertEqual(note_path.read_bytes(), original)

    def test_note_names_missing_file_and_extra_file_refused(self):
        folder = self.seed_handoff()
        original = self.snapshot()
        original_note = original["delivery-note.txt"]

        cases = [
            (
                "missing checklist",
                "checklist.txt",
                "Error: build/handoff/issue-01: note names missing file: "
                "checklist.txt",
            ),
            (
                "missing PDF",
                "issue-01.pdf",
                "Error: build/handoff/issue-01: note names missing file: "
                "issue-01.pdf",
            ),
            (
                "missing delivery note",
                "delivery-note.txt",
                "Error: build/handoff/issue-01: required file is missing: "
                "delivery-note.txt",
            ),
        ]
        check_module = self.load_script(
            "handoff_check.py", "b73_missing_extra_check"
        )
        for label, name, expected in cases:
            with self.subTest(case=label):
                (folder / name).unlink()
                try:
                    code, out, err = self.run_inprocess(check_module, [])
                finally:
                    (folder / name).write_bytes(original[name])
                self.assert_inprocess_error(code, out, err, expected)

        with self.subTest(case="missing checklist not named in note"):
            (folder / "checklist.txt").unlink()
            lines = [
                line
                for line in original_note.decode("utf-8").splitlines()
                if not line.startswith("File: checklist.txt")
            ]
            self.note_path().write_bytes(
                ("\n".join(lines) + "\n").encode("utf-8")
            )
            try:
                code, out, err = self.run_inprocess(check_module, [])
            finally:
                self.note_path().write_bytes(original_note)
                (folder / "checklist.txt").write_bytes(
                    original["checklist.txt"]
                )
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: build/handoff/issue-01: required file is missing: "
                "checklist.txt",
            )

        with self.subTest(case="extra file not named in note"):
            extra = folder / "stray.txt"
            extra.write_text("stray", encoding="utf-8")
            try:
                code, out, err = self.run_inprocess(check_module, [])
            finally:
                extra.unlink()
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: build/handoff/issue-01: file is not named in "
                "delivery-note.txt: stray.txt",
            )
        self.assertEqual(self.snapshot(), original)

    def test_failure_halfway_cleans_temps_and_keeps_old_folder(self):
        folder = self.seed_handoff()
        original = self.snapshot()
        module = load_module(
            "b73_print_handoff_failure",
            self.repo / "scripts" / "print_handoff.py",
        )
        real_replace = os.replace
        state = {"failed": False}

        def flaky_replace(src, dst):
            src_path = Path(src)
            dst_path = Path(dst)
            if (
                not state["failed"]
                and src_path.is_dir()
                and src_path.name.startswith(".issue-01.")
                and dst_path.resolve(strict=False)
                == folder.resolve(strict=False)
            ):
                state["failed"] = True
                raise OSError(errno.ENOSPC, "disk full")
            return real_replace(src, dst)

        with mock.patch.object(
            module,
            "run_pdf_build",
            return_value="ok (1 issues, 4 pages written)",
        ), mock.patch.object(
            module.os, "replace", side_effect=flaky_replace
        ):
            code, out, err = self.run_inprocess(module, [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines(),
            ["Error: cannot write build/handoff/issue-01: disk full"],
        )
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(
            sorted(path.name for path in folder.parent.iterdir()),
            ["issue-01"],
        )
        self.assertEqual(self.temp_entries(), [])

        with mock.patch.object(
            module,
            "run_pdf_build",
            return_value="ok (1 issues, 4 pages written)",
        ), mock.patch.object(
            module.os,
            "fsync",
            side_effect=OSError(errno.ENOSPC, "disk full"),
        ):
            code, out, err = self.run_inprocess(module, [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines(),
            [
                "Error: cannot write build/handoff/issue-01/checklist.txt: "
                "disk full"
            ],
        )
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(
            sorted(path.name for path in folder.parent.iterdir()),
            ["issue-01"],
        )
        self.assertEqual(self.temp_entries(), [])

        result = self.run_tool("print_handoff.py")
        self.assert_ok(result, "ok (1 issues, 1 folders written)")
        check = self.run_tool("handoff_check.py")
        self.assert_ok(check, "ok (3 files, 11 note lines, 0 problems)")

    def test_build_failure_leaves_no_partial_handoff(self):
        self.seed_handoff()
        original = self.snapshot()
        page = self.repo / "pages" / "issue-01" / "page-03.png"
        page.write_bytes(b"not an image at all" * 100)
        result = self.run_tool("print_handoff.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-03.png: not a readable image: "
            "image is not a valid PNG or JPEG",
        )
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.temp_entries(), [])

    def test_bad_print_rules_refused(self):
        rules_path = self.repo / "spec" / "print_rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["required_ppi"] = 0
        rules_path.write_text(json.dumps(rules), encoding="utf-8")
        build_module = self.load_script(
            "print_handoff.py", "b73_rules_build"
        )
        check_module = self.load_script(
            "handoff_check.py", "b73_rules_check"
        )
        code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: spec/print_rules.json: required_ppi must be a number "
            "above 0 and at most 2400",
        )
        self.assertFalse((self.repo / "build").exists())
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: spec/print_rules.json: required_ppi must be a number "
            "above 0 and at most 2400",
        )

    def test_help_and_bad_arguments_are_plain(self):
        for script, usage, name in (
            (
                "print_handoff.py",
                "Usage: python scripts/print_handoff.py",
                "b73_help_build",
            ),
            (
                "handoff_check.py",
                "Usage: python scripts/handoff_check.py",
                "b73_help_check",
            ),
        ):
            with self.subTest(script=script):
                module = self.load_script(script, name)
                result = self.run_tool(script, "--help")
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertEqual(result.stderr, "")
                self.assertIn(usage, result.stdout)
                for args, expected in (
                    (["--bogus"], "Error: unknown option '--bogus'"),
                    (["--issue"], "Error: --issue needs an issue name"),
                    (["extra"], "Error: unexpected argument 'extra'"),
                    (["--issue", ""], "Error: --issue needs an issue name"),
                ):
                    code, out, err = self.run_inprocess(module, args)
                    self.assert_inprocess_error(code, out, err, expected)

    def test_socket_guard_blocks_a_real_socket_attempt(self):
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
