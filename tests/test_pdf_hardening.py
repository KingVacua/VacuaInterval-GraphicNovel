"""Hardening tests for scripts/build_pdf.py and scripts/pdf_check.py."""

import contextlib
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


def required_pixels(inches, ppi):
    return int(math.ceil(float(inches) * float(ppi) - 1e-9))


def page_pixels(rules):
    ppi = float(rules["required_ppi"])
    return (
        required_pixels(rules["page_size"]["width"]["in"], ppi),
        required_pixels(rules["page_size"]["height"]["in"], ppi),
    )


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


def png_header_only(width, height):
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    )


def jpeg_header_only(width, height):
    sof = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00"
    return b"\xff\xd8\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof


def full_page_pngs():
    if "pages" not in _PNG_CACHE:
        rules = read_rules()
        width, height = page_pixels(rules)
        _PNG_CACHE["pages"] = [
            make_png(width, height, value)
            for value in (80, 110, 140, 170)
        ]
    return _PNG_CACHE["pages"]


def make_script(numbers=None, page_count=None):
    if numbers is None:
        numbers = list(range(1, (page_count or 4) + 1))
    if page_count is None:
        page_count = len(numbers)
    lines = [
        "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT",
        "",
        "Status: script",
        f"Page count: {page_count}",
        "Canon references (character and faction IDs): none",
        "Game tie-in (class, ability, level), if any:",
        "",
        "## Summary",
        "TEST FIXTURE ONLY. This is fake test text, not story text and not canon.",
        "",
    ]
    for number in numbers:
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


