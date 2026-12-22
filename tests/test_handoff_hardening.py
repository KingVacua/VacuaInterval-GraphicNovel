"""Adversarial hardening tests for print_handoff.py and handoff_check.py."""

import contextlib
import errno
import importlib.util
import io
import json
import math
import os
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


def page_png():
    if "page" not in _PNG_CACHE:
        rules = read_rules()
        ppi = float(rules["required_ppi"])
        width = math.ceil(float(rules["page_size"]["width"]["in"]) * ppi - 1e-9)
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


class TestHandoffHardening(unittest.TestCase):
    cache = {}

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="b74-template-")
        cls.addClassCleanup(temp.cleanup)
        base = Path(temp.name)
        repo = base / "repo"
        repo.mkdir()
        shutil.copytree(
            REPO / "scripts",
            repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", repo / "spec")
        script_dir = repo / "script" / "issue-01"
        script_dir.mkdir(parents=True)
        (script_dir / "script.md").write_text(make_script(), encoding="utf-8")
        pages_dir = repo / "pages" / "issue-01"
        pages_dir.mkdir(parents=True)
        data = page_png()
        for index in range(1, 5):
            (pages_dir / f"page-{index:02d}.png").write_bytes(data)
        guard = base / "guard"
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        tmpdir = base / "tmp"
        tmpdir.mkdir()
        env = os.environ.copy()
        env["TMPDIR"] = str(tmpdir)
        env["TEMP"] = str(tmpdir)
        env["TMP"] = str(tmpdir)
        env["PYTHONPATH"] = str(guard)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        result = subprocess.run(
            [sys.executable, str(repo / "scripts" / "print_handoff.py")],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        folder = repo / "build" / "handoff" / "issue-01"
        cls.cache["files"] = {
            path.name: path.read_bytes()
            for path in sorted(folder.iterdir())
        }
        cls.cache["rules"] = read_rules()

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b74-hardening-")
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
        self.rules = self.cache["rules"]
        script_dir = self.repo / "script" / "issue-01"
        script_dir.mkdir(parents=True)
        (script_dir / "script.md").write_text(make_script(), encoding="utf-8")
        pages_dir = self.repo / "pages" / "issue-01"
        pages_dir.mkdir(parents=True)
        for index in range(1, 5):
            (pages_dir / f"page-{index:02d}.png").write_bytes(page_png())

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

    def load_script(self, script, label):
        return load_module(
            f"b74_{label}_{self._testMethodName}",
            self.repo / "scripts" / script,
        )

    def run_inprocess(self, module, argv):
        out = io.StringIO()
        err = io.StringIO()
        old = os.getcwd()
        try:
            os.chdir(self.repo)
            with mock.patch.object(tempfile, "tempdir", str(self.tmpdir)):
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

    def assert_inprocess_error(self, code, out, err, expected):
        text = out + err
        self.assertEqual(code, 1, text)
        self.assertEqual(err, "", text)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        self.assertTrue(lines[0].startswith("Error: "), out)
        self.assertEqual(lines[0], expected)
        self.assertNotIn(str(self.base), lines[0])
        return lines[0]

    def assert_inprocess_ok(self, code, out, err, expected):
        text = out + err
        self.assertEqual(code, 0, text)
        self.assertEqual(err, "", text)
        self.assertEqual(out.strip(), expected, text)
        self.assertNotIn(str(self.base), text)

    def seed_pdf(self, data=None):
        pdf_dir = self.repo / "build" / "pdf"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = pdf_dir / "issue-01.pdf"
        pdf_path.write_bytes(
            self.cache["files"]["issue-01.pdf"] if data is None else data
        )
        return pdf_path

    def seed_handoff(self):
        folder = self.repo / "build" / "handoff" / "issue-01"
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in self.cache["files"].items():
            (folder / name).write_bytes(data)
        self.seed_pdf()
        return folder

    def snapshot(self, folder=None):
        folder = folder or self.repo / "build" / "handoff" / "issue-01"
        return {
            path.name: path.read_bytes()
            for path in sorted(folder.iterdir())
        }

    def temp_entries(self):
        build = self.repo / "build"
        if not build.exists():
            return []
        return sorted(
            path.relative_to(self.repo).as_posix()
            for path in build.rglob("*")
            if ".tmp" in path.name
            or path.name.endswith(".old")
            or path.name.endswith(".discard")
        )

    def rewrite_note(self, build_module, folder, checklist_bytes, pdf_bytes):
        note_path = folder / "delivery-note.txt"
        date_text = next(
            line.split(": ", 1)[1]
            for line in note_path.read_text(encoding="utf-8").splitlines()
            if line.startswith("Date: ")
        )
        note = build_module.build_delivery_note(
            "issue-01",
            4,
            self.rules,
            date_text,
            {
                "checklist.txt": len(checklist_bytes),
                "issue-01.pdf": len(pdf_bytes),
            },
        )
        note_path.write_bytes(note)

    def test_issue_name_like_parent_x_refused(self):
        build_module = self.load_script("print_handoff.py", "issue_build")
        check_module = self.load_script("handoff_check.py", "issue_check")
        expected = "Error: ../x: path is outside the repository"
        for module in (build_module, check_module):
            code, out, err = self.run_inprocess(module, ["--issue", "../x"])
            self.assert_inprocess_error(code, out, err, expected)
        self.assertFalse((self.repo / "build").exists())

    def test_symlinked_page_pdf_and_handoff_refused(self):
        build_module = self.load_script("print_handoff.py", "sym_build")
        check_module = self.load_script("handoff_check.py", "sym_check")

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
        outside_png = self.base / "outside-page.png"
        original_page = page.read_bytes()
        outside_png.write_bytes(original_page)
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
        self.assertEqual(outside_png.read_bytes(), original_page)
        self.assertFalse((self.repo / "build").exists())
        page.unlink()
        page.write_bytes(original_page)

        outside_pdf = self.base / "outside.pdf"
        outside_pdf.write_bytes(self.cache["files"]["issue-01.pdf"])
        pdf_dir = self.repo / "build" / "pdf"
        pdf_dir.mkdir(parents=True)
        pdf_path = pdf_dir / "issue-01.pdf"
        pdf_path.symlink_to(outside_pdf)
        code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: cannot write build/pdf/issue-01.pdf: path is outside "
            "the repository",
        )
        self.assertFalse((self.repo / "build" / "handoff").exists())
        pdf_path.unlink()

        self.seed_pdf()
        pdf_path.unlink()
        pdf_path.symlink_to(outside_pdf)
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/pdf/issue-01.pdf: built PDF is outside the "
            "repository",
        )
        self.assertFalse((self.repo / "build" / "handoff").exists())
        pdf_path.unlink()

        folder = self.seed_handoff()
        saved_folder = self.base / "saved-handoff"
        shutil.move(str(folder), str(saved_folder))
        outside_folder = self.base / "outside-folder"
        outside_folder.mkdir()
        folder.symlink_to(outside_folder, target_is_directory=True)
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: cannot write build/handoff/issue-01: path is a symlink; "
            "refusing to write through it",
        )
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/handoff/issue-01: path is a symlink; refusing to "
            "read outside the repo",
        )
        self.assertEqual(list(outside_folder.iterdir()), [])
        folder.unlink()
        shutil.move(str(saved_folder), str(folder))

    def test_note_missing_empty_unreadable_not_plain_and_symlink_refused(self):
        folder = self.seed_handoff()
        check_module = self.load_script("handoff_check.py", "note_check")
        note = folder / "delivery-note.txt"
        rel = "build/handoff/issue-01/delivery-note.txt"
        original = self.cache["files"]["delivery-note.txt"]

        note.unlink()
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/handoff/issue-01: required file is missing: "
            "delivery-note.txt",
        )

        for data in (b"", b"  \n\t\n"):
            note.write_bytes(data)
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code, out, err, f"Error: {rel}: file is empty"
            )
        note.write_bytes(b"\xff\xfe\n")
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code, out, err, f"Error: {rel}: not valid UTF-8"
        )

        note.write_bytes(original)
        note.chmod(0o000)
        try:
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                f"Error: {rel}: cannot read: permission denied",
            )
        finally:
            note.chmod(0o644)

        note.unlink()
        note.mkdir()
        try:
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code, out, err, f"Error: {rel}: not a regular file"
            )
        finally:
            note.rmdir()

        note.write_bytes(original)
        outside_note = self.base / "outside-note.txt"
        outside_note.write_bytes(original)
        note.unlink()
        note.symlink_to(outside_note)
        try:
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                f"Error: {rel}: path is a symlink; refusing to read "
                "outside the repo",
            )
            self.assertEqual(outside_note.read_bytes(), original)
        finally:
            note.unlink()
            note.write_bytes(original)

    def test_checklist_missing_empty_malformed_unreadable_not_plain(self):
        folder = self.seed_handoff()
        build_module = self.load_script("print_handoff.py", "checklist_build")
        check_module = self.load_script("handoff_check.py", "checklist_check")
        checklist = folder / "checklist.txt"
        rel = "build/handoff/issue-01/checklist.txt"
        original_checklist = self.cache["files"]["checklist.txt"]
        pdf_bytes = self.cache["files"]["issue-01.pdf"]

        checklist.unlink()
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/handoff/issue-01: note names missing file: "
            "checklist.txt",
        )
        checklist.write_bytes(original_checklist)

        checklist.write_bytes(b"")
        self.rewrite_note(build_module, folder, b"", pdf_bytes)
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code, out, err, f"Error: {rel}: file is empty"
        )
        checklist.write_bytes(original_checklist)
        self.rewrite_note(build_module, folder, original_checklist, pdf_bytes)

        wrong = original_checklist.replace(
            b"Built PDF issue-01.pdf: present",
            b"Built PDF issue-01.pdf: missing",
        )
        checklist.write_bytes(wrong)
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            f"Error: {rel}: line 2 is 'Built PDF issue-01.pdf: missing'; "
            "expected 'Built PDF issue-01.pdf: present'",
        )
        checklist.write_bytes(original_checklist)

        missing = original_checklist.rsplit(
            b"Checklist checklist.txt: present\n", 1
        )[0]
        checklist.write_bytes(missing)
        self.rewrite_note(build_module, folder, missing, pdf_bytes)
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            f"Error: {rel}: checklist line is missing: "
            "Checklist checklist.txt: present",
        )
        checklist.write_bytes(original_checklist)

        extra = original_checklist + b"Extra line\n"
        checklist.write_bytes(extra)
        self.rewrite_note(build_module, folder, extra, pdf_bytes)
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            f"Error: {rel}: line 5 is unexpected: 'Extra line'",
        )
        checklist.write_bytes(original_checklist)

        invalid = b"\xff\xfe\n"
        checklist.write_bytes(invalid)
        self.rewrite_note(build_module, folder, invalid, pdf_bytes)
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code, out, err, f"Error: {rel}: not valid UTF-8"
        )
        checklist.write_bytes(original_checklist)
        self.rewrite_note(build_module, folder, original_checklist, pdf_bytes)

        checklist.chmod(0o000)
        try:
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                f"Error: {rel}: cannot read: permission denied",
            )
        finally:
            checklist.chmod(0o644)

        checklist.unlink()
        checklist.mkdir()
        try:
            code, out, err = self.run_inprocess(check_module, [])
            self.assert_inprocess_error(
                code, out, err, f"Error: {rel}: not a regular file"
            )
        finally:
            checklist.rmdir()
        checklist.write_bytes(original_checklist)
        self.rewrite_note(build_module, folder, original_checklist, pdf_bytes)

    def test_older_files_removed_and_stale_temps_cleaned(self):
        folder = self.seed_handoff()
        parent = folder.parent
        (folder / "old-notes.txt").write_text("old", encoding="utf-8")
        for name in (
            ".issue-01.stale.tmp",
            ".issue-01.stale.tmp.old",
            ".issue-01.stale.tmp.discard",
        ):
            stale = parent / name
            stale.mkdir()
            (stale / "inner.txt").write_text("old", encoding="utf-8")
        outside_dir = self.base / "outside-stale"
        outside_dir.mkdir()
        (outside_dir / "keep.txt").write_text("KEEP", encoding="utf-8")
        (parent / ".issue-01.link.tmp").symlink_to(
            outside_dir, target_is_directory=True
        )
        build_module = self.load_script("print_handoff.py", "stale_build")
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_ok(
            code, out, err, "ok (1 issues, 1 folders written)"
        )
        self.assertEqual(
            sorted(path.name for path in parent.iterdir()), ["issue-01"]
        )
        self.assertEqual(
            sorted(path.name for path in folder.iterdir()),
            ["checklist.txt", "delivery-note.txt", "issue-01.pdf"],
        )
        self.assertEqual(
            (outside_dir / "keep.txt").read_text(encoding="utf-8"), "KEEP"
        )
        self.assertEqual(self.temp_entries(), [])

        check_module = self.load_script("handoff_check.py", "stale_check")
        stale = parent / ".issue-01.after.tmp"
        stale.mkdir()
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/handoff/.issue-01.after.tmp: stale temporary "
            "entry is present",
        )
        stale.rmdir()

    def test_read_only_old_file_refused_without_half_write(self):
        folder = self.seed_handoff()
        old_file = folder / "old-notes.txt"
        old_file.write_text("old", encoding="utf-8")
        old_file.chmod(0o444)
        try:
            original = self.snapshot()
            build_module = self.load_script("print_handoff.py", "ro_old")
            with mock.patch.object(
                build_module, "run_pdf_build", return_value="ok"
            ):
                code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01/old-notes.txt: "
                "file is read-only",
            )
            self.assertEqual(self.snapshot(), original)
            self.assertEqual(self.temp_entries(), [])
        finally:
            old_file.chmod(0o644)

    def test_build_folder_unwritable_or_not_folder_refused(self):
        build_module = self.load_script("print_handoff.py", "ro_build")
        build_path = self.repo / "build"
        build_path.write_text("not a folder", encoding="utf-8")
        code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: cannot write build/handoff/issue-01: parent path is "
            "not a folder",
        )
        build_path.unlink()

        build_path.mkdir()
        (build_path / "handoff").write_text("not a folder", encoding="utf-8")
        code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: cannot write build/handoff/issue-01: parent path is "
            "not a folder",
        )
        (build_path / "handoff").unlink()

        build_path.chmod(0o555)
        try:
            code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: cannot write build/handoff/issue-01: folder is "
                "read-only",
            )
            self.assertEqual(list(build_path.iterdir()), [])
        finally:
            build_path.chmod(0o755)
            build_path.rmdir()

    def test_cap_boundary_and_over_cap_refused(self):
        folder = self.seed_handoff()
        original = self.snapshot()
        total = sum(len(data) for data in original.values())
        build_module = self.load_script("print_handoff.py", "cap_build")
        check_module = self.load_script("handoff_check.py", "cap_check")
        expected = (
            f"Error: build/handoff/issue-01: folder is too large: {total} "
            f"bytes; cap is {total - 1} bytes"
        )

        check_module.MAX_HANDOFF_BYTES = total
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_ok(
            code, out, err, "ok (3 files, 11 note lines, 0 problems)"
        )
        check_module.MAX_HANDOFF_BYTES = total - 1
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(code, out, err, expected)

        build_module.MAX_HANDOFF_BYTES = total - 1
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(code, out, err, expected)
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(
            sorted(path.name for path in folder.parent.iterdir()),
            ["issue-01"],
        )

    def test_absent_or_malformed_pdf_refused_by_build_and_check(self):
        build_module = self.load_script("print_handoff.py", "pdf_build")
        check_module = self.load_script("handoff_check.py", "pdf_check")
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/pdf/issue-01.pdf is not found",
        )
        self.assertFalse((self.repo / "build" / "handoff").exists())

        pdf_path = self.repo / "build" / "pdf" / "issue-01.pdf"
        pdf_path.mkdir(parents=True)
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/pdf/issue-01.pdf: not a regular file",
        )
        pdf_path.rmdir()

        self.seed_pdf()
        pdf_path.chmod(0o000)
        try:
            with mock.patch.object(
                build_module, "run_pdf_build", return_value="ok"
            ):
                code, out, err = self.run_inprocess(build_module, [])
            self.assert_inprocess_error(
                code,
                out,
                err,
                "Error: build/pdf/issue-01.pdf: cannot read: "
                "permission denied",
            )
        finally:
            pdf_path.chmod(0o644)

        folder = self.seed_handoff()
        original = self.snapshot()
        pdf_path.write_bytes(b"not a pdf\n")
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/pdf/issue-01.pdf: not a valid PDF: missing PDF "
            "header",
        )
        self.assertEqual(self.snapshot(), original)
        folder_pdf = folder / "issue-01.pdf"
        folder_pdf.unlink()
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/handoff/issue-01: note names missing file: "
            "issue-01.pdf",
        )

        malformed = b"not a pdf\n"
        folder_pdf.write_bytes(malformed)
        self.rewrite_note(
            build_module, folder, self.cache["files"]["checklist.txt"], malformed
        )
        code, out, err = self.run_inprocess(check_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: build/handoff/issue-01/issue-01.pdf: not a valid PDF: "
            "missing PDF header",
        )

    def test_temp_creation_mkdir_and_multi_issue_failures_clean_up(self):
        folder = self.seed_handoff()
        original = self.snapshot()
        build_module = self.load_script("print_handoff.py", "disk")
        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ), mock.patch.object(
            build_module.tempfile,
            "mkdtemp",
            side_effect=OSError(errno.ENOSPC, "disk full"),
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: cannot write build/handoff/issue-01: disk full",
        )
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(
            sorted(path.name for path in folder.parent.iterdir()),
            ["issue-01"],
        )
        self.assertEqual(self.temp_entries(), [])

        shutil.rmtree(folder.parent)
        self.seed_pdf()
        original_mkdir = Path.mkdir

        def fake_mkdir(path_self, *args, **kwargs):
            if path_self.as_posix() == "build/handoff":
                raise OSError(errno.ENOSPC, "disk full")
            return original_mkdir(path_self, *args, **kwargs)

        with mock.patch.object(
            build_module, "run_pdf_build", return_value="ok"
        ), mock.patch.object(
            Path, "mkdir", autospec=True, side_effect=fake_mkdir
        ):
            code, out, err = self.run_inprocess(build_module, [])
        self.assert_inprocess_error(
            code,
            out,
            err,
            "Error: cannot write build/handoff: disk full",
        )
        self.assertFalse((self.repo / "build" / "handoff").exists())
        self.assertEqual(self.temp_entries(), [])

        multi_module = self.load_script("print_handoff.py", "multi")
        parent = self.repo / "build" / "handoff"
        parent.mkdir(parents=True)
        old = {}
        for issue in ("issue-01", "issue-02"):
            old_dir = parent / issue
            old_dir.mkdir()
            (old_dir / "old.txt").write_text(issue, encoding="utf-8")
            old[issue] = self.snapshot(old_dir)
        jobs = [
            ("issue-01", {"checklist.txt": b"new one\n"}),
            ("issue-02", {"checklist.txt": b"new two\n"}),
        ]
        real_replace = multi_module.os.replace

        def flaky_replace(src, dst):
            src_path = Path(src)
            dst_path = Path(dst)
            if (
                src_path.name.startswith(".issue-02.")
                and not src_path.name.endswith(".old")
                and dst_path.name == "issue-02"
            ):
                raise OSError(errno.ENOSPC, "disk full")
            return real_replace(src, dst)

        with mock.patch.object(
            multi_module.os, "replace", side_effect=flaky_replace
        ):
            with self.assertRaises(multi_module.HandoffError) as caught:
                multi_module.write_handoffs_atomic(self.repo, jobs)
        self.assertEqual(
            str(caught.exception),
            "cannot write build/handoff/issue-02: disk full",
        )
        for issue in ("issue-01", "issue-02"):
            self.assertEqual(self.snapshot(parent / issue), old[issue])
        self.assertEqual(
            sorted(path.name for path in parent.iterdir()),
            ["issue-01", "issue-02"],
        )
        self.assertEqual(self.temp_entries(), [])

        multi_module.write_handoffs_atomic(self.repo, jobs)
        self.assertEqual(
            self.snapshot(parent / "issue-01"),
            {"checklist.txt": b"new one\n"},
        )
        self.assertEqual(
            self.snapshot(parent / "issue-02"),
            {"checklist.txt": b"new two\n"},
        )
        self.assertEqual(self.temp_entries(), [])

    def test_socket_guard_blocks_a_real_socket_attempt(self):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import socket; socket.socket().connect(('127.0.0.1', 9))",
            ],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        text = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, text)
        self.assertIn("network use is blocked", text)


if __name__ == "__main__":
    unittest.main()
