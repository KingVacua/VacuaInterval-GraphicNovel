"""Tests for scripts/build_epub.py and its single-file EPUB output."""

import base64
import random
import re
import shutil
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
EPUB_SCRIPT = REPO / "scripts" / "build_epub.py"
OUTPUT_REL = Path("build") / "unacceptable.epub"
BOOK_TITLE = "Test Book: Fixture Title"
BOOK_LANGUAGE = "en"
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zt9sAAAAASUVORK5CYII="
)
GIF = b"GIF89a" + b"\x00" * 16
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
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


def script_text(title, page_markers):
    pages = []
    for number, marker in enumerate(page_markers, start=1):
        pages.append(
            f"## Page {number}\n"
            "### Panel 1\n"
            "- Shot / framing: Wide shot\n"
            f"- Action: {marker}\n"
            f"- Caption: Caption for page {number}\n"
            f"- Dialogue (VACUA): Line for page {number}\n"
            "- SFX:\n"
            "- Art notes:\n\n"
        )
    return (
        f"# {title}\n\n"
        "Status: script\n"
        f"Page count: {len(page_markers)}\n"
        "Canon references (character and faction IDs): none\n"
        "Game tie-in (class, ability, level), if any:\n\n"
        "## Summary\n"
        "Placeholder summary.\n\n"
        + "".join(pages)
        + "## Continuity checks\n"
        "- [ ] Characters match Canon files\n"
        "- [ ] Timeline matches Canon timeline\n"
        "- [ ] New canon facts logged in CANON-CHANGELOG.md\n"
    )


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def outside_reference_problems(documents):
    """Return every outside script, stylesheet, image, font or fetch found."""
    problems = []
    for name, data in sorted(documents.items()):
        if isinstance(data, bytes):
            text = data.decode("utf-8", errors="replace")
        else:
            text = data
        lower = text.lower()
        for needle in (
            "@import",
            "@font-face",
            "@namespace",
            "url(",
            "javascript:",
            "fetch(",
            "xmlhttprequest",
            "eventsource",
            "sendbeacon",
        ):
            if needle in lower:
                problems.append(f"{name}: {needle}")
        if name.endswith(".css") and ("http://" in lower or "https://" in lower):
            problems.append(f"{name}: remote URL")
        if "<script" in lower:
            problems.append(f"{name}: script tag")
        if name.endswith((".xhtml", ".opf", ".xml")):
            try:
                root = ET.fromstring(text)
            except ET.ParseError as exc:
                problems.append(f"{name}: invalid XML: {exc}")
                continue
            tag = local_name(root.tag)
            if tag == "html":
                for element in root.iter():
                    kind = local_name(element.tag)
                    if kind in {
                        "script",
                        "iframe",
                        "object",
                        "embed",
                        "audio",
                        "video",
                        "source",
                    }:
                        problems.append(f"{name}: {kind} tag")
                    for attr, value in element.attrib.items():
                        attr_name = local_name(attr).lower()
                        if attr_name.startswith("on"):
                            problems.append(
                                f"{name}: event handler {attr_name}"
                            )
                        if attr_name in {
                            "src",
                            "href",
                            "poster",
                            "data",
                            "srcset",
                        }:
                            value_lower = value.strip().lower()
                            if value_lower.startswith(
                                ("http:", "https:", "//", "javascript:")
                            ):
                                problems.append(
                                    f"{name}: outside reference {value[:40]}"
                                )
                            if (
                                kind == "img"
                                and attr_name == "src"
                                and value_lower.startswith("data:")
                            ):
                                problems.append(
                                    f"{name}: image is not inside the zip"
                                )
    return problems


