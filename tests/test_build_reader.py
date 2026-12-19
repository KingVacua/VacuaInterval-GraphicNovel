"""Tests for scripts/build_reader.py and its single-file reader output."""

import base64
import html.parser
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
READER = REPO / "scripts" / "build_reader.py"
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zt9sAAAAASUVORK5CYII="
)
GIF = b"GIF89a" + b"\x00" * 16


def script_text(title, page_markers):
    pages = []
    for number, marker in enumerate(page_markers, start=1):
        pages.append(
            f"## Page {number}\n"
            f"### Panel 1\n"
            f"- Shot / framing: Wide shot\n"
            f"- Action: {marker}\n"
            f"- Caption: Caption for page {number}\n"
            f"- Dialogue (VACUA): Line for page {number}\n"
            f"- SFX:\n"
            f"- Art notes:\n\n"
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


class PageParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.data = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))

    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag, attrs))

    def handle_data(self, data):
        self.data.append(data)


def parse_html(text):
    parser = PageParser()
    parser.feed(text)
    parser.close()
    return parser


class TestBuildReader(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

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

    def make_repo(self):
        root = self.make_temp()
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

    @staticmethod
    def run_reader(root, *args):
        return subprocess.run(
            [sys.executable, str(READER), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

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
        self.assertFalse((root / "build" / "reader.html").exists())

    def test_pages_are_each_once_in_order_between_cover_and_end(self):
        root = self.make_repo()
        result = self.run_reader(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = root / "build" / "reader.html"
        self.assertTrue(output.is_file())
        text = output.read_text(encoding="utf-8")

        for marker in (
            "FIRST_PAGE_MARKER",
            "SECOND_PAGE_MARKER",
            "THIRD_PAGE_MARKER",
        ):
            self.assertEqual(text.count(marker), 1, marker)
        self.assertLess(text.index("FIRST_PAGE_MARKER"), text.index("SECOND_PAGE_MARKER"))
        self.assertLess(text.index("SECOND_PAGE_MARKER"), text.index("THIRD_PAGE_MARKER"))
        self.assertLess(text.index('class="cover"'), text.index("FIRST_PAGE_MARKER"))
        self.assertGreater(text.index('class="end"'), text.index("THIRD_PAGE_MARKER"))

        self.assertEqual(text.count('<section class="page"'), 3)
        self.assertEqual(text.count('<section class="issue"'), 2)
        self.assertIn("Issue 01: First Issue", text)
        self.assertIn("Issue 02: Second Issue", text)
        self.assertIn("Page 1", text)
        self.assertIn("Page 2", text)

        # Each page is its own full-width column/section, never a multi-column flow.
        self.assertNotIn("column-count", text)
        self.assertNotIn("columns:", text)

    def test_reader_is_self_contained_private_and_has_light_and_dark_styles(self):
        root = self.make_repo()
        result = self.run_reader(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        raw = (root / "build" / "reader.html").read_text(encoding="utf-8")
        lower = raw.lower()

        # No internal paths or repository name anywhere in the file.
        for secret in (
            "script/",
            "panels/",
            "lettering/",
            "build/",
            "issue-01",
            "issue-02",
            "KingVacua",
            "VacuaInterval-GraphicNovel",
            str(root),
        ):
            self.assertNotIn(secret.lower(), lower, secret)

        # No outside URL, script, stylesheet, font or link out.
        for forbidden in ("http://", "https://", "javascript:", "//"):
            self.assertNotIn(forbidden, lower, forbidden)
        self.assertNotIn("<script", lower)
        self.assertNotIn("<link", lower)
        self.assertNotIn("<a ", lower)
        self.assertNotIn("<iframe", lower)
        self.assertNotIn("@font-face", lower)
        self.assertNotIn("url(", lower)

        page = parse_html(raw)
        tags = [tag for tag, _ in page.tags]
        self.assertNotIn("script", tags)
        self.assertNotIn("link", tags)
        self.assertNotIn("a", tags)
        self.assertNotIn("iframe", tags)
        for tag, attrs in page.tags:
            for name, value in attrs:
                self.assertFalse(name.lower().startswith("on"), (tag, name))
                if name == "src":
                    self.assertTrue(
                        value.startswith("data:image/png;base64,")
                        or value.startswith("data:image/jpeg;base64,"),
                        (tag, name, value[:40]),
                    )

        # Embedded images from the repo files, one per panel.
        self.assertEqual(raw.count("<img "), 3)
        self.assertEqual(raw.count("data:image/png;base64,"), 3)
        self.assertNotIn("../", raw)

        # Phone-readable viewport and text size, with both reading options.
        self.assertIn("width=device-width", raw)
        self.assertIn("initial-scale=1", raw)
        self.assertNotIn("user-scalable=no", lower)
        self.assertNotIn("maximum-scale=1", lower)
        self.assertRegex(raw, r"font-size:\s*(?:1[6-9]|[2-9][0-9])px")
        self.assertIn("prefers-color-scheme: light", raw)
        self.assertIn("prefers-color-scheme: dark", raw)
        self.assertIn("color-scheme: light dark", raw)

    def test_printed_line_has_page_count_image_count_and_measured_size(self):
        root = self.make_repo()
        result = self.run_reader(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = root / "build" / "reader.html"
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        line = lines[0]
        size = output.stat().st_size
        self.assertIn("3 pages", line)
        self.assertIn("3 images", line)
        self.assertIn(f"{size} bytes", line)
        self.assertEqual(result.stderr, "")

    def test_missing_panel_image_is_refused_plainly(self):
        root = self.make_temp()
        self.write_issue(
            root,
            "issue-01",
            "Issue 01: Missing Art",
            ["PAGE_ONE", "PAGE_TWO"],
            image_panels=[1],
        )
        result = self.run_reader(root)
        self.assert_plain_refusal(result, root, "missing")
        self.assertIn("page 2 panel 1", result.stdout)

    def test_empty_page_file_is_refused_plainly(self):
        root = self.make_temp()
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_bytes(b"")
        # Also make sure an existing old reader output stays untouched.
        build = root / "build"
        build.mkdir()
        old = build / "reader.html"
        old.write_text("OLD", encoding="utf-8")
        result = self.run_reader(root)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("Traceback", combined)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn("empty", result.stdout)
        self.assertEqual(old.read_text(encoding="utf-8"), "OLD")

    def test_disallowed_image_type_is_refused_plainly(self):
        for name, data in (
            ("issue-01_p01_inks.gif", GIF),
            ("issue-01_p01_inks.png", GIF),
            ("issue-01_p01_inks.webp", b"RIFF0000WEBP"),
        ):
            with self.subTest(name=name):
                root = self.make_temp()
                folder = root / "script" / "issue-01"
                folder.mkdir(parents=True)
                (folder / "script.md").write_text(
                    script_text("Issue 01: Bad Art", ["PAGE_ONE"]),
                    encoding="utf-8",
                )
                panels = root / "panels" / "issue-01"
                panels.mkdir(parents=True)
                (panels / name).write_bytes(data)
                result = self.run_reader(root)
                self.assert_plain_refusal(result, root, "allowed type")

    def test_output_over_20_mb_is_refused_plainly(self):
        root = self.make_temp()
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            script_text("Issue 01: Huge Art", ["PAGE_ONE"]),
            encoding="utf-8",
        )
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        huge = TINY_PNG + (b"\x00" * (16 * 1024 * 1024))
        (panels / "issue-01_p01_inks.png").write_bytes(huge)
        result = self.run_reader(root)
        self.assert_plain_refusal(result, root, "20 MB")

    def test_empty_book_builds_cover_and_end_and_prints_zero_counts(self):
        root = self.make_temp()
        (root / "script").mkdir()
        result = self.run_reader(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = (root / "build" / "reader.html").read_text(encoding="utf-8")
        self.assertIn('class="cover"', text)
        self.assertIn('class="end"', text)
        self.assertEqual(text.count('<section class="page"'), 0)
        line = result.stdout.strip()
        self.assertIn("0 pages", line)
        self.assertIn("0 images", line)

    def test_story_text_is_escaped_and_never_becomes_markup(self):
        root = self.make_temp()
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        markup = '<script>alert(1)</script> & " onerror=alert(2)'
        text = (
            f"# Issue 01: {markup}\n\n"
            "## Page 1\n### Panel 1\n"
            f"- Action: {markup}\n"
            f"- Caption: <b>{markup}</b>\n"
        )
        (folder / "script.md").write_text(text, encoding="utf-8")
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        (panels / "issue-01_p01_inks.png").write_bytes(TINY_PNG)
        result = self.run_reader(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        raw = (root / "build" / "reader.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>", raw)
        self.assertNotIn("<b>", raw)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", raw)
        page = parse_html(raw)
        tags = [tag for tag, _ in page.tags]
        self.assertNotIn("script", tags)
        self.assertNotIn("b", tags)
        for tag, attrs in page.tags:
            for name, _value in attrs:
                self.assertFalse(name.lower().startswith("on"), (tag, name))

    def test_bad_arguments_and_help(self):
        root = self.make_temp()
        bad = self.run_reader(root, "--bogus")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        lines = [line for line in bad.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, bad.stdout)
        self.assertTrue(lines[0].startswith("Error: "), bad.stdout)
        help_result = self.run_reader(root, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("usage", help_result.stdout.lower())
        self.assertEqual(help_result.stderr, "")


if __name__ == "__main__":
    unittest.main()
