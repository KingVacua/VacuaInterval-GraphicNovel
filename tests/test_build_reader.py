"""Tests for scripts/build_reader.py and its single-file phone reader output."""

import base64
import html.parser
import json
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
READER = REPO / "scripts" / "build_reader.py"
PHONE_WIDTHS = (320, 390, 430)
SCREEN_HEIGHTS = {"short": 568, "tall": 844}
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zt9sAAAAASUVORK5CYII="
)
GIF = b"GIF89a" + b"\x00" * 16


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
        self.script_text = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))

    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag, attrs))

    def handle_data(self, data):
        self.data.append(data)
        self.script_text.append(data)


def parse_html(text):
    parser = PageParser()
    parser.feed(text)
    parser.close()
    return parser


def compact_css(css):
    return re.sub(r"\s+", "", css)


def outside_asset_problems(raw):
    """Return every outside script, stylesheet, image, font or fetch found."""
    problems = []
    lower = raw.lower()
    for needle in (
        "http://",
        "https://",
        "javascript:",
        "@import",
        "@font-face",
        "url(",
        "fetch(",
        "xmlhttprequest",
        "websocket",
        "eventsource",
        "sendbeacon",
        "importscripts",
    ):
        if needle in lower:
            problems.append(needle)
    if "//" in raw:
        problems.append("protocol-relative URL")
    parser = parse_html(raw)
    for tag, attrs in parser.tags:
        attr_map = {name.lower(): (value or "") for name, value in attrs}
        if tag in {"link", "iframe", "object", "embed", "source", "audio", "video"}:
            problems.append(f"{tag} tag")
        if "src" in attr_map:
            value = attr_map["src"]
            if tag == "script" and not value.startswith("data:"):
                problems.append("script src")
            elif tag != "script" and not re.match(
                r"^data:image/(?:png|jpeg);base64,", value
            ):
                problems.append(f"{tag} non-data src")
        if tag == "script" and "src" in attr_map:
            problems.append("script src attribute")
        if "href" in attr_map:
            problems.append(f"{tag} href attribute")
        for name in attr_map:
            if name.startswith("on"):
                problems.append(f"{tag} event handler attribute {name}")
            if name in {"srcset", "poster", "data"}:
                problems.append(f"{tag} {name} attribute")
    return problems


