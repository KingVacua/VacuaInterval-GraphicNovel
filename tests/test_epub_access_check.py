"""Tests for scripts/epub_access_check.py and its gate wiring."""

import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "epub_access_check.py"
CI = REPO / ".github" / "workflows" / "ci.yml"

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

CONTAINER = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
    "<rootfiles>\n"
    '<rootfile full-path="OEBPS/content.opf" '
    'media-type="application/oebps-package+xml" />\n'
    "</rootfiles>\n"
    "</container>\n"
)

OPF = '''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0"
 unique-identifier="book-id" xml:lang="en">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="book-id">urn:uuid:00000000-0000-0000-0000-000000000000</dc:identifier>
<dc:title>Test Book</dc:title>
<dc:language>en</dc:language>
</metadata>
<manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />
<item id="css" href="book.css" media-type="text/css" />
<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml" />
<item id="chapter" href="chapter.xhtml" media-type="application/xhtml+xml" />
<item id="image-1" href="img/panel-01.png" media-type="image/png" />
</manifest>
<spine>
<itemref idref="cover" />
<itemref idref="chapter" />
</spine>
</package>
'''

NAV = '''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml"
 xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en" lang="en">
<head><meta charset="utf-8" /><title>Contents</title>
<link rel="stylesheet" type="text/css" href="book.css" /></head>
<body>
<nav epub:type="toc" id="toc">
<h1>Contents</h1>
<ol>
<li><a href="cover.xhtml">Cover</a></li>
<li><a href="chapter.xhtml">Chapter</a></li>
</ol>
</nav>
</body>
</html>
'''

COVER = '''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">
<head><meta charset="utf-8" /><title>Cover</title></head>
<body><h1>Test Book</h1><p><a href="chapter.xhtml">Start</a></p></body>
</html>
'''

CHAPTER = '''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">
<head><meta charset="utf-8" /><title>Chapter</title>
<link rel="stylesheet" type="text/css" href="book.css" /></head>
<body><h1>Chapter</h1>
<img src="img/panel-01.png" alt="Panel art" />
</body>
</html>
'''


def good_files():
    return {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": CONTAINER,
        "OEBPS/book.css": "body { color: black; }\n",
        "OEBPS/content.opf": OPF,
        "OEBPS/nav.xhtml": NAV,
        "OEBPS/cover.xhtml": COVER,
        "OEBPS/chapter.xhtml": CHAPTER,
        "OEBPS/img/panel-01.png": b"\x89PNG\r\n\x1a\nfake",
    }


def page_book_files(page_number=4, with_art=False):
    files = good_files()
    page_name = f"page-{page_number:03d}.xhtml"
    chapter = files.pop("OEBPS/chapter.xhtml")
    img_line = '<img src="img/panel-01.png" alt="Panel art" />'
    replacement = f"<h1>Page {page_number}</h1>"
    if with_art:
        replacement += "\n" + img_line
    files[f"OEBPS/{page_name}"] = chapter.replace(
        f"<h1>Chapter</h1>\n{img_line}", replacement, 1
    )
    files["OEBPS/content.opf"] = files["OEBPS/content.opf"].replace(
        'href="chapter.xhtml"', f'href="{page_name}"'
    )
    files["OEBPS/nav.xhtml"] = files["OEBPS/nav.xhtml"].replace(
        'href="chapter.xhtml"', f'href="{page_name}"'
    )
    files["OEBPS/cover.xhtml"] = files["OEBPS/cover.xhtml"].replace(
        'href="chapter.xhtml"', f'href="{page_name}"'
    )
    return files


