"""Adversarial hardening tests for build_reader.py and build_epub.py."""

import base64
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
READER = REPO / "scripts" / "build_reader.py"
EPUB = REPO / "scripts" / "build_epub.py"
READER_OUT = Path("build") / "reader.html"
EPUB_OUT = Path("build") / "unacceptable.epub"
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zt9sAAAAASUVORK5CYII="
)
GIF = b"GIF89a" + b"\x00" * 16
BOOK_TITLE = "Hardening Fixture"
BOOK_LANGUAGE = "en"
OPF_NS = "http://www.idpf.org/2007/opf"
XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"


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


def script_text(title, pages):
    """Build a script from pages: [(page_number, [panel_number, ...]), ...]."""
    parts = [
        f"# {title}",
        "",
        "Status: script",
        f"Page count: {len(pages)}",
        "Canon references (character and faction IDs): none",
        "Game tie-in (class, ability, level), if any:",
        "",
        "## Summary",
        "Fixture summary.",
        "",
    ]
    for page_number, panels in pages:
        parts.append(f"## Page {page_number}")
        for panel_number in panels:
            parts.extend(
                [
                    f"### Panel {panel_number}",
                    "- Shot / framing: Wide shot",
                    f"- Action: PANEL_{page_number}_{panel_number}",
                    f"- Caption: Caption {page_number} {panel_number}",
                    "- Dialogue (FIXTURE):",
                    "- SFX:",
                    "- Art notes:",
                    "",
                ]
            )
    parts.extend(
        [
            "## Continuity checks",
            "- [ ] Characters match Canon files",
            "- [ ] Timeline matches Canon timeline",
            "- [ ] New canon facts logged in CANON-CHANGELOG.md",
            "",
        ]
    )
    return "\n".join(parts)


class BuildHardeningBase(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def write_readme(self, root, title=BOOK_TITLE, language=BOOK_LANGUAGE):
        lines = []
        if title is not None:
            lines.append(f"# {title}")
            lines.append("")
        if language is not None:
            lines.append(f"Language: {language}")
            lines.append("")
        lines.append("Fixture book.")
        path = root / "README.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def write_script(self, root, text, issue="issue-01"):
        folder = root / "script" / issue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "script.md"
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def write_images(self, root, issue, count, data=TINY_PNG):
        folder = root / "panels" / issue
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for number in range(1, count + 1):
            path = folder / f"{issue}_p{number:02d}_inks.png"
            path.write_bytes(data)
            paths.append(path)
        return paths

    def write_issue(
        self,
        root,
        issue="issue-01",
        title="Issue 01: Fixture",
        pages=((1, [1]),),
        image_count=None,
    ):
        self.write_script(root, script_text(title, list(pages)), issue=issue)
        if image_count is None:
            image_count = sum(len(panels) for _, panels in pages)
        self.write_images(root, issue, image_count)
        return root

    def make_repo(self, with_readme=True):
        root = self.make_temp()
        if with_readme:
            self.write_readme(root)
        self.write_issue(
            root,
            "issue-01",
            "Issue 01: First Issue",
            [(1, [1, 2]), (2, [1])],
        )
        self.write_issue(
            root,
            "issue-02",
            "Issue 02: Second Issue",
            [(1, [1])],
        )
        return root

    @staticmethod
    def run_builder(script, root, *args):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_refused(self, result, root, needle=None):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "", combined)
        self.assertNotIn("Traceback", combined)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn(str(root), result.stdout)
        if needle is not None:
            self.assertIn(needle, result.stdout)
        build = root / "build"
        if build.exists():
            self.assertEqual(
                sorted(path.name for path in build.iterdir() if path.name != "index.html"),
                [],
                list(build.iterdir()),
            )

    def assert_refused_keeping_old(self, result, root, relative, old_bytes):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "", combined)
        self.assertNotIn("Traceback", combined)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        target = root / relative
        self.assertEqual(target.read_bytes(), old_bytes)
        self.assertEqual(
            sorted(path.name for path in target.parent.iterdir()),
            [target.name],
            list(target.parent.iterdir()),
        )

    def make_old_output(self, root, relative, data=b"OLD OUTPUT"):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def restore_mode(self, path, mode=0o644):
        self.addCleanup(lambda p=path, m=mode: p.chmod(m) if p.exists() else None)
        path.chmod(0)