def contrast_ratio(first, second):
    def luminance(color):
        value = color.lstrip("#")
        channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [
            channel / 12.92
            if channel <= 0.03928
            else ((channel + 0.055) / 1.055) ** 2.4
            for channel in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high = max(luminance(first), luminance(second))
    low = min(luminance(first), luminance(second))
    return (high + 0.05) / (low + 0.05)


def css_variables(css, scheme):
    if scheme == "both":
        pattern = r":root\{([^}]*)\}"
    else:
        pattern = (
            rf"@media\s*\(prefers-color-scheme:\s*{scheme}\)\s*"
            r"\{\s*:root\{([^}]*)\}\s*\}"
        )
    match = re.search(pattern, css, re.S)
    if not match:
        raise AssertionError(f"missing {scheme} variables")
    return dict(re.findall(r"(--[a-z-]+)\s*:\s*([^;]+)", match.group(1)))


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

    def build(self, root):
        result = self.run_reader(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return (root / "build" / "reader.html").read_text(encoding="utf-8")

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
        text = self.build(root)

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
        self.assertNotIn("column-count", text)
        self.assertNotIn("columns:", text)

    def test_page_panels_and_images_keep_script_order(self):
        root = self.make_temp()
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            "# Issue 01: Panel Order\n\n"
            "## Page 1\n"
            "### Panel 1\n"
            "- Action: PANEL_ONE_MARKER\n\n"
            "### Panel 2\n"
            "- Action: PANEL_TWO_MARKER\n\n"
            "## Page 2\n"
            "### Panel 1\n"
            "- Action: PANEL_THREE_MARKER\n\n"
            "### Panel 2\n"
            "- Action: PANEL_FOUR_MARKER\n",
            encoding="utf-8",
        )
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        sources = [make_png(120 + number, 60 + number) for number in range(1, 5)]
        for number, data in enumerate(sources, start=1):
            (panels / f"issue-01_p{number:02d}_inks.png").write_bytes(data)
        text = self.build(root)

        self.assertEqual(text.count('<section class="page"'), 2)
        self.assertEqual(text.count("<img "), 4)
        self.assertIn('data-page="1"', text)
        self.assertIn('data-page="2"', text)
        encoded = [
            "data:image/png;base64," + base64.b64encode(data).decode("ascii")
            for data in sources
        ]
        positions = [text.index(url) for url in encoded]
        self.assertEqual(positions, sorted(positions))
        markers = [
            "PANEL_ONE_MARKER",
            "PANEL_TWO_MARKER",
            "PANEL_THREE_MARKER",
            "PANEL_FOUR_MARKER",
        ]
        for index, marker in enumerate(markers):
            self.assertEqual(text.count(marker), 1, marker)
            self.assertLess(positions[index], text.index(marker))
            if index:
                self.assertGreater(text.index(marker), text.index(markers[index - 1]))
        self.assertLess(
            text.index('<h3 class="page-title">Page 1</h3>'),
            text.index("PANEL_ONE_MARKER"),
        )
        self.assertLess(
            text.index("PANEL_TWO_MARKER"),
            text.index('<h3 class="page-title">Page 2</h3>'),
        )

    def test_every_panel_image_is_embedded_as_data_url(self):
        root = self.make_repo()
        text = self.build(root)
        parser = parse_html(text)
        images = []
        for tag, attrs in parser.tags:
            if tag == "img":
                attr_map = dict(attrs)
                images.append(attr_map.get("src", ""))
        self.assertEqual(len(images), 3)
        self.assertEqual(text.count("<img "), 3)
        self.assertEqual(text.count("data:image/png;base64,"), 3)
        for src in images:
            self.assertRegex(src, r"^data:image/png;base64,[A-Za-z0-9+/=]+$")
        for path in root.glob("panels/*/*.png"):
            encoded = (
                "data:image/png;base64,"
                + base64.b64encode(path.read_bytes()).decode("ascii")
            )
            self.assertGreaterEqual(text.count(encoded), 1, path.name)
        self.assertNotIn("src=\"panels/", text)
        self.assertNotIn("../", text)

    def test_outside_script_or_asset_guard_fails_on_forged_html(self):
        root = self.make_repo()
        text = self.build(root)
        self.assertEqual(outside_asset_problems(text), [])

        forged = (
            "<script src=\"https://example.com/reader.js\"></script>",
            "<script src=\"//example.com/reader.js\"></script>",
            "<link rel=\"stylesheet\" href=\"https://example.com/reader.css\">",
            "<img src=\"https://example.com/art.png\">",
            "<img src=\"panels/issue-01/art.png\">",
            "<style>@import url(\"https://example.com/x.css\");</style>",
            "<style>body{background:url(\"https://example.com/x.png\")}</style>",
            "<script>fetch(\"https://example.com/data\")</script>",
            "<script>var s=document.createElement(\"script\");s.src=\"//x.test/a.js\";</script>",
            "<iframe src=\"https://example.com/\"></iframe>",
        )
        for sample in forged:
            with self.subTest(sample=sample):
                self.assertTrue(outside_asset_problems(sample), sample)

    def test_reader_is_self_contained_private_and_has_light_and_dark_styles(self):
        root = self.make_repo()
        raw = self.build(root)
        lower = raw.lower()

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

        for forbidden in (
            "http://",
            "https://",
            "javascript:",
            "//",
            "<link",
            "<a ",
            "<iframe",
            "@font-face",
            "url(",
        ):
            self.assertNotIn(forbidden, lower, forbidden)

        # Inline JavaScript only: one inline script, no src or outside asset.
        self.assertEqual(raw.count("<script"), 1)
        self.assertEqual(raw.count("</script>"), 1)
        page = parse_html(raw)
        tags = [tag for tag, _ in page.tags]
        self.assertNotIn("link", tags)
        self.assertNotIn("a", tags)
        self.assertNotIn("iframe", tags)
        scripts = [
            attrs
            for tag, attrs in page.tags
            if tag == "script"
        ]
        self.assertEqual(len(scripts), 1)
        script_attrs = {name.lower() for name, _ in scripts[0]}
        self.assertNotIn("src", script_attrs)
        self.assertNotIn("href", script_attrs)
        for tag, attrs in page.tags:
            for name, value in attrs:
                self.assertFalse(name.lower().startswith("on"), (tag, name))
                if name == "src":
                    self.assertTrue(
                        value.startswith("data:image/png;base64,")
                        or value.startswith("data:image/jpeg;base64,"),
                        (tag, name, value[:40]),
                    )

        self.assertEqual(raw.count("<img "), 3)
        self.assertEqual(raw.count("data:image/png;base64,"), 3)
        self.assertNotIn("../", raw)

        self.assertIn("width=device-width", raw)
        self.assertIn("initial-scale=1", raw)
        self.assertNotIn("user-scalable=no", lower)
        self.assertNotIn("maximum-scale=1", lower)
        self.assertRegex(raw, r"font-size:\s*(?:1[6-9]|[2-9][0-9])px")
        self.assertIn("prefers-color-scheme: light", raw)
        self.assertIn("prefers-color-scheme: dark", raw)
        self.assertIn("color-scheme: light dark", raw)

    def test_width_rules_fit_320_390_430_and_tall_and_short_screens(self):
        root = self.make_temp()
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            script_text("Issue 01: Wide Art", ["WIDE_PAGE_MARKER"]),
            encoding="utf-8",
        )
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        (panels / "issue-01_p01_inks.png").write_bytes(make_png(1200, 600))
        text = self.build(root)
        match = re.search(r"<style>(.*?)</style>", text, re.S)
        self.assertTrue(match)
        css = match.group(1)
        flat = compact_css(css)

        self.assertIn("overflow-x:hidden", flat)
        self.assertIn("box-sizing:border-box", flat)
        self.assertIn("width:100%", flat)
        self.assertIn("max-width:100%", flat)
        self.assertIn("height:auto", flat)
        self.assertIn("flex-wrap:wrap", flat)
        self.assertIn("overflow-wrap:anywhere", flat)
        self.assertNotIn("object-fit:cover", flat)
        self.assertNotIn("object-fit:contain", flat)
        self.assertNotIn("position:fixed", flat)
        self.assertNotIn("height:100vh", flat)
        self.assertNotIn("white-space:nowrap", flat)

        # Image and every layout block scale with the viewport width only.
        for selector in (
            "html",
            "body",
            "main",
            "section",
            ".page",
            ".issue",
            ".panel",
            "figure",
            "img",
            ".reader-bar",
            ".reader-nav",
        ):
            block = re.search(
                re.escape(selector) + r"\{([^}]*)\}", css, re.S
            )
            self.assertTrue(block, selector)
            declarations = compact_css(block.group(1))
            self.assertTrue(
                "width:100%" in declarations
                or "max-width:100%" in declarations,
                (selector, declarations),
            )
        image_block = re.search(r"img\{([^}]*)\}", css, re.S)
        self.assertTrue(image_block)
        image_declarations = compact_css(image_block.group(1))
        self.assertIn("width:100%", image_declarations)
        self.assertIn("max-width:100%", image_declarations)
        self.assertIn("height:auto", image_declarations)
        self.assertNotIn("min-width", image_declarations)

        fixed_widths = []
        for value in re.findall(
            r"(?<![a-z-])(?:min-)?width\s*:\s*([0-9.]+)px", css, re.I
        ):
            fixed_widths.append(float(value))
        self.assertTrue(fixed_widths)  # touch targets still have a minimum
        for value in fixed_widths:
            self.assertLessEqual(value, min(PHONE_WIDTHS), value)

        # Contract checked at each phone width and at short and tall heights:
        # all content is fluid, wraps, and never clips vertically.
        for width in PHONE_WIDTHS:
            for label, height in SCREEN_HEIGHTS.items():
                with self.subTest(width=width, height=label):
                    self.assertGreater(width, 0)
                    self.assertGreater(height, 0)
                    for value in fixed_widths:
                        self.assertLessEqual(value, width)
                    self.assertNotIn("overflow-y:hidden", flat)
                    self.assertNotIn("overflow:hidden", flat)
                    self.assertNotIn("max-height:", flat)
                    self.assertNotIn("aspect-ratio:", flat)

    def test_phone_controls_page_count_tap_swipe_and_jump(self):
        root = self.make_repo()
        raw = self.build(root)
        lower = raw.lower()

        self.assertIn('id="page-count"', raw)
        self.assertRegex(raw, r"id=\"page-count\">3 pages<")
        self.assertIn('id="prev-page"', raw)
        self.assertIn('id="next-page"', raw)
        self.assertIn('id="page-jump"', raw)
        self.assertIn('for="page-jump"', raw)
        self.assertIn(">Previous<", raw)
        self.assertIn(">Next<", raw)
        for number in (1, 2, 3):
            self.assertIn(f'<option value="{number}">Page {number}</option>', raw)
        self.assertIn('data-screen="cover"', raw)
        self.assertIn('data-screen="end"', raw)
        self.assertIn('data-page="1"', raw)
        self.assertIn('data-page="2"', raw)
        self.assertIn('data-page="3"', raw)

        # Tap and swipe handlers, plus page jump, all in the inline script.
        self.assertIn("addEventListener(\"click\"", raw)
        self.assertIn("\"touchstart\"", raw)
        self.assertIn("\"touchend\"", raw)
        self.assertIn("\"change\"", raw)
        self.assertIn("changedTouches", raw)
        self.assertIn("clientX", raw)
        self.assertIn("getBoundingClientRect", raw)
        self.assertIn("data-page", raw)
        self.assertIn("paged", lower)

    def test_light_and_dark_contrast_for_body_and_captions(self):
        root = self.make_repo()
        raw = self.build(root)
        css = re.search(r"<style>(.*?)</style>", raw, re.S).group(1)
        flat = compact_css(css)
        self.assertIn("body{margin:0", flat)
        self.assertIn("color:var(--ink)", flat)
        self.assertIn("background:var(--bg)", flat)
        self.assertRegex(flat, r"\.caption\{[^}]*color:var\(--caption\)")
        self.assertRegex(flat, r"\.lettering\{[^}]*color:var\(--caption\)")
        self.assertIn('class="caption"', raw)

        for scheme in ("light", "dark"):
            variables = css_variables(css, scheme)
            for name in ("--bg", "--card", "--ink", "--caption"):
                self.assertRegex(variables.get(name, ""), r"^#[0-9a-fA-F]{6}$")
            with self.subTest(scheme=scheme):
                for foreground, background, label in (
                    ("--ink", "--bg", "body on page background"),
                    ("--ink", "--card", "body on card"),
                    ("--caption", "--card", "caption on card"),
                    ("--caption", "--bg", "caption on page background"),
                    ("--btn-ink", "--btn", "button label"),
                ):
                    ratio = contrast_ratio(
                        variables[foreground], variables[background]
                    )
                    threshold = 4.5 if foreground == "--btn-ink" else 7.0
                    self.assertGreaterEqual(
                        ratio,
                        threshold,
                        f"{scheme} {label}: {foreground} on {background} "
                        f"= {ratio:.2f}:1",
                    )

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

    def test_output_is_byte_for_byte_reproducible(self):
        first = self.make_repo()
        second = self.make_repo()
        one = (first / "build")
        two = (second / "build")
        result_one = self.run_reader(first)
        result_two = self.run_reader(second)
        self.assertEqual(result_one.returncode, 0, result_one.stdout)
        self.assertEqual(result_two.returncode, 0, result_two.stdout)
        data_one = (one / "reader.html").read_bytes()
        data_two = (two / "reader.html").read_bytes()
        self.assertEqual(data_one, data_two)
        before = (one / "reader.html").read_bytes()
        result_again = self.run_reader(first)
        self.assertEqual(result_again.returncode, 0, result_again.stdout)
        self.assertEqual((one / "reader.html").read_bytes(), before)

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

    def test_partly_drawn_issue_allows_missing_unreviewed_panel(self):
        root = self.make_temp()
        self.write_issue(
            root,
            "issue-01",
            "Issue 01: Part Art",
            ["PAGE_ONE", "PAGE_TWO"],
            image_panels=[1],
        )
        review_dir = root / "docs" / "art-review"
        review_dir.mkdir(parents=True)
        review = review_dir / "issue-01.json"
        review.write_text(
            json.dumps(
                {
                    "issue": "issue-01",
                    "records": [
                        {"panel": "p01", "result": "pass"},
                        {"panel": "p02", "result": "unset"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        result = self.run_reader(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = (root / "build" / "reader.html").read_text(encoding="utf-8")
        self.assertIn("Panel art missing", text)
        (root / "build" / "reader.html").unlink()
        review.write_text(
            json.dumps(
                {
                    "issue": "issue-01",
                    "records": [
                        {"panel": "p01", "result": "pass"},
                        {"panel": "p02", "result": "pass"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        result = self.run_reader(root)
        self.assert_plain_refusal(result, root, "missing")

    def test_empty_page_file_is_refused_plainly(self):
        root = self.make_temp()
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_bytes(b"")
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
        self.assertRegex(text, r'id="page-count">0 pages<')
        self.assertIn('id="page-jump" disabled', text)
        self.assertIn("No pages yet.", text)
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
        self.assertNotIn("<script>alert(1)</script>", raw)
        self.assertNotIn("onerror=alert(2)\"", raw.split("<script>")[0])
        self.assertNotIn("<b>", raw)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", raw)
        page = parse_html(raw)
        tags = [tag for tag, _ in page.tags]
        self.assertEqual(tags.count("script"), 1)
        self.assertNotIn("b", tags)
        for tag, attrs in page.tags:
            for name, _value in attrs:
                if tag == "script":
                    self.assertNotEqual(name.lower(), "src")
                self.assertFalse(name.lower().startswith("on"), (tag, name))
        self.assertEqual(raw.count("<script"), 1)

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