class TestPdfHardening(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b72-test-")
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

    def make_issue(self, issue="issue-01"):
        script_dir = self.repo / "script" / issue
        script_dir.mkdir(parents=True, exist_ok=True)
        (script_dir / "script.md").write_text(
            make_script(), encoding="utf-8"
        )
        pages_dir = self.repo / "pages" / issue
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

    def assert_single_error(self, result, expected=None, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn(str(self.base), lines[0])
        if expected is not None:
            self.assertEqual(lines[0], expected)
        for needle in needles:
            self.assertIn(needle, lines[0])
        return lines[0]

    def assert_ok(self, result, expected):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(result.stdout.strip(), expected, text)
        self.assertNotIn(str(self.base), text)

    def reset_issue(self):
        shutil.rmtree(self.repo / "pages")
        shutil.rmtree(self.repo / "script")
        if (self.repo / "build").exists():
            shutil.rmtree(self.repo / "build")
        self.make_issue()

    def write_rules(self, data):
        (self.repo / "spec" / "print_rules.json").write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8"
        )

    def build_clean(self):
        result = self.run_tool("build_pdf.py")
        self.assert_ok(result, "ok (1 issues, 4 pages written)")
        return self.repo / "build" / "pdf" / "issue-01.pdf"

    def tmp_files(self):
        if not (self.repo / "build").exists():
            return []
        return sorted(
            path.relative_to(self.repo).as_posix()
            for path in (self.repo / "build").rglob("*")
            if path.is_file() and path.suffix == ".tmp"
        )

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
        return code, out.getvalue(), err.getvalue()

    def test_symlinked_page_image_refused_by_build_and_check(self):
        outside = self.base / "outside.png"
        page = self.repo / "pages" / "issue-01" / "page-01.png"
        original = page.read_bytes()
        outside.write_bytes(original)
        page.unlink()
        page.symlink_to(outside)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.png: path is a symlink; "
            "refusing to read outside the repo",
        )
        self.assertFalse((self.repo / "build").exists())
        self.assertEqual(outside.read_bytes(), original)

        page.unlink()
        page.write_bytes(original)
        pdf_path = self.build_clean()
        old_pdf = pdf_path.read_bytes()
        page.unlink()
        page.symlink_to(outside)
        result = self.run_tool("pdf_check.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.png: path is a symlink; "
            "refusing to read outside the repo",
        )
        self.assertEqual(pdf_path.read_bytes(), old_pdf)
        self.assertEqual(outside.read_bytes(), original)

    def test_path_outside_repo_refused_by_both_tools(self):
        result = self.run_tool("build_pdf.py", "--issue", "../outside")
        self.assert_single_error(
            result,
            "Error: ../outside: path is outside the repository",
        )
        outside_issue = self.base / "outside"
        result = self.run_tool(
            "build_pdf.py", "--issue", str(outside_issue)
        )
        self.assert_single_error(
            result,
            "Error: outside: path is outside the repository",
        )

        result = self.run_tool("pdf_check.py", "../outside.pdf")
        self.assert_single_error(
            result,
            "Error: ../outside.pdf: path is outside the repository",
        )
        result = self.run_tool(
            "pdf_check.py", str(self.base / "outside.pdf")
        )
        self.assert_single_error(
            result,
            "Error: outside.pdf: path is outside the repository",
        )
        self.assertFalse((self.repo / "build").exists())

    def test_zero_size_and_one_pixel_images_refused(self):
        pages = self.repo / "pages" / "issue-01"
        (pages / "page-01.png").write_bytes(b"")
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.png: not a readable image: "
            "file is empty",
        )
        self.assertFalse((self.repo / "build").exists())

        self.reset_issue()
        pages = self.repo / "pages" / "issue-01"
        (pages / "page-01.png").write_bytes(make_png(1, 1))
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.png: sides do not match the "
            "page shape: image is 1 x 1 pixels, page shape is "
            "6.625 x 10.187 in",
        )
        self.assertFalse((self.repo / "build").exists())

    def test_oversized_image_refused_by_pixel_and_file_caps(self):
        pages = self.repo / "pages" / "issue-01"
        (pages / "page-01.png").write_bytes(png_header_only(9999, 9999))
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.png: image is too large: "
            "page is above the size cap: image is 9999 x 9999 pixels, "
            "cap is 4130 x 6265 pixels",
        )
        self.assertFalse((self.repo / "build").exists())

        self.reset_issue()
        pages = self.repo / "pages" / "issue-01"
        (pages / "page-01.png").replace(pages / "page-01.jpg")
        (pages / "page-01.jpg").write_bytes(jpeg_header_only(5000, 7000))
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.jpg: image is too large: "
            "page is above the size cap: image is 5000 x 7000 pixels, "
            "cap is 4130 x 6265 pixels",
        )

        self.reset_issue()
        rules = read_rules()
        rules["size_cap"]["file_mb"] = 0.05
        self.write_rules(rules)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.png: image is too large: "
            "page is above the size cap: file is 0.1 MB, cap is 0.05 MB",
        )
        self.assertFalse((self.repo / "build").exists())

        self.write_rules(self.rules)
        pdf_path = self.build_clean()
        old_pdf = pdf_path.read_bytes()
        rules = read_rules()
        rules["size_cap"]["file_mb"] = 0.05
        self.write_rules(rules)
        result = self.run_tool("pdf_check.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.png: image is too large: "
            "page is above the size cap: file is 0.1 MB, cap is 0.05 MB",
        )
        self.assertEqual(pdf_path.read_bytes(), old_pdf)

    def test_non_image_files_named_png_and_jpg_refused(self):
        pages = self.repo / "pages" / "issue-01"
        (pages / "page-02.png").write_bytes(b"not an image at all" * 100)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-02.png: not a readable image: "
            "image is not a valid PNG or JPEG",
        )
        self.assertFalse((self.repo / "build").exists())

        self.reset_issue()
        pages = self.repo / "pages" / "issue-01"
        (pages / "page-01.png").unlink()
        (pages / "page-01.jpg").write_bytes(b"not an image at all" * 100)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-01.jpg: not a readable image: "
            "image is not a valid PNG or JPEG",
        )
        self.assertFalse((self.repo / "build").exists())

    def test_missing_or_invalid_print_rules_refused(self):
        rules_path = self.repo / "spec" / "print_rules.json"
        rules_path.unlink()
        for tool in ("build_pdf.py", "pdf_check.py"):
            result = self.run_tool(tool)
            self.assert_single_error(
                result,
                "Error: spec/print_rules.json is not found",
            )
        self.assertFalse((self.repo / "build").exists())

        cases = [
            (
                "missing page_size",
                lambda data: data.pop("page_size"),
                "Error: spec/print_rules.json: page_size must be an object",
            ),
            (
                "missing bleed",
                lambda data: data.pop("bleed"),
                "Error: spec/print_rules.json: bleed must be an object",
            ),
            (
                "missing trim",
                lambda data: data.pop("trim"),
                "Error: spec/print_rules.json: trim must be an object",
            ),
            (
                "missing ppi",
                lambda data: data.pop("required_ppi"),
                "Error: spec/print_rules.json: required_ppi must be a "
                "number above 0 and at most 2400",
            ),
            (
                "zero bleed",
                lambda data: data["bleed"].update({"in": 0, "mm": 0}),
                "Error: spec/print_rules.json: bleed in must be a positive "
                "number; bleed mm must be a positive number; page_size "
                "width in must equal trim width in plus two bleeds; "
                "page_size width mm must equal trim width mm plus two "
                "bleeds; page_size height in must equal trim height in "
                "plus two bleeds; page_size height mm must equal trim "
                "height mm plus two bleeds",
            ),
            (
                "bad ppi",
                lambda data: data.update({"required_ppi": 0}),
                "Error: spec/print_rules.json: required_ppi must be a "
                "number above 0 and at most 2400",
            ),
            (
                "wrong trim",
                lambda data: data["trim"]["height"].update({"in": 10.5}),
                "Error: spec/print_rules.json: trim height mm and in values "
                "do not agree (258.75 mm vs 10.5 in); page_size height "
                "in must equal trim height in plus two bleeds",
            ),
        ]
        for label, mutate, expected in cases:
            with self.subTest(case=label):
                data = read_rules()
                mutate(data)
                self.write_rules(data)
                for tool in ("build_pdf.py", "pdf_check.py"):
                    result = self.run_tool(tool)
                    self.assert_single_error(result, expected)
                self.assertFalse((self.repo / "build").exists())
        self.write_rules(self.rules)

    def test_page_number_gap_and_duplicate_refused(self):
        script = self.repo / "script" / "issue-01" / "script.md"
        script.write_text(make_script([1, 2, 4, 5]), encoding="utf-8")
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: script/issue-01/script.md: issue-01 page 4 is out of "
            "reading order; page 3 is missing before page 4.",
        )
        self.assertFalse((self.repo / "build").exists())

        script.write_text(make_script([1, 2, 3, 3]), encoding="utf-8")
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: script/issue-01/script.md: line 41: Page field is a "
            "duplicate page id: Page 3.",
        )
        self.assertFalse((self.repo / "build").exists())

        self.reset_issue()
        pages = self.repo / "pages" / "issue-01"
        (pages / "page-02.jpg").write_bytes(b"duplicate page image")
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-02.jpg: duplicate image for page 2 "
            "(page-02.png already exists)",
        )
        self.assertFalse((self.repo / "build").exists())

        self.reset_issue()
        (self.repo / "pages" / "issue-01" / "page-03.png").unlink()
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/: page 3 image is missing (expected "
            "page-03.png or page-03.jpg)",
        )

    def test_unwritable_and_symlinked_build_folders_refused(self):
        out = self.repo / "build" / "pdf"
        out.mkdir(parents=True)
        out.chmod(0o555)
        self.addCleanup(
            lambda: out.chmod(0o755) if out.exists() else None
        )
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: cannot write build/pdf/issue-01.pdf: folder is read-only",
        )
        self.assertEqual(list(out.iterdir()), [])
        out.chmod(0o755)
        shutil.rmtree(self.repo / "build")

        build_folder = self.repo / "build"
        build_folder.mkdir()
        build_folder.chmod(0o555)
        self.addCleanup(
            lambda: build_folder.chmod(0o755) if build_folder.exists() else None
        )
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: cannot write build/pdf/issue-01.pdf: folder is read-only",
        )
        build_folder.chmod(0o755)
        shutil.rmtree(build_folder)

        pdf_path = self.build_clean()
        old_pdf = pdf_path.read_bytes()
        pdf_path.chmod(0o444)
        self.addCleanup(
            lambda: pdf_path.chmod(0o644) if pdf_path.exists() else None
        )
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: cannot write build/pdf/issue-01.pdf: file is read-only",
        )
        self.assertEqual(pdf_path.read_bytes(), old_pdf)
        pdf_path.chmod(0o644)
        shutil.rmtree(self.repo / "build")

        outside = self.base / "outside"
        outside.mkdir()
        (self.repo / "build").symlink_to(outside, target_is_directory=True)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: cannot write build/pdf/issue-01.pdf: build/: path is a "
            "symlink; refusing to write through it",
        )
        self.assertEqual(list(outside.iterdir()), [])
        (self.repo / "build").unlink()

    def test_failed_replace_keeps_old_pdf_and_removes_temp(self):
        pdf_path = self.build_clean()
        old_pdf = pdf_path.read_bytes()
        module = load_module(
            "b72_build_pdf_atomic", self.repo / "scripts" / "build_pdf.py"
        )
        with mock.patch.object(
            module.os, "replace", side_effect=OSError("disk full")
        ):
            code, out, err = self.run_inprocess(module, [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines(),
            ["Error: cannot write build/pdf/issue-01.pdf: disk full"],
        )
        self.assertEqual(pdf_path.read_bytes(), old_pdf)
        self.assertEqual(
            sorted(path.name for path in pdf_path.parent.iterdir()),
            ["issue-01.pdf"],
        )
        self.assertEqual(self.tmp_files(), [])

        code, out, err = self.run_inprocess(module, [])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.strip(), "ok (1 issues, 4 pages written)")
        self.assertTrue(pdf_path.is_file())
        self.assertEqual(self.tmp_files(), [])

    def test_failure_on_later_page_keeps_old_pdf_and_no_partial(self):
        pdf_path = self.build_clean()
        old_pdf = pdf_path.read_bytes()
        page = self.repo / "pages" / "issue-01" / "page-03.png"
        page.write_bytes(b"not an image at all" * 100)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "Error: pages/issue-01/page-03.png: not a readable image: "
            "image is not a valid PNG or JPEG",
        )
        self.assertEqual(pdf_path.read_bytes(), old_pdf)
        self.assertEqual(
            sorted(path.name for path in pdf_path.parent.iterdir()),
            ["issue-01.pdf"],
        )
        self.assertEqual(self.tmp_files(), [])

    def test_built_pdf_size_cap_refused_by_build_and_check(self):
        pdf_path = self.build_clean()
        pdf_bytes = pdf_path.read_bytes()
        pdf_size = len(pdf_bytes)
        shutil.rmtree(self.repo / "build")

        build_module = load_module(
            "b72_build_pdf_cap", self.repo / "scripts" / "build_pdf.py"
        )
        build_module.MAX_PDF_BYTES = 100
        code, out, err = self.run_inprocess(build_module, [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines(),
            [
                f"Error: build/pdf/issue-01.pdf: built PDF is too large: "
                f"{pdf_size} bytes; cap is 100 bytes"
            ],
        )
        self.assertFalse((self.repo / "build").exists())

        pdf_path = self.build_clean()
        self.assertEqual(pdf_path.read_bytes(), pdf_bytes)
        check_module = load_module(
            "b72_pdf_check_cap", self.repo / "scripts" / "pdf_check.py"
        )
        with mock.patch.object(
            check_module.build_pdf, "MAX_PDF_BYTES", 100
        ):
            code, out, err = self.run_inprocess(check_module, [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines(),
            [
                f"Error: build/pdf/issue-01.pdf: built PDF is too large: "
                f"{pdf_size} bytes; cap is 100 bytes"
            ],
        )
        self.assertEqual(pdf_path.read_bytes(), pdf_bytes)
        self.assertEqual(self.tmp_files(), [])

        default_cap = load_module(
            "b72_build_pdf_default_cap", self.repo / "scripts" / "build_pdf.py"
        )
        self.assertEqual(default_cap.MAX_PDF_BYTES, 256 * 1024 * 1024)
        self.assertEqual(default_cap.format_byte_cap(default_cap.MAX_PDF_BYTES), "256 MB")

    def test_pdf_check_refuses_symlinked_pdf_for_issue_and_path(self):
        pdf_dir = self.repo / "build" / "pdf"
        pdf_dir.mkdir(parents=True)
        outside = self.base / "outside.pdf"
        outside.write_text("KEEP", encoding="utf-8")
        link = pdf_dir / "issue-01.pdf"
        link.symlink_to(outside)
        for args in (("--issue", "issue-01"), ("build/pdf/issue-01.pdf",)):
            with self.subTest(args=args):
                result = self.run_tool("pdf_check.py", *args)
                self.assert_single_error(
                    result,
                    "Error: build/pdf/issue-01.pdf: path is a symlink; "
                    "refusing to read outside the repo",
                )
        self.assertEqual(outside.read_text(encoding="utf-8"), "KEEP")
        link.unlink()

        inside = pdf_dir / "other.pdf"
        inside.write_text("KEEP", encoding="utf-8")
        link.symlink_to(inside)
        result = self.run_tool("pdf_check.py", "--issue", "issue-01")
        self.assert_single_error(
            result,
            "Error: build/pdf/issue-01.pdf: path is a symlink; "
            "refusing to read outside the repo",
        )
        self.assertEqual(inside.read_text(encoding="utf-8"), "KEEP")
        link.unlink()

        result = self.run_tool("pdf_check.py", "--issue", "issue-01")
        self.assert_single_error(
            result,
            "Error: build/pdf/issue-01.pdf is not found",
        )

    def test_pdf_check_malformed_pdf_refused_with_path(self):
        self.build_clean()
        pdf_path = self.repo / "build" / "pdf" / "issue-01.pdf"
        pdf_path.write_bytes(b"%PDF-1.4\n%%EOF\n")
        result = self.run_tool("pdf_check.py", "--issue", "issue-01")
        self.assert_single_error(
            result,
            "Error: build/pdf/issue-01.pdf: not a valid PDF: no objects",
        )
        self.assertEqual(
            sorted(path.name for path in pdf_path.parent.iterdir()),
            ["issue-01.pdf"],
        )

    def test_empty_repo_keeps_exact_ok_line(self):
        shutil.rmtree(self.repo / "pages")
        shutil.rmtree(self.repo / "script")
        build_result = self.run_tool("build_pdf.py")
        self.assert_ok(build_result, "ok (0 issues, 0 pages written)")
        check_result = self.run_tool("pdf_check.py")
        self.assert_ok(
            check_result,
            "ok (0 pages, 0 matched pages, 0 problems)",
        )
        self.assertFalse((self.repo / "build").exists())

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