class TestMissingAndBadInputs(BuildHardeningBase):
    def test_missing_input_file_is_refused_plainly(self):
        cases = (
            ("reader-missing-script-folder", READER, "script/"),
            ("reader-missing-script-file", READER, "script/issue-01/script.md"),
            ("epub-missing-readme", EPUB, "README.md"),
            ("epub-missing-script-file", EPUB, "script/issue-01/script.md"),
        )
        for label, script, needle in cases:
            with self.subTest(case=label):
                root = self.make_temp()
                if label == "reader-missing-script-folder":
                    pass
                elif label == "epub-missing-readme":
                    (root / "script").mkdir()
                else:
                    if label == "epub-missing-script-file":
                        self.write_readme(root)
                    (root / "script" / "issue-01").mkdir(parents=True)
                    (root / "script" / "issue-01" / "notes.txt").write_text(
                        "placeholder\n", encoding="utf-8"
                    )
                result = self.run_builder(script, root)
                self.assert_refused(result, root, needle)

    def test_empty_input_is_refused_plainly(self):
        for label, builder in (("reader", READER), ("epub", EPUB)):
            for case in ("zero-script", "blank-script", "empty-page", "empty-lettering"):
                with self.subTest(builder=label, case=case):
                    root = self.make_temp()
                    self.write_readme(root)
                    if case == "zero-script":
                        self.write_script(root, b"")
                    elif case == "blank-script":
                        self.write_script(root, " \n\t\n")
                    elif case == "empty-page":
                        self.write_script(root, "# Issue 01: Empty\n\n## Page 1\n")
                    else:
                        self.write_issue(root)
                        (root / "lettering").mkdir()
                        (root / "lettering" / "issue-01.md").write_bytes(b"")
                    result = self.run_builder(builder, root)
                    self.assert_refused(result, root)

        root = self.make_temp()
        self.write_readme(root, title=None, language=BOOK_LANGUAGE)
        result = self.run_builder(EPUB, root)
        self.assert_refused(result, root, "README.md")

        root = self.make_temp()
        (root / "README.md").write_bytes(b"")
        result = self.run_builder(EPUB, root)
        self.assert_refused(result, root, "README.md")

    def test_unreadable_input_is_refused_plainly(self):
        for label, builder in (("reader", READER), ("epub", EPUB)):
            with self.subTest(builder=label, case="script"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                script = root / "script" / "issue-01" / "script.md"
                self.restore_mode(script)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "script/issue-01/script.md")

            with self.subTest(builder=label, case="lettering"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                (root / "lettering").mkdir()
                lettering = root / "lettering" / "issue-01.md"
                lettering.write_text(
                    "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
                    "- Captions: Fixture caption.\n",
                    encoding="utf-8",
                )
                self.restore_mode(lettering)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "lettering/issue-01.md")

            with self.subTest(builder=label, case="image"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                image = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
                self.restore_mode(image)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "issue-01_p01_inks.png")

        root = self.make_temp()
        readme = self.write_readme(root)
        self.write_issue(root)
        self.restore_mode(readme)
        result = self.run_builder(EPUB, root)
        self.assert_refused(result, root, "README.md")

    def test_wrong_content_type_is_refused_plainly(self):
        for label, builder in (("reader", READER), ("epub", EPUB)):
            with self.subTest(builder=label, case="gif-image"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root, image_count=0)
                image = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
                image.write_bytes(GIF)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "allowed type")

            with self.subTest(builder=label, case="lettering-directory"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                (root / "lettering" / "issue-01.md").mkdir(parents=True)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "lettering/issue-01.md")

            with self.subTest(builder=label, case="script-directory"):
                root = self.make_temp()
                self.write_readme(root)
                (root / "script" / "issue-01" / "script.md").mkdir(parents=True)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "script/issue-01/script.md")

        root = self.make_temp()
        self.write_issue(root)
        (root / "README.md").mkdir()
        result = self.run_builder(EPUB, root)
        self.assert_refused(result, root, "README.md")

    def test_missing_image_is_refused_plainly(self):
        for label, builder in (("reader", READER), ("epub", EPUB)):
            with self.subTest(builder=label):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(
                    root,
                    pages=[(1, [1, 2])],
                    image_count=1,
                )
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "page 1 panel 2")

    def test_missing_required_metadata_is_refused_plainly(self):
        cases = (
            ("no-title", None, "en", "title"),
            ("no-language", "Metadata Book", None, "language"),
            ("bad-language", "Metadata Book", "en_US!", "language"),
        )
        for label, title, language, needle in cases:
            with self.subTest(case=label):
                root = self.make_temp()
                self.write_readme(root, title=title, language=language)
                self.write_issue(root)
                result = self.run_builder(EPUB, root)
                self.assert_refused(result, root, needle)
                self.assertIn("README.md", result.stdout)

    def test_duplicate_section_id_is_refused_plainly(self):
        for label, builder in (("reader", READER), ("epub", EPUB)):
            with self.subTest(builder=label, case="duplicate-page"):
                root = self.make_temp()
                self.write_readme(root)
                text = (
                    "# Issue 01: Duplicate Page\n\n"
                    "## Page 1\n### Panel 1\n- Action: ONE\n\n"
                    "## Page 1\n### Panel 2\n- Action: TWO\n"
                )
                self.write_script(root, text)
                self.write_images(root, "issue-01", 2)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "repeated")

            with self.subTest(builder=label, case="duplicate-panel"):
                root = self.make_temp()
                self.write_readme(root)
                text = (
                    "# Issue 01: Duplicate Panel\n\n"
                    "## Page 1\n### Panel 1\n- Action: ONE\n\n"
                    "### Panel 1\n- Action: TWO\n"
                )
                self.write_script(root, text)
                self.write_images(root, "issue-01", 2)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "duplicate")

    def test_outside_path_and_symlink_are_refused_plainly(self):
        for label, builder in (("reader", READER), ("epub", EPUB)):
            with self.subTest(builder=label, case="lettering-folder-symlink"):
                root = self.make_temp()
                outside = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                (outside / "issue-01.md").write_text(
                    "# Lettering: issue-01\n", encoding="utf-8"
                )
                (root / "lettering").symlink_to(outside, target_is_directory=True)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root)

            with self.subTest(builder=label, case="lettering-file-symlink"):
                root = self.make_temp()
                outside = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                target = outside / "issue-01.md"
                target.write_text(
                    "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
                    "- Captions: Fixture caption.\n",
                    encoding="utf-8",
                )
                (root / "lettering").mkdir()
                (root / "lettering" / "issue-01.md").symlink_to(target)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "symlink")

            with self.subTest(builder=label, case="script-file-symlink"):
                root = self.make_temp()
                self.write_readme(root)
                (root / "docs").mkdir()
                target = root / "docs" / "real-script.md"
                target.write_text(script_text("Issue 01: Fixture", [(1, [1])]), encoding="utf-8")
                folder = root / "script" / "issue-01"
                folder.mkdir(parents=True)
                (folder / "script.md").symlink_to(target)
                self.write_images(root, "issue-01", 1)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "symlink")

            with self.subTest(builder=label, case="image-symlink"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                outside = self.make_temp()
                target = outside / "art.png"
                target.write_bytes(TINY_PNG)
                image = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
                image.unlink()
                image.symlink_to(target)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "symlink")

            with self.subTest(builder=label, case="panels-folder-outside"):
                root = self.make_temp()
                outside = self.make_temp()
                self.write_readme(root)
                self.write_script(
                    root,
                    script_text("Issue 01: Fixture", [(1, [1])]),
                )
                outside_panels = outside / "panels" / "issue-01"
                outside_panels.mkdir(parents=True)
                (outside_panels / "issue-01_p01_inks.png").write_bytes(
                    TINY_PNG
                )
                (root / "panels").symlink_to(
                    outside / "panels", target_is_directory=True
                )
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "symlink")