class TestBuildEpub(unittest.TestCase):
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
        lines.append("A test book.")
        (root / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def write_issue(self, root, issue, title, markers, image_panels=None):
        folder = root / "script" / issue
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "script.md").write_text(
            script_text(title, markers), encoding="utf-8"
        )
        panels = root / "panels" / issue
        panels.mkdir(parents=True, exist_ok=True)
        if image_panels is None:
            image_panels = list(range(1, len(markers) + 1))
        for panel in image_panels:
            (panels / f"{issue}_p{panel:02d}_inks.png").write_bytes(TINY_PNG)

    def make_repo(self, title=BOOK_TITLE, language=BOOK_LANGUAGE):
        root = self.make_temp()
        self.write_readme(root, title=title, language=language)
        self.write_issue(
            root,
            "issue-01",
            "Issue 01: First Issue",
            ["FIRST_PAGE_MARKER", "SECOND_PAGE_MARKER"],
        )
        self.write_issue(
            root,
            "issue-02",
            "Issue 02: Second Issue",
            ["THIRD_PAGE_MARKER"],
        )
        return root

    def make_current_repo_copy(self):
        root = self.make_temp()
        for name in ("README.md",):
            source = REPO / name
            if source.is_file():
                shutil.copy2(source, root / name)
        for folder in ("script", "panels", "lettering", "docs/art-review"):
            source = REPO / folder
            if source.is_dir():
                shutil.copytree(
                    source,
                    root / folder,
                    ignore=shutil.ignore_patterns("__pycache__"),
                )
        return root

    @staticmethod
    def run_epub(root, *args):
        return subprocess.run(
            [sys.executable, str(EPUB_SCRIPT), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def build(self, root):
        result = self.run_epub(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        output = root / OUTPUT_REL
        self.assertTrue(output.is_file(), result.stdout)
        return output

    def assert_plain_refusal(self, result, root, needle):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "", combined)
        self.assertNotIn("Traceback", combined)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn(needle, result.stdout)
        self.assertNotIn(str(root), result.stdout)
        self.assertFalse((root / OUTPUT_REL).exists())

    @staticmethod
    def read_package(archive):
        container = ET.fromstring(archive.read("META-INF/container.xml"))
        rootfile = container.find(f".//{{{CONTAINER_NS}}}rootfile")
        assert rootfile is not None
        package_path = rootfile.get("full-path")
        package = ET.fromstring(archive.read(package_path))
        return package_path, package

    @staticmethod
    def manifest_map(package):
        return {
            item.get("id"): {
                "href": item.get("href"),
                "media": item.get("media-type"),
                "properties": item.get("properties", ""),
            }
            for item in package.findall(f"{{{OPF_NS}}}manifest/{{{OPF_NS}}}item")
        }

    @staticmethod
    def spine_hrefs(package, manifest):
        return [
            manifest[itemref.get("idref")]["href"]
            for itemref in package.findall(
                f"{{{OPF_NS}}}spine/{{{OPF_NS}}}itemref"
            )
        ]

    @staticmethod
    def archive_documents(archive):
        return {
            name: archive.read(name)
            for name in archive.namelist()
            if name.endswith((".xhtml", ".opf", ".xml", ".css"))
        }

    def assert_epub_opens(self, path):
        archive = zipfile.ZipFile(path)
        self.addCleanup(archive.close)
        self.assertIsNone(archive.testzip())
        names = archive.namelist()
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[0], "mimetype")
        self.assertEqual(names.count("mimetype"), 1)
        self.assertEqual(names[1:], sorted(names[1:]))
        info = archive.getinfo("mimetype")
        self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
        self.assertEqual(archive.read("mimetype"), b"application/epub+zip")
        for entry in archive.infolist():
            self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
            self.assertEqual(entry.external_attr >> 16, 0o100644)
            self.assertEqual(entry.create_system, 3)
        package_path, package = self.read_package(archive)
        self.assertTrue(package_path.endswith(".opf"))
        manifest = self.manifest_map(package)
        for item in manifest.values():
            self.assertIn(f"OEBPS/{item['href']}", names)
        spine = self.spine_hrefs(package, manifest)
        self.assertEqual(spine[0], "cover.xhtml")
        self.assertEqual(spine[-1], "end.xhtml")
        nav_item = next(
            item
            for item in manifest.values()
            if "nav" in item["properties"].split()
        )
        nav_path = f"OEBPS/{nav_item['href']}"
        nav_root = ET.fromstring(archive.read(nav_path))
        nav_hrefs = [
            element.get("href")
            for element in nav_root.iter(f"{{{XHTML_NS}}}a")
            if element.get("href")
        ]
        self.assertEqual(nav_hrefs, spine)
        for name in archive.namelist():
            if name.endswith((".xhtml", ".opf", ".xml")):
                ET.fromstring(archive.read(name))
        problems = outside_reference_problems(
            self.archive_documents(archive)
        )
        self.assertEqual(problems, [])
        return package, manifest, spine, archive

    def test_current_pages_build_a_valid_epub_from_repo_source(self):
        root = self.make_current_repo_copy()
        output = self.build(root)
        source_readme = (REPO / "README.md").read_text(encoding="utf-8")
        title_match = re.search(r"^#\s+(.+?)\s*$", source_readme, re.M)
        self.assertTrue(title_match)
        expected_title = title_match.group(1).strip()
        language_match = re.search(
            r"^Language:\s*([A-Za-z0-9-]+)\s*$", source_readme, re.M | re.I
        )
        self.assertTrue(language_match)
        expected_language = language_match.group(1)
        package, manifest, spine, archive = self.assert_epub_opens(output)
        self.assertEqual(
            package.find(f"{{{OPF_NS}}}metadata/{{{DC_NS}}}title").text,
            expected_title,
        )
        self.assertEqual(
            package.find(f"{{{OPF_NS}}}metadata/{{{DC_NS}}}language").text,
            expected_language,
        )
        page_docs = [
            href for href in spine if href.startswith("page-")
        ]
        expected_pages = 0
        for script in sorted(root.glob("script/issue-*/script.md")):
            expected_pages += len(
                re.findall(
                    r"^## Page \d+\s*$",
                    script.read_text(encoding="utf-8"),
                    re.M,
                )
            )
        self.assertEqual(len(page_docs), expected_pages)
        self.assertEqual(
            spine,
            ["cover.xhtml"]
            + [f"page-{number:03d}.xhtml" for number in range(1, expected_pages + 1)]
            + ["end.xhtml"],
        )
        self.assertTrue(any(
            item["href"].startswith("cover")
            for item in manifest.values()
        ))
        cover = archive.read("OEBPS/cover.xhtml").decode("utf-8")
        self.assertIn(expected_title, cover)
        if expected_pages == 0:
            self.assertIn("No pages yet.", cover)
        else:
            self.assertNotIn("No pages yet.", cover)
        result = self.run_epub(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        line = result.stdout.strip()
        page_word = "page" if expected_pages == 1 else "pages"
        expected_images = sum(
            1
            for image in root.glob("panels/*/*")
            if image.is_file()
            and image.suffix.lower() in (".png", ".jpg", ".jpeg")
        )
        self.assertIn(f"{expected_pages} {page_word},", line)
        self.assertIn(f"{expected_images} images", line)
        self.assertIn(f"{output.stat().st_size} bytes", line)

    def test_page_order_entries_breaks_and_navigation(self):
        root = self.make_repo()
        output = self.build(root)
        package, manifest, spine, archive = self.assert_epub_opens(output)
        expected_spine = [
            "cover.xhtml",
            "page-001.xhtml",
            "page-002.xhtml",
            "page-003.xhtml",
            "end.xhtml",
        ]
        self.assertEqual(spine, expected_spine)
        page_docs = [
            name
            for name in archive.namelist()
            if re.fullmatch(r"OEBPS/page-\d{3}\.xhtml", name)
        ]
        self.assertEqual(len(page_docs), 3)
        required = {
            "mimetype",
            "META-INF/container.xml",
            "OEBPS/content.opf",
            "OEBPS/nav.xhtml",
            "OEBPS/book.css",
            "OEBPS/cover.xhtml",
            "OEBPS/end.xhtml",
            "OEBPS/page-001.xhtml",
            "OEBPS/page-002.xhtml",
            "OEBPS/page-003.xhtml",
            "OEBPS/images/panel-001.png",
            "OEBPS/images/panel-002.png",
            "OEBPS/images/panel-003.png",
        }
        self.assertTrue(required.issubset(set(archive.namelist())))

        markers = []
        issue_breaks = []
        for href in spine:
            raw = archive.read(f"OEBPS/{href}").decode("utf-8")
            doc = ET.fromstring(raw)
            text = "".join(doc.itertext())
            markers.append(text)
            for element in doc.iter():
                epub_type = element.get(f"{{{EPUB_NS}}}type")
                if epub_type == "part":
                    issue_breaks.append("".join(element.itertext()).strip())
                if epub_type == "pagebreak":
                    self.assertIn("Page ", text)
        all_text = "\n".join(markers)
        for marker in (
            "FIRST_PAGE_MARKER",
            "SECOND_PAGE_MARKER",
            "THIRD_PAGE_MARKER",
        ):
            self.assertEqual(all_text.count(marker), 1, marker)
        first = all_text.index("FIRST_PAGE_MARKER")
        second = all_text.index("SECOND_PAGE_MARKER")
        third = all_text.index("THIRD_PAGE_MARKER")
        self.assertLess(first, second)
        self.assertLess(second, third)
        self.assertLess(all_text.index("Issue 01: First Issue"), first)
        self.assertLess(second, all_text.index("Issue 02: Second Issue"))
        self.assertLess(all_text.index("Issue 02: Second Issue"), third)
        self.assertGreater(all_text.index("End"), third)
        self.assertEqual(issue_breaks, [
            "Issue 01: First Issue",
            "Issue 02: Second Issue",
        ])
        self.assertEqual(
            sum(
                1
                for name in archive.namelist()
                if name.endswith(".xhtml")
                and b'epub:type="pagebreak"' in archive.read(name)
            ),
            3,
        )

        nav = ET.fromstring(archive.read("OEBPS/nav.xhtml"))
        links = [
            (element.get("href"), "".join(element.itertext()).strip())
            for element in nav.iter(f"{{{XHTML_NS}}}a")
            if element.get("href")
        ]
        self.assertEqual(
            links,
            [
                ("cover.xhtml", "Cover"),
                ("page-001.xhtml", "Page 1 - Issue 01: First Issue"),
                ("page-002.xhtml", "Page 2 - Issue 01: First Issue"),
                ("page-003.xhtml", "Page 3 - Issue 02: Second Issue"),
                ("end.xhtml", "End"),
            ],
        )

    def test_every_image_is_inside_zip_and_in_panel_order(self):
        root = self.make_temp()
        self.write_readme(root)
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            "# Issue 01: Art Order\n\n"
            "## Page 1\n"
            "### Panel 1\n"
            "- Action: PANEL_ONE\n\n"
            "### Panel 2\n"
            "- Action: PANEL_TWO\n\n"
            "## Page 2\n"
            "### Panel 1\n"
            "- Action: PANEL_THREE\n",
            encoding="utf-8",
        )
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        sources = [make_png(120 + n, 60 + n) for n in range(1, 4)]
        for number, data in enumerate(sources, start=1):
            (panels / f"issue-01_p{number:02d}_inks.png").write_bytes(data)
        output = self.build(root)
        package, manifest, spine, archive = self.assert_epub_opens(output)
        image_items = [
            item
            for item in manifest.values()
            if item["media"].startswith("image/")
        ]
        self.assertEqual(len(image_items), 3)
        image_items.sort(key=lambda item: item["href"])
        for index, (data, item) in enumerate(zip(sources, image_items), start=1):
            self.assertEqual(item["media"], "image/png")
            self.assertEqual(item["href"], f"images/panel-{index:03d}.png")
            self.assertEqual(archive.read(f"OEBPS/{item['href']}"), data)
        for href in spine[1:-1]:
            doc = ET.fromstring(archive.read(f"OEBPS/{href}"))
            imgs = [
                element.get("src")
                for element in doc.iter(f"{{{XHTML_NS}}}img")
            ]
            for src in imgs:
                self.assertFalse(src.startswith("data:"))
                self.assertNotIn("://", src)
                self.assertNotIn("..", src)
                self.assertIn(f"OEBPS/{src}", archive.namelist())

    def test_outside_reference_guard_fails_on_forged_documents(self):
        good = b'<html xmlns="http://www.w3.org/1999/xhtml"><body>ok</body></html>'
        self.assertEqual(outside_reference_problems({"good.xhtml": good}), [])
        forged = (
            b'<html xmlns="http://www.w3.org/1999/xhtml"><body>'
            b'<script src="https://example.com/a.js"></script>'
            b'<img src="https://example.com/a.png"/>'
            b'</body></html>',
            b'<html xmlns="http://www.w3.org/1999/xhtml"><body>'
            b'<img src="images/p.png" onclick="x()"/></body></html>',
            b'<html xmlns="http://www.w3.org/1999/xhtml"><head>'
            b'<link rel="stylesheet" href="https://example.com/a.css"/>'
            b'</head></html>',
        )
        for sample in forged:
            with self.subTest(sample=sample[:40]):
                self.assertTrue(
                    outside_reference_problems({"bad.xhtml": sample})
                )
        css = b"@font-face{font-family:x;src:url(https://example.com/x.woff)}"
        self.assertTrue(outside_reference_problems({"book.css": css}))

    def test_title_and_language_come_from_book_source(self):
        root = self.make_repo(
            title="Another Book & Title", language="fr"
        )
        output = self.build(root)
        package, manifest, spine, archive = self.assert_epub_opens(output)
        metadata = package.find(f"{{{OPF_NS}}}metadata")
        self.assertEqual(
            metadata.find(f"{{{DC_NS}}}title").text, "Another Book & Title"
        )
        self.assertEqual(metadata.find(f"{{{DC_NS}}}language").text, "fr")
        cover = archive.read("OEBPS/cover.xhtml").decode("utf-8")
        self.assertIn('xml:lang="fr"', cover)
        self.assertIn("Another Book &amp; Title", cover)
        nav = archive.read("OEBPS/nav.xhtml").decode("utf-8")
        self.assertIn('xml:lang="fr"', nav)

    def test_missing_title_is_refused_plainly(self):
        root = self.make_temp()
        self.write_readme(root, title=None)
        result = self.run_epub(root)
        self.assert_plain_refusal(result, root, "title")
        self.assertIn("README.md", result.stdout)

        root = self.make_temp()
        (root / "README.md").write_text(
            "#\n\nLanguage: en\n", encoding="utf-8"
        )
        result = self.run_epub(root)
        self.assert_plain_refusal(result, root, "title")

    def test_missing_page_is_refused_plainly(self):
        root = self.make_temp()
        self.write_readme(root)
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            "# Issue 01: Missing Page\n\n"
            "## Page 1\n"
            "### Panel 1\n"
            "- Action: ONE\n\n"
            "## Page 3\n"
            "### Panel 1\n"
            "- Action: THREE\n",
            encoding="utf-8",
        )
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        (panels / "issue-01_p01_inks.png").write_bytes(TINY_PNG)
        (panels / "issue-01_p02_inks.png").write_bytes(TINY_PNG)
        result = self.run_epub(root)
        self.assert_plain_refusal(result, root, "page 2 is missing")
        self.assertIn("script/issue-01/script.md", result.stdout)

    def test_missing_page_image_is_refused_plainly(self):
        root = self.make_temp()
        self.write_readme(root)
        self.write_issue(
            root,
            "issue-01",
            "Issue 01: Missing Art",
            ["PAGE_ONE", "PAGE_TWO"],
            image_panels=[1],
        )
        result = self.run_epub(root)
        self.assert_plain_refusal(result, root, "missing")
        self.assertIn("page 2 panel 1", result.stdout)

    def test_empty_page_is_refused_plainly_and_keeps_old_output(self):
        root = self.make_temp()
        self.write_readme(root)
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            "# Issue 01: Empty Page\n\n"
            "## Page 1\n"
            "### Panel 1\n"
            "- Action: ONE\n\n"
            "## Page 2\n\n"
            "## Page 3\n"
            "### Panel 1\n"
            "- Action: THREE\n",
            encoding="utf-8",
        )
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        (panels / "issue-01_p01_inks.png").write_bytes(TINY_PNG)
        (panels / "issue-01_p02_inks.png").write_bytes(TINY_PNG)
        build = root / "build"
        build.mkdir()
        old = build / "unacceptable.epub"
        old.write_bytes(b"OLD EPUB BYTES")
        result = self.run_epub(root)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "", combined)
        self.assertNotIn("Traceback", combined)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn("empty", result.stdout)
        self.assertIn("page 2", result.stdout)
        self.assertEqual(old.read_bytes(), b"OLD EPUB BYTES")

    def test_bad_image_type_is_refused_plainly_with_page(self):
        for name, data in (
            ("issue-01_p01_inks.gif", GIF),
            ("issue-01_p01_inks.png", GIF),
            ("issue-01_p01_inks.webp", b"RIFF0000WEBP"),
        ):
            with self.subTest(name=name):
                root = self.make_temp()
                self.write_readme(root)
                folder = root / "script" / "issue-01"
                folder.mkdir(parents=True)
                (folder / "script.md").write_text(
                    "# Issue 01: Bad Art\n\n"
                    "## Page 1\n"
                    "### Panel 1\n"
                    "- Action: ONE\n",
                    encoding="utf-8",
                )
                panels = root / "panels" / "issue-01"
                panels.mkdir(parents=True)
                (panels / name).write_bytes(data)
                result = self.run_epub(root)
                self.assert_plain_refusal(result, root, "allowed type")
                self.assertIn("page 1 panel 1", result.stdout)

    def test_output_over_40_mb_is_refused_plainly(self):
        root = self.make_temp()
        self.write_readme(root)
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            "# Issue 01: Huge Art\n\n"
            "## Page 1\n"
            "### Panel 1\n"
            "- Action: ONE\n",
            encoding="utf-8",
        )
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        huge = TINY_PNG + random.Random(50).randbytes(41_000_000)
        (panels / "issue-01_p01_inks.png").write_bytes(huge)
        result = self.run_epub(root)
        self.assert_plain_refusal(result, root, "40 MB")

    def test_output_is_byte_for_byte_reproducible(self):
        first = self.make_repo()
        second = self.make_repo()
        result_one = self.run_epub(first)
        result_two = self.run_epub(second)
        self.assertEqual(result_one.returncode, 0, result_one.stdout)
        self.assertEqual(result_two.returncode, 0, result_two.stdout)
        data_one = (first / OUTPUT_REL).read_bytes()
        data_two = (second / OUTPUT_REL).read_bytes()
        self.assertEqual(data_one, data_two)
        result_again = self.run_epub(first)
        self.assertEqual(result_again.returncode, 0, result_again.stdout)
        self.assertEqual((first / OUTPUT_REL).read_bytes(), data_one)
        self.assert_epub_opens(first / OUTPUT_REL)

    def test_bad_arguments_and_help(self):
        root = self.make_temp()
        bad = self.run_epub(root, "--bogus")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        lines = [line for line in bad.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, bad.stdout)
        self.assertTrue(lines[0].startswith("Error: "), bad.stdout)
        help_result = self.run_epub(root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("usage", help_result.stdout.lower())
        self.assertEqual(help_result.stderr, "")


if __name__ == "__main__":
    unittest.main()