def write_epub(path, files, duplicate=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
                if duplicate is not None and name == duplicate:
                    archive.writestr(name, data)


class TestEpubAccessCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="epub-access-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def make_book(self, files=None, duplicate=None):
        book = self.base / "book.epub"
        write_epub(book, good_files() if files is None else files, duplicate)
        return book

    def run_check(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=self.base,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def assert_refusal(self, result, line):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(result.stdout.strip(), line, text)
        self.assertNotIn("Traceback", text)

    def test_good_fake_epub_passes_with_counts(self):
        book = self.make_book()
        result = self.run_check(str(book))
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(), "ok (1 images, 2 chapters checked)"
        )

    def test_missing_alt_text_refuses_naming_the_image(self):
        files = good_files()
        files["OEBPS/chapter.xhtml"] = files["OEBPS/chapter.xhtml"].replace(
            'alt="Panel art" ', ""
        )
        self.assertNotIn('alt="Panel art"', files["OEBPS/chapter.xhtml"])
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result, "FAIL: OEBPS/img/panel-01.png has no alt text."
        )

    def test_empty_alt_text_refuses_naming_the_image(self):
        files = good_files()
        files["OEBPS/chapter.xhtml"] = files["OEBPS/chapter.xhtml"].replace(
            'alt="Panel art"', 'alt="   "'
        )
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result, "FAIL: OEBPS/img/panel-01.png has no alt text."
        )

    def test_page_with_art_passes(self):
        book = self.make_book(page_book_files(with_art=True))
        result = self.run_check(str(book))
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(), "ok (1 images, 2 chapters checked)"
        )

    def test_page_without_art_refuses_naming_the_page(self):
        book = self.make_book(page_book_files(with_art=False))
        result = self.run_check(str(book))
        self.assert_refusal(result, "FAIL: page 4 has no art in the EPUB.")

    def test_missing_language_refuses_naming_the_package(self):
        files = good_files()
        files["OEBPS/content.opf"] = files["OEBPS/content.opf"].replace(
            "<dc:language>en</dc:language>\n", ""
        )
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result, "FAIL: OEBPS/content.opf has no language set."
        )

    def test_missing_navigation_file_refuses(self):
        files = good_files()
        del files["OEBPS/nav.xhtml"]
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result, "FAIL: OEBPS/nav.xhtml is missing from the package."
        )

    def test_missing_navigation_entry_in_package_refuses(self):
        files = good_files()
        files["OEBPS/content.opf"] = files["OEBPS/content.opf"].replace(
            '<item id="nav" href="nav.xhtml" '
            'media-type="application/xhtml+xml" properties="nav" />\n',
            "",
        )
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result, "FAIL: OEBPS/content.opf has no navigation file."
        )

    def test_navigation_out_of_spine_order_refuses(self):
        files = good_files()
        files["OEBPS/nav.xhtml"] = files["OEBPS/nav.xhtml"].replace(
            '<li><a href="cover.xhtml">Cover</a></li>\n'
            '<li><a href="chapter.xhtml">Chapter</a></li>',
            '<li><a href="chapter.xhtml">Chapter</a></li>\n'
            '<li><a href="cover.xhtml">Cover</a></li>',
        )
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result,
            "FAIL: OEBPS/nav.xhtml entries do not match spine reading order.",
        )

    def test_broken_internal_link_refuses(self):
        files = good_files()
        files["OEBPS/chapter.xhtml"] = files[
            "OEBPS/chapter.xhtml"
        ].replace(
            "</body>", '<p><a href="missing.xhtml">Next</a></p>\n</body>'
        )
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result,
            "FAIL: OEBPS/missing.xhtml is not in the package "
            "(linked from OEBPS/chapter.xhtml).",
        )

    def test_duplicate_manifest_file_refuses(self):
        files = good_files()
        files["OEBPS/content.opf"] = files["OEBPS/content.opf"].replace(
            '<item id="image-1" href="img/panel-01.png" '
            'media-type="image/png" />',
            '<item id="image-1" href="img/panel-01.png" '
            'media-type="image/png" />\n'
            '<item id="image-2" href="img/panel-01.png" '
            'media-type="image/png" />',
        )
        result = self.run_check(str(self.make_book(files)))
        self.assert_refusal(
            result, "FAIL: OEBPS/img/panel-01.png is listed twice in the package."
        )

    def test_duplicate_zip_entry_refuses(self):
        book = self.make_book(duplicate="OEBPS/img/panel-01.png")
        result = self.run_check(str(book))
        self.assert_refusal(
            result, "FAIL: OEBPS/img/panel-01.png is listed twice in the package."
        )

    def test_no_network_is_called(self):
        guard = self.base / "guard"
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(GUARD_SOURCE, encoding="utf-8")
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(guard) + (
            os.pathsep + existing if existing else ""
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        good = self.run_check(str(self.make_book()), env=env)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(
            good.stdout.strip(), "ok (1 images, 2 chapters checked)"
        )
        files = good_files()
        files["OEBPS/chapter.xhtml"] = files["OEBPS/chapter.xhtml"].replace(
            'alt="Panel art" ', ""
        )
        bad_book = self.base / "bad.epub"
        write_epub(bad_book, files)
        bad = self.run_check(str(bad_book), env=env)
        self.assert_refusal(
            bad, "FAIL: OEBPS/img/panel-01.png has no alt text."
        )
        page_bad = self.base / "page-bad.epub"
        write_epub(page_bad, page_book_files(with_art=False))
        page_result = self.run_check(str(page_bad), env=env)
        self.assert_refusal(
            page_result, "FAIL: page 4 has no art in the EPUB."
        )
        for result in (good, bad, page_result):
            self.assertNotIn("network use is blocked", result.stdout)
            self.assertNotIn("network use is blocked", result.stderr)

    def test_bad_input_is_one_plain_error_line(self):
        cases = (
            (),
            ("--bogus",),
            (str(self.base / "missing.epub"),),
        )
        for args in cases:
            with self.subTest(args=args):
                result = self.run_check(*args)
                text = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, text)
                self.assertEqual(result.stderr, "", text)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, text)
                self.assertTrue(lines[0].startswith("Error: "), text)
                self.assertNotIn("Traceback", text)
        bad_zip = self.base / "bad.epub"
        bad_zip.write_text("not a zip\n", encoding="utf-8")
        result = self.run_check(str(bad_zip))
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(len(result.stdout.strip().splitlines()), 1, text)
        self.assertTrue(result.stdout.startswith("Error: "), text)
        help_result = self.run_check("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertEqual(help_result.stderr, "")
        self.assertIn(
            "Usage: python scripts/epub_access_check.py <book.epub>",
            help_result.stdout,
        )

    def test_symlink_book_is_refused_plainly(self):
        book = self.make_book()
        link = self.base / "link.epub"
        link.symlink_to(book)
        result = self.run_check(str(link))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("symlink", result.stdout)
        self.assertNotIn("Traceback", result.stdout)

    def test_gate_stays_at_15_checks_and_covers_epub_access(self):
        path = REPO / "scripts" / "check_all.py"
        spec = importlib.util.spec_from_file_location("epub_access_check_all", path)
        module = importlib.util.module_from_spec(spec)
        old = os.getcwd()
        try:
            os.chdir(REPO)
            spec.loader.exec_module(module)
            checks = module.build_checks()
        finally:
            os.chdir(old)
        self.assertEqual(len(checks), 15)
        self.assertNotIn("epub access", [name for name, _command in checks])
        ci_text = CI.read_text(encoding="utf-8")
        self.assertIn("scripts/epub_access_check.py build/unacceptable.epub", ci_text)
        build_pos = ci_text.index("scripts/build_epub.py")
        access_pos = ci_text.index(
            "scripts/epub_access_check.py build/unacceptable.epub"
        )
        self.assertLess(build_pos, access_pos)
        self.assertIn("- name: EPUB build", ci_text)


if __name__ == "__main__":
    unittest.main()
