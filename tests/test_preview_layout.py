"""Adversarial tests for the preview and layout sheet HTML builders."""

import base64
import hashlib
import html.parser
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PREVIEW = REPO / "scripts" / "build_preview.py"
LAYOUT = REPO / "scripts" / "layout_sheet.py"

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zt9sAAAAASUVORK5CYII="
)

ALLOWED_PREVIEW_TAGS = {
    "html",
    "head",
    "meta",
    "title",
    "style",
    "body",
    "h1",
    "h2",
    "h3",
    "h4",
    "p",
    "section",
    "article",
    "pre",
    "figure",
    "img",
}
ALLOWED_LAYOUT_TAGS = {
    "html",
    "head",
    "meta",
    "title",
    "style",
    "body",
    "main",
    "h1",
    "p",
    "section",
    "h2",
    "div",
    "article",
}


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


def parse_page(text):
    parser = PageParser()
    parser.feed(text)
    parser.close()
    return parser


def hashes(root, names):
    result = {}
    for name in names:
        base = root / name
        if base.is_file():
            result[name] = hashlib.sha256(base.read_bytes()).hexdigest()
        elif base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    result[str(path.relative_to(root))] = hashlib.sha256(
                        path.read_bytes()
                    ).hexdigest()
    return result


class BasePreviewLayout(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def write_script(self, root, issue, text):
        folder = root / "script" / issue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "script.md"
        path.write_text(text, encoding="utf-8")
        return path

    def write_image(self, root, issue, panel, data=TINY_PNG):
        folder = root / "panels" / issue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{issue}_p{panel:02d}_inks.png"
        path.write_bytes(data)
        return path

    @staticmethod
    def run_preview(root, *args):
        return subprocess.run(
            [sys.executable, str(PREVIEW), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def run_layout(root, *args):
        return subprocess.run(
            [sys.executable, str(LAYOUT), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )


class TestPreviewLayoutEscaping(BasePreviewLayout):
    def test_story_text_is_plain_text_and_never_becomes_markup(self):
        root = self.make_temp()
        issue = "issue-<b>&\"'"
        title = "<script>alert(1)</script> & \" ' > <img src=x onerror=alert(1)>"
        caption = "<script>alert(2)</script> & \" ' onerror=alert(3)"
        action = "<img src=x onerror=alert(4)> & < > \" '"
        lettering = "<script>alert(5)</script> onerror=alert(6) & \" '"
        self.write_script(
            root,
            issue,
            f"# {title}\n\n## Page 1\n### Panel 1\n"
            f"- Action: {action}\n- Caption: {caption}\n",
        )
        self.write_image(root, issue, 1)
        (root / "lettering").mkdir()
        (root / "lettering" / f"{issue}.md").write_text(
            f"# Lettering: {issue}\n\n## Page 1\n### Panel 1\n{lettering}\n",
            encoding="utf-8",
        )

        result = self.run_preview(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        outputs = list((root / "build").glob("*.html"))
        self.assertEqual(len(outputs), 1, outputs)
        raw = outputs[0].read_text(encoding="utf-8")
        page = parse_page(raw)

        tags = [tag for tag, _ in page.tags]
        self.assertTrue(set(tags) <= ALLOWED_PREVIEW_TAGS, tags)
        self.assertNotIn("script", tags)
        for tag, attrs in page.tags:
            for name, value in attrs:
                self.assertFalse(name.lower().startswith("on"), (tag, name))
                if name in ("src", "href", "srcset", "style"):
                    self.assertNotIn("http://", value.lower())
                    self.assertNotIn("https://", value.lower())
                    self.assertNotIn("javascript:", value.lower())
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", raw)
        self.assertNotIn("<script>", raw)
        self.assertNotIn("<img src=x", raw)
        self.assertNotIn("<b>&", raw)

        text = "\n".join(page.data)
        for expected in (issue, title, action, caption, lettering):
            self.assertIn(expected, text)
        img_alts = [
            dict(attrs)["alt"]
            for tag, attrs in page.tags
            if tag == "img"
        ]
        self.assertEqual(img_alts, ["Page 1 Panel 1 art"])
        for alt in img_alts:
            self.assertNotIn("<", alt)
            self.assertNotIn("onerror", alt)

        layout_out = root / "layout.html"
        layout_result = self.run_layout(
            root,
            f"script/{issue}/script.md",
            "--output",
            str(layout_out),
        )
        self.assertEqual(
            layout_result.returncode, 0,
            layout_result.stdout + layout_result.stderr,
        )
        layout_raw = layout_out.read_text(encoding="utf-8")
        layout_page = parse_page(layout_raw)
        layout_tags = [tag for tag, _ in layout_page.tags]
        self.assertTrue(set(layout_tags) <= ALLOWED_LAYOUT_TAGS, layout_tags)
        self.assertNotIn("script", layout_tags)
        for secret in (
            "alert(1)",
            "alert(2)",
            "alert(3)",
            "alert(4)",
            "alert(5)",
            "alert(6)",
            "onerror",
            issue,
        ):
            self.assertNotIn(secret, layout_raw)


class TestPreviewLayoutOddContent(BasePreviewLayout):
    def test_odd_content_and_empty_folder_build_and_missing_script_continues(self):
        root = self.make_temp()
        long_line = "A" * 20000 + " unicode \u00e9 \U0001f600"
        self.write_script(
            root,
            "issue-01",
            "# Long \U0001f600 title\n\n## Page 1\n### Panel 1\n"
            f"- Action: {long_line}\n\n- Caption:\n",
        )
        self.write_image(root, "issue-01", 1)
        self.write_script(root, "issue-02", "# Only a title\n")
        (root / "script" / "issue-03").mkdir()
        (root / "script" / "issue-04").mkdir()
        (root / "script" / "issue-04" / "notes.txt").write_text(
            "notes without a script\n", encoding="utf-8"
        )
        self.write_script(
            root,
            "issue-05",
            "# Normal\n\n## Page 1\n### Panel 1\n- Action: Normal action.\n",
        )
        self.write_image(root, "issue-05", 1)

        result = self.run_preview(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: script/issue-04/script.md is not found", result.stdout
        )
        self.assertEqual(result.stderr.count("Traceback"), 0)
        build = root / "build"
        for issue in ("issue-01", "issue-02", "issue-03", "issue-05"):
            self.assertTrue((build / f"{issue}.html").is_file(), issue)
        self.assertFalse((build / "issue-04.html").exists())
        long_page = (build / "issue-01.html").read_text(encoding="utf-8")
        self.assertIn(long_line, long_page)
        self.assertIn("No pages yet.", (build / "issue-02.html").read_text(encoding="utf-8"))
        self.assertIn("No pages yet.", (build / "issue-03.html").read_text(encoding="utf-8"))

        single = self.run_preview(root, "3")
        self.assertEqual(single.returncode, 0, single.stdout + single.stderr)
        self.assertIn(
            "No pages yet.", (build / "issue-03.html").read_text(encoding="utf-8")
        )

        layout_out = root / "layout.html"
        for arg in ("1", "2", "3"):
            layout_result = self.run_layout(
                root, arg, "--output", str(layout_out)
            )
            self.assertEqual(
                layout_result.returncode, 0,
                (arg, layout_result.stdout, layout_result.stderr),
            )
            layout_text = layout_out.read_text(encoding="utf-8")
            if arg in ("2", "3"):
                self.assertIn("No pages.", layout_text)
            self.assertNotIn("Only a title", layout_text)

        missing_layout = self.run_layout(
            root, "4", "--output", str(root / "missing-layout.html")
        )
        self.assertEqual(missing_layout.returncode, 1)
        self.assertIn(
            "Error: script/issue-04/script.md is not found",
            missing_layout.stdout,
        )
        self.assertFalse((root / "missing-layout.html").exists())


class TestPreviewLayoutFiles(BasePreviewLayout):
    def test_bad_images_are_skipped_and_symlinked_scripts_are_refused(self):
        root = self.make_temp()
        outside = self.make_temp()
        panels = root / "panels" / "issue-01"
        panels.mkdir(parents=True)
        self.write_script(
            root,
            "issue-01",
            "# Images\n\n## Page 1\n"
            + "".join(
                f"### Panel {n}\n- Action: Panel {n}.\n\n"
                for n in range(1, 7)
            ),
        )
        (panels / "issue-01_p02_inks.png").write_bytes(b"")
        (panels / "issue-01_p03_inks.png").write_bytes(b"not an image")
        unreadable = panels / "issue-01_p04_inks.png"
        unreadable.write_bytes(TINY_PNG)
        unreadable.chmod(0)
        self.addCleanup(lambda: unreadable.chmod(0o644) if unreadable.exists() else None)
        outside_image = outside / "secret.png"
        outside_image.write_bytes(TINY_PNG)
        (panels / "issue-01_p05_inks.png").symlink_to(outside_image)
        (panels / "issue-01_p06_inks.png").write_bytes(TINY_PNG)

        outside_script = outside / "outside.md"
        outside_script.write_text(
            "# OUTSIDE_SECRET\n\n## Page 1\n### Panel 1\n- Action: SECRET_LINE\n",
            encoding="utf-8",
        )
        (root / "script" / "issue-02").mkdir()
        (root / "script" / "issue-02" / "script.md").symlink_to(outside_script)

        result = self.run_preview(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/issue-02", result.stdout)
        self.assertIn("Error:", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        html_text = (root / "build" / "issue-01.html").read_text(encoding="utf-8")
        self.assertEqual(html_text.count("<img "), 1)
        self.assertIn("../panels/issue-01/issue-01_p06_inks.png", html_text)
        self.assertNotIn("outside", html_text.lower())
        self.assertNotIn("issue-01_p05_inks.png", html_text)
        self.assertNotIn("SECRET", html_text)
        self.assertFalse((root / "build" / "issue-02.html").exists())
        self.assertEqual(html_text.count('<p class="missing">missing</p>'), 5)
        self.assertEqual(
            [p.name for p in (root / "build").iterdir() if p.name.endswith(".tmp")],
            [],
        )

        explicit = self.run_preview(root, "2")
        self.assertEqual(explicit.returncode, 1)
        self.assertEqual(len(explicit.stdout.strip().splitlines()), 1)
        self.assertTrue(explicit.stdout.startswith("Error: "))
        self.assertIn("script/issue-02", explicit.stdout)
        self.assertNotIn("SECRET", explicit.stdout + explicit.stderr)
        self.assertFalse((root / "build" / "issue-02.html").exists())

        layout_out = root / "layout.html"
        layout_result = self.run_layout(
            root, "2", "--output", str(layout_out)
        )
        self.assertEqual(layout_result.returncode, 1)
        self.assertTrue(layout_result.stdout.startswith("Error: "))
        self.assertIn("script/issue-02", layout_result.stdout)
        self.assertNotIn("usage", layout_result.stdout.lower())
        self.assertNotIn("SECRET", layout_result.stdout)
        self.assertFalse(layout_out.exists())


class TestPreviewLayoutOutputPath(BasePreviewLayout):
    def test_layout_refuses_protected_folders_symlinks_and_bad_writes(self):
        root = self.make_temp()
        outside = self.make_temp()
        script = self.write_script(
            root,
            "issue-01",
            "# Test\n\n## Page 1\n### Panel 1\n- Action: Test.\n",
        )
        original_script = script.read_bytes()
        for name in (".git", "story-bible", "lettering", "panels", "build"):
            (root / name).mkdir()

        for target in (
            "script/out.html",
            ".git/out.html",
            "story-bible/out.html",
            "lettering/out.html",
            "panels/out.html",
            "build/../script/out2.html",
            str(root / "script" / "abs.html"),
        ):
            result = self.run_layout(root, "1", "--output", target)
            self.assertEqual(result.returncode, 1, target)
            self.assertEqual(len(result.stdout.strip().splitlines()), 1, target)
            self.assertTrue(result.stdout.startswith("Error: "), target)
            self.assertNotIn("usage", result.stdout.lower(), target)
            self.assertEqual(script.read_bytes(), original_script)
            self.assertFalse((root / target).exists() if not Path(target).is_absolute() else Path(target).exists())

        outside_old = outside / "old.html"
        outside_old.write_text("OLD", encoding="utf-8")
        link = root / "build" / "link.html"
        link.symlink_to(outside_old)
        result = self.run_layout(root, "1", "--output", str(link))
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertEqual(outside_old.read_text(encoding="utf-8"), "OLD")
        self.assertTrue(link.is_symlink())
        self.assertEqual(list((root / "build").iterdir()), [link])

        outside_dir = outside / "dir"
        outside_dir.mkdir()
        parent_link = root / "outlink"
        parent_link.symlink_to(outside_dir)
        result = self.run_layout(
            root, "1", "--output", str(parent_link / "x.html")
        )
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertEqual(list(outside_dir.iterdir()), [])

        old = root / "build" / "ro.html"
        old.write_text("OLD", encoding="utf-8")
        old.chmod(0o444)
        self.addCleanup(lambda: old.chmod(0o644) if old.exists() else None)
        result = self.run_layout(root, "1", "--output", str(old))
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertEqual(old.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(
            sorted(p.name for p in (root / "build").iterdir()),
            ["link.html", "ro.html"],
        )

        ro_dir = root / "ro_dir"
        ro_dir.mkdir()
        ro_dir.chmod(0o555)
        self.addCleanup(lambda: ro_dir.chmod(0o755) if ro_dir.exists() else None)
        result = self.run_layout(
            root, "1", "--output", str(ro_dir / "new.html")
        )
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertEqual(list(ro_dir.iterdir()), [])

        writable = root / "build" / "existing.html"
        writable.write_text("OLD", encoding="utf-8")
        result = self.run_layout(root, "1", "--output", str(writable))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(
            writable.read_text(encoding="utf-8").startswith("<!doctype html>")
        )
        self.assertEqual(
            sorted(p.name for p in (root / "build").iterdir()),
            ["existing.html", "link.html", "ro.html"],
        )

    def test_preview_refuses_symlinks_and_bad_writes_and_writes_atomically(self):
        root = self.make_temp()
        outside = self.make_temp()
        self.write_script(
            root,
            "issue-01",
            "# Test\n\n## Page 1\n### Panel 1\n- Action: Test.\n",
        )
        self.write_image(root, "issue-01", 1)

        outside_dir = outside / "dir"
        outside_dir.mkdir()
        build_link = root / "build"
        build_link.symlink_to(outside_dir)
        result = self.run_preview(root, "1")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertIn("cannot create build/ folder", result.stdout)
        self.assertEqual(list(outside_dir.iterdir()), [])
        build_link.unlink()

        build = root / "build"
        build.mkdir()
        outside_old = outside / "old.html"
        outside_old.write_text("OLD", encoding="utf-8")
        output = build / "issue-01.html"
        output.symlink_to(outside_old)
        result = self.run_preview(root, "1")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertEqual(outside_old.read_text(encoding="utf-8"), "OLD")
        self.assertTrue(output.is_symlink())
        self.assertEqual(list(build.iterdir()), [output])
        output.unlink()

        output.write_text("OLD", encoding="utf-8")
        output.chmod(0o444)
        self.addCleanup(lambda: output.chmod(0o644) if output.exists() else None)
        result = self.run_preview(root, "1")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertEqual(output.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(list(build.iterdir()), [output])
        output.chmod(0o644)

        result = self.run_preview(root, "1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(output.read_text(encoding="utf-8").startswith("<!doctype html>"))
        self.assertEqual(list(build.iterdir()), [output])

        output.unlink()
        output.mkdir()
        result = self.run_preview(root, "1")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("Error: "))
        self.assertTrue(output.is_dir())
        self.assertEqual(list(build.iterdir()), [output])


class TestPreviewLayoutArguments(BasePreviewLayout):
    def assert_plain_error(self, result):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn("usage", result.stdout.lower())
        self.assertNotIn("usage", result.stderr.lower())
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")

    def test_layout_bad_arguments_are_one_plain_error_and_help_prints_usage(self):
        root = self.make_temp()
        self.write_script(
            root,
            "issue-01",
            "# Test\n\n## Page 1\n### Panel 1\n- Action: Test.\n",
        )
        for args in (
            ("--bogus",),
            ("1", "--output"),
            ("1", "2"),
            ("--sample", "1"),
            (),
            ("--help", "--bogus"),
        ):
            result = self.run_layout(root, *args)
            self.assert_plain_error(result)
            self.assertFalse((root / "build").exists(), args)
        for help_arg in ("--help", "-h"):
            result = self.run_layout(root, help_arg)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("usage", result.stdout.lower())
            self.assertEqual(result.stderr, "")
            self.assertFalse((root / "build").exists())

    def test_preview_bad_arguments_are_one_plain_error_and_help_prints_usage(self):
        root = self.make_temp()
        self.write_script(
            root,
            "issue-01",
            "# Test\n\n## Page 1\n### Panel 1\n- Action: Test.\n",
        )
        for args in (
            ("--bogus",),
            ("--output",),
            ("1", "--help"),
            ("abc",),
            ("1", "2", "--help"),
        ):
            result = self.run_preview(root, *args)
            self.assert_plain_error(result)
            self.assertFalse((root / "build").exists(), args)
        for help_arg in ("--help", "-h"):
            result = self.run_preview(root, help_arg)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("usage", result.stdout.lower())
            self.assertEqual(result.stderr, "")
            self.assertFalse((root / "build").exists())


class TestPreviewLayoutLocalDeterministic(BasePreviewLayout):
    def test_no_remote_resources_and_repeat_runs_are_byte_identical(self):
        root = self.make_temp()
        self.write_script(
            root,
            "issue-01",
            "# Title https://evil.example/x\n\n## Page 1\n### Panel 1\n"
            "- Action: <img src=\"https://evil.example/a.png\"> "
            "http://evil.example/b\n",
        )
        self.write_image(root, "issue-01", 1)
        self.assertEqual(
            self.run_preview(root, "1").returncode, 0
        )
        output = root / "build" / "issue-01.html"
        first = output.read_bytes()
        self.assertEqual(self.run_preview(root, "1").returncode, 0)
        self.assertEqual(output.read_bytes(), first)
        raw = first.decode("utf-8")
        page = parse_page(raw)
        tags = [tag for tag, _ in page.tags]
        self.assertTrue(set(tags) <= ALLOWED_PREVIEW_TAGS, tags)
        for tag, attrs in page.tags:
            for name, value in attrs:
                if name in ("src", "href", "srcset", "style", "action"):
                    lower = value.lower()
                    self.assertNotIn("http://", lower)
                    self.assertNotIn("https://", lower)
                    self.assertNotIn("//", lower)
        self.assertNotIn("<script", raw.lower())
        self.assertNotIn("<link", raw.lower())
        self.assertEqual(raw.count("<style>"), 1)

        sample = root / "sample1.html"
        sample2 = root / "sample2.html"
        self.assertEqual(
            self.run_layout(root, "--sample", "--output", str(sample)).returncode,
            0,
        )
        self.assertEqual(
            self.run_layout(root, "--sample", "--output", str(sample2)).returncode,
            0,
        )
        layout_first = sample.read_bytes()
        self.assertEqual(layout_first, sample2.read_bytes())
        self.assertEqual(
            self.run_layout(root, "--sample", "--output", str(sample)).returncode,
            0,
        )
        self.assertEqual(sample.read_bytes(), layout_first)
        layout_text = layout_first.decode("utf-8")
        layout_page = parse_page(layout_text)
        layout_tags = [tag for tag, _ in layout_page.tags]
        self.assertTrue(set(layout_tags) <= ALLOWED_LAYOUT_TAGS, layout_tags)
        self.assertNotIn("http://", layout_text.lower())
        self.assertNotIn("https://", layout_text.lower())
        self.assertNotIn("<script", layout_text.lower())
        self.assertNotIn("<link", layout_text.lower())
        self.assertNotIn("<img", layout_text.lower())


class TestPreviewLayoutNoSourceChanges(BasePreviewLayout):
    def test_scripts_do_not_change_source_folders(self):
        root = self.make_temp()
        self.write_script(
            root,
            "issue-01",
            "# Test\n\n## Page 1\n### Panel 1\n- Action: Test.\n",
        )
        self.write_image(root, "issue-01", 1)
        (root / "lettering").mkdir()
        (root / "lettering" / "issue-01.md").write_text(
            "# Lettering\n\n## Page 1\n### Panel 1\n- Balloons: Test.\n",
            encoding="utf-8",
        )
        (root / "story-bible").mkdir()
        (root / "story-bible" / "note.md").write_text("story note\n", encoding="utf-8")
        (root / "canon").mkdir()
        (root / "roles.json").write_text('{"roles": {}}\n', encoding="utf-8")
        before = hashes(
            root,
            ("script", "panels", "lettering", "story-bible", "roles.json", "canon"),
        )
        self.assertEqual(
            self.run_preview(root, "1").returncode, 0
        )
        layout_out = root / "build" / "layout-issue-01.html"
        result = self.run_layout(root, "1", "--output", str(layout_out))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_layout(
            root, "--sample", "--output", str(root / "build" / "layout-sample.html")
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            hashes(
                root,
                ("script", "panels", "lettering", "story-bible", "roles.json", "canon"),
            ),
            before,
        )
        self.assertEqual(
            sorted(p.name for p in root.iterdir()),
            [
                "build",
                "canon",
                "lettering",
                "panels",
                "roles.json",
                "script",
                "story-bible",
            ],
        )
        self.assertEqual(
            sorted(p.name for p in (root / "build").iterdir()),
            ["issue-01.html", "layout-issue-01.html", "layout-sample.html"],
        )
        self.assertEqual(list(root.rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