class TestHugeAndHostileInputs(BuildHardeningBase):
    def test_huge_input_is_refused_plainly(self):
        for label, builder in (("reader", READER), ("epub", EPUB)):
            with self.subTest(builder=label, case="huge-script"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                script = root / "script" / "issue-01" / "script.md"
                with open(script, "wb") as handle:
                    handle.truncate(8 * 1024 * 1024 + 1)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "large")

            with self.subTest(builder=label, case="huge-lettering"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                (root / "lettering").mkdir()
                with open(root / "lettering" / "issue-01.md", "wb") as handle:
                    handle.write(b"x\n" * 500_001)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "large")

        with self.subTest(builder="epub", case="huge-readme"):
            root = self.make_temp()
            readme = self.write_readme(root)
            with open(readme, "wb") as handle:
                handle.write(b"# Title\n\nLanguage: en\n\n")
                handle.write(b"x\n" * 500_001)
            self.write_issue(root)
            result = self.run_builder(EPUB, root)
            self.assert_refused(result, root, "large")

        for label, builder in (("reader", READER), ("epub", EPUB)):
            with self.subTest(builder=label, case="huge-image"):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root)
                image = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
                with open(image, "wb") as handle:
                    handle.write(TINY_PNG)
                    handle.truncate(64 * 1024 * 1024 + 1)
                result = self.run_builder(builder, root)
                self.assert_refused(result, root, "large")

    def test_control_and_xml_invalid_text_is_refused_plainly(self):
        cases = (
            ("control", "- Action: bad \x01 control\n", "control"),
            ("nul", "- Action: bad \x00 nul\n", "control"),
            ("xml-invalid", "- Action: bad \ufffe char\n", "invalid"),
        )
        for label, builder in (("reader", READER), ("epub", EPUB)):
            for case, line, needle in cases:
                with self.subTest(builder=label, case=case):
                    root = self.make_temp()
                    self.write_readme(root)
                    text = script_text("Issue 01: Hostile", [(1, [1])]).replace(
                        "- Action: PANEL_1_1\n", line
                    )
                    line_no = next(
                        number
                        for number, value in enumerate(text.splitlines(), start=1)
                        if value == line.rstrip("\n")
                    )
                    self.write_script(root, text)
                    self.write_images(root, "issue-01", 1)
                    result = self.run_builder(builder, root)
                    self.assert_refused(result, root, needle)
                    self.assertIn("script/issue-01/script.md", result.stdout)
                    self.assertIn(f"line {line_no}", result.stdout)

    def test_broken_html_and_xhtml_fragments_are_refused_with_no_output(self):
        root = self.make_repo()
        reader_code = (
            "import sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import build_reader\n"
            "build_reader.render_reader = lambda issues: (\n"
            "    '<!doctype html><html><body><div></body></html>', 0, 0)\n"
            "try:\n"
            "    build_reader.main()\n"
            "except SystemExit as exc:\n"
            "    raise SystemExit(exc.code)\n"
            "raise SystemExit(0)\n"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", reader_code, str(REPO / "scripts")],
            cwd=root, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertFalse((root / READER_OUT).exists())

        epub_code = (
            "import sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import build_epub\n"
            "original = build_epub.build_entries\n"
            "def broken(root):\n"
            "    entries, pages, images = original(root)\n"
            "    entries['OEBPS/page-001.xhtml'] = (\n"
            "        '<html xmlns=\"http://www.w3.org/1999/xhtml\"><body>'\n"
            "        '<div></body></html>').encode('utf-8')\n"
            "    return entries, pages, images\n"
            "build_epub.build_entries = broken\n"
            "try:\n"
            "    build_epub.main()\n"
            "except SystemExit as exc:\n"
            "    raise SystemExit(exc.code)\n"
            "raise SystemExit(0)\n"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", epub_code, str(REPO / "scripts")],
            cwd=root, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertFalse((root / EPUB_OUT).exists())


class TestAtomicityDeterminismAndParity(BuildHardeningBase):
    def test_existing_output_is_preserved_and_no_temp_file_is_left(self):
        for label, builder, relative in (
            ("reader", READER, READER_OUT),
            ("epub", EPUB, EPUB_OUT),
        ):
            with self.subTest(builder=label):
                root = self.make_temp()
                self.write_readme(root)
                self.write_issue(root, image_count=0)
                image = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
                image.write_bytes(GIF)
                old = b"OLD OUTPUT BYTES"
                self.make_old_output(root, relative, old)
                result = self.run_builder(builder, root)
                self.assert_refused_keeping_old(
                    result, root, relative, old
                )

    def test_two_builds_are_byte_identical(self):
        root = self.make_repo()
        for label, builder, relative in (
            ("reader", READER, READER_OUT),
            ("epub", EPUB, EPUB_OUT),
        ):
            with self.subTest(builder=label):
                first = self.run_builder(builder, root)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                first_bytes = (root / relative).read_bytes()
                second = self.run_builder(builder, root)
                self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
                self.assertEqual((root / relative).read_bytes(), first_bytes)
        archive = zipfile.ZipFile(root / EPUB_OUT)
        self.addCleanup(archive.close)
        names = archive.namelist()
        self.assertEqual(names[0], "mimetype")
        self.assertEqual(names[1:], sorted(names[1:]))
        for info in archive.infolist():
            self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
        self.assertEqual(archive.read("mimetype"), b"application/epub+zip")

    def test_reader_and_epub_ship_the_same_source_list(self):
        root = self.make_repo()
        reader_result = self.run_builder(READER, root)
        self.assertEqual(
            reader_result.returncode, 0,
            reader_result.stdout + reader_result.stderr,
        )
        epub_result = self.run_builder(EPUB, root)
        self.assertEqual(
            epub_result.returncode, 0,
            epub_result.stdout + epub_result.stderr,
        )
        expected_pages = [
            (1, [1, 2]),
            (2, [1]),
            (3, [1]),
        ]
        reader_html = (root / READER_OUT).read_text(encoding="utf-8")
        reader_pages = [
            int(number)
            for number in re.findall(r'<section class="page" data-page="(\d+)"', reader_html)
        ]
        self.assertEqual(
            reader_pages,
            [number for number, _ in expected_pages],
        )
        reader_panels = re.findall(
            r'<img src="data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=]+" '
            r'alt="Page (\d+) Panel (\d+) art"',
            reader_html,
        )
        self.assertEqual(
            [(int(page), int(panel)) for page, panel in reader_panels],
            [
                (page_number, panel)
                for page_number, panels in expected_pages
                for panel in panels
            ],
        )

        archive = zipfile.ZipFile(root / EPUB_OUT)
        self.addCleanup(archive.close)
        package = ET.fromstring(archive.read("OEBPS/content.opf"))
        manifest = {
            item.get("id"): item.get("href")
            for item in package.findall(f"{{{OPF_NS}}}manifest/{{{OPF_NS}}}item")
        }
        spine = [
            manifest[itemref.get("idref")]
            for itemref in package.findall(f"{{{OPF_NS}}}spine/{{{OPF_NS}}}itemref")
        ]
        page_docs = [href for href in spine if href.startswith("page-")]
        self.assertEqual(
            page_docs,
            [f"page-{number:03d}.xhtml" for number, _ in expected_pages],
        )
        epub_panels = []
        for href in page_docs:
            doc = ET.fromstring(archive.read(f"OEBPS/{href}"))
            for element in doc.iter(f"{{{XHTML_NS}}}img"):
                alt = element.get("alt", "")
                match = re.fullmatch(r"Page (\d+) Panel (\d+) art", alt)
                self.assertIsNotNone(match, alt)
                epub_panels.append((int(match.group(1)), int(match.group(2))))
        self.assertEqual(
            epub_panels,
            [
                (page_number, panel)
                for page_number, panels in expected_pages
                for panel in panels
            ],
        )


if __name__ == "__main__":
    unittest.main()
