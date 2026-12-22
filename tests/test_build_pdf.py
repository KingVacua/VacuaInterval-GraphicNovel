"""Tests for scripts/build_pdf.py and scripts/pdf_check.py."""

import json
import math
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILD_PDF = REPO / "scripts" / "build_pdf.py"
PDF_CHECK = REPO / "scripts" / "pdf_check.py"
PRINT_CHECK = REPO / "scripts" / "print_check.py"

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


def trim_pixels(rules):
    ppi = float(rules["required_ppi"])
    return (
        required_pixels(rules["trim"]["width"]["in"], ppi),
        required_pixels(rules["trim"]["height"]["in"], ppi),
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


def full_page_pngs():
    if "pages" not in _PNG_CACHE:
        rules = read_rules()
        width, height = page_pixels(rules)
        _PNG_CACHE["pages"] = [
            make_png(width, height, value)
            for value in (80, 110, 140, 170)
        ]
    return _PNG_CACHE["pages"]


def make_script(page_count=4):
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
    for number in range(1, page_count + 1):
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


def drop_last_pdf_page(data):
    pages_marker = data.find(b"/Type /Pages")
    end = data.find(b"endobj", pages_marker)
    segment = data[pages_marker:end]
    kids_match = re.search(rb"/Kids\s*\[([^\]]*)\]", segment, re.S)
    kids_body = kids_match.group(1)
    refs = list(re.finditer(rb"\d+\s+0\s+R", kids_body))
    last = refs[-1]
    new_kids = (
        kids_body[: last.start()]
        + b" " * (last.end() - last.start())
        + kids_body[last.end() :]
    )
    segment = (
        segment[: kids_match.start(1)]
        + new_kids
        + segment[kids_match.end(1) :]
    )
    count_match = re.search(rb"/Count\s+(\d+)", segment)
    old_count = count_match.group(1)
    new_count = str(int(old_count) - 1).encode("ascii")
    if len(new_count) < len(old_count):
        new_count = new_count.rjust(len(old_count), b"0")
    segment = (
        segment[: count_match.start(1)]
        + new_count
        + segment[count_match.end(1) :]
    )
    return data[:pages_marker] + segment + data[end:]


def shrink_page_two(data, rules):
    page_w = float(rules["page_size"]["width"]["in"]) * 72.0
    page_h = float(rules["page_size"]["height"]["in"]) * 72.0
    old_w = f"{page_w:.3f}".encode("ascii")
    old_h = f"{page_h:.3f}".encode("ascii")
    pattern = re.compile(
        rb"(/Type /Page .*?/MediaBox \[0\.000 0\.000 )"
        + re.escape(old_w)
        + rb" "
        + re.escape(old_h)
        + rb"(\])",
        re.S,
    )
    matches = list(pattern.finditer(data))
    if len(matches) < 2:
        raise AssertionError("page 2 MediaBox not found in built PDF")
    match = matches[1]
    new_w = b"400.000"
    new_h = b"600.000"
    if len(new_w) != len(old_w):
        new_w = new_w.rjust(len(old_w), b"0")
    if len(new_h) != len(old_h):
        new_h = new_h.rjust(len(old_h), b"0")
    return (
        data[: match.start()]
        + match.group(1)
        + new_w
        + b" "
        + new_h
        + match.group(2)
        + data[match.end() :]
    )


class TestBuildPdf(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b71-test-")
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
        self.make_issue()
        self.rules = read_rules()

    def make_issue(self, issue="issue-01", with_pages=True):
        script_dir = self.repo / "script" / issue
        script_dir.mkdir(parents=True, exist_ok=True)
        (script_dir / "script.md").write_text(
            make_script(), encoding="utf-8"
        )
        if not with_pages:
            return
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
        self.assertEqual(
            list(self.tmpdir.iterdir()), [], "temporary folders left behind"
        )
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertNotIn("network use is blocked", result.stdout + result.stderr)
        return result

    def assert_single_error(self, result, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        for needle in needles:
            self.assertIn(needle, lines[0])
        return lines[0]

    def build_clean(self):
        result = self.run_tool("build_pdf.py")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(result.stdout.strip(), "ok (1 issues, 4 pages written)")
        return result

    def test_clean_fixture_builds_and_pdf_check_passes(self):
        self.build_clean()
        pdf_path = self.repo / "build" / "pdf" / "issue-01.pdf"
        self.assertTrue(pdf_path.is_file())
        data = pdf_path.read_bytes()
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"/MediaBox [0.000 0.000 495.000 751.464]", data)
        self.assertIn(b"/TrimBox [9.000 9.000 486.000 742.464]", data)
        self.assertEqual(
            sorted(path.name for path in pdf_path.parent.iterdir()),
            ["issue-01.pdf"],
        )
        result = self.run_tool("pdf_check.py")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (4 pages, 4 matched pages, 0 problems)",
        )
        self.assertNotIn("Traceback", text)

    def test_missing_page_image_is_refused_by_page_number(self):
        (self.repo / "pages" / "issue-01" / "page-03.png").unlink()
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "pages/issue-01/",
            "page 3 image is missing",
        )
        self.assertFalse(
            (self.repo / "build" / "pdf" / "issue-01.pdf").exists()
        )

    def test_wrong_shape_page_image_is_refused(self):
        trim_w, trim_h = trim_pixels(self.rules)
        (self.repo / "pages" / "issue-01" / "page-02.png").write_bytes(
            make_png(trim_h, trim_w)
        )
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "pages/issue-01/page-02.png",
            "sides do not match the page shape",
        )

    def test_wrong_size_page_image_is_refused(self):
        trim_w, trim_h = trim_pixels(self.rules)
        (self.repo / "pages" / "issue-01" / "page-02.png").write_bytes(
            make_png(trim_w - 1, trim_h - 1)
        )
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "pages/issue-01/page-02.png",
            "pixel size does not reach the required 300 pixels per inch",
        )

    def test_page_count_not_multiple_of_four_is_refused(self):
        (self.repo / "script" / "issue-01" / "script.md").write_text(
            make_script(3), encoding="utf-8"
        )
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "script/issue-01/script.md: issue-01 page count is 3; "
            "saddle-stitch needs a multiple of 4: need 1 filler page.",
        )

    def test_named_issue_pages_folder_missing_is_refused(self):
        self.make_issue("issue-02", with_pages=False)
        result = self.run_tool("build_pdf.py", "--issue", "issue-02")
        self.assert_single_error(
            result,
            "pages/issue-02/: folder is missing",
        )

    def test_output_folder_not_writable_is_refused(self):
        out = self.repo / "build" / "pdf"
        out.mkdir(parents=True)
        os.chmod(out, 0o555)
        self.addCleanup(os.chmod, out, 0o755)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "cannot write build/pdf/issue-01.pdf: folder is read-only",
        )

    def test_path_outside_repo_is_refused(self):
        result = self.run_tool("build_pdf.py", "--issue", "../outside")
        self.assert_single_error(
            result,
            "../outside: path is outside the repository",
        )

    def test_symlink_page_image_is_refused(self):
        outside = self.base / "outside.png"
        outside.write_bytes((self.repo / "pages" / "issue-01" / "page-01.png").read_bytes())
        page = self.repo / "pages" / "issue-01" / "page-01.png"
        page.unlink()
        page.symlink_to(outside)
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "pages/issue-01/page-01.png: path is a symlink; refusing to "
            "read outside the repo",
        )

    def test_image_too_large_is_refused(self):
        rules_path = self.repo / "spec" / "print_rules.json"
        rules = read_rules()
        rules["size_cap"]["file_mb"] = 0.000001
        rules_path.write_text(json.dumps(rules), encoding="utf-8")
        result = self.run_tool("build_pdf.py")
        self.assert_single_error(
            result,
            "pages/issue-01/page-01.png: image is too large",
            "size cap",
        )

    def test_empty_repo_prints_plain_empty_state(self):
        shutil.rmtree(self.repo / "pages")
        shutil.rmtree(self.repo / "script")
        build_result = self.run_tool("build_pdf.py")
        text = build_result.stdout + build_result.stderr
        self.assertEqual(build_result.returncode, 0, text)
        self.assertEqual(build_result.stderr, "", text)
        self.assertEqual(
            build_result.stdout.strip(), "ok (0 issues, 0 pages written)"
        )
        check_result = self.run_tool("pdf_check.py")
        text = check_result.stdout + check_result.stderr
        self.assertEqual(check_result.returncode, 0, text)
        self.assertEqual(check_result.stderr, "", text)
        self.assertEqual(
            check_result.stdout.strip(),
            "ok (0 pages, 0 matched pages, 0 problems)",
        )
        self.assertFalse((self.repo / "build" / "pdf").exists())

    def test_pdf_check_refuses_dropped_page(self):
        self.build_clean()
        pdf_path = self.repo / "build" / "pdf" / "issue-01.pdf"
        pdf_path.write_bytes(drop_last_pdf_page(pdf_path.read_bytes()))
        result = self.run_tool("pdf_check.py")
        self.assert_single_error(
            result,
            "build/pdf/issue-01.pdf: page 4 is missing "
            "(PDF has 3 pages, expected 4)",
        )

    def test_pdf_check_refuses_shrunk_page(self):
        self.build_clean()
        pdf_path = self.repo / "build" / "pdf" / "issue-01.pdf"
        pdf_path.write_bytes(
            shrink_page_two(pdf_path.read_bytes(), self.rules)
        )
        result = self.run_tool("pdf_check.py")
        self.assert_single_error(
            result,
            "build/pdf/issue-01.pdf: page 2 size is 400 x 600 pt",
            "expected 495 x 751.464 pt",
        )

    def test_pdf_check_refuses_wrong_page_order(self):
        self.build_clean()
        pages = self.repo / "pages" / "issue-01"
        first = (pages / "page-01.png").read_bytes()
        second = (pages / "page-02.png").read_bytes()
        (pages / "page-01.png").write_bytes(second)
        (pages / "page-02.png").write_bytes(first)
        result = self.run_tool("pdf_check.py")
        self.assert_single_error(
            result,
            "build/pdf/issue-01.pdf: page 1 image does not match "
            "pages/issue-01/page-01.png",
        )

    def test_temp_folders_are_removed_after_work(self):
        self.build_clean()
        result = self.run_tool("pdf_check.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(list(self.tmpdir.iterdir()), [])
        self.assertEqual(
            sorted(
                path.name
                for path in (self.repo / "build" / "pdf").iterdir()
            ),
            ["issue-01.pdf"],
        )
        self.assertFalse(any(self.base.glob("tmp/*.tmp")))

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

    def test_help_and_bad_arguments_are_plain(self):
        for script, usage in (
            (BUILD_PDF, "Usage: python scripts/build_pdf.py"),
            (PDF_CHECK, "Usage: python scripts/pdf_check.py"),
        ):
            with self.subTest(script=script.name):
                result = self.run_tool(script.name, "--help")
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertEqual(result.stderr, "")
                self.assertIn(usage, result.stdout)
        bad = self.run_tool("build_pdf.py", "--bogus")
        self.assert_single_error(bad, "unknown option")
        bad_check = self.run_tool("pdf_check.py", "../outside.pdf")
        self.assert_single_error(bad_check, "path is outside the repository")


if __name__ == "__main__":
    unittest.main()
