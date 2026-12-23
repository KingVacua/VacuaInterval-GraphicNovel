"""Adversarial tests for art_check.py, lettering_check.py and panel_spec.py."""

import hashlib
import os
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
LARGE_BYTES = 80 * 1024 * 1024
TEXT_LIMIT = 8 * 1024 * 1024

VALID_SCRIPT = """# Issue 01: Placeholder

Status: script
Page count: 1
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
Placeholder summary.

## Page 1
### Panel 1
- Shot / framing: Wide shot
- Action: Placeholder action one.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

### Panel 2
- Shot / framing: Close shot
- Action: Placeholder action two.
- Caption: Placeholder caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes:

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

VALID_LETTERING = """# Lettering: issue-01

## Page 1
### Panel 2
- Captions: Placeholder caption.
"""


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


def tree_state(root):
    files = {}
    dirs = set()
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            files[rel] = ("symlink", os.readlink(path))
        elif path.is_dir():
            dirs.add(rel)
        elif path.is_file():
            info = path.stat()
            files[rel] = (
                info.st_size,
                info.st_mtime_ns,
                stat.S_IMODE(info.st_mode),
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    return files, dirs


class BaseArtLettering(unittest.TestCase):
    def make_repo(self, script=VALID_SCRIPT, lettering=VALID_LETTERING):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        shutil.copytree(
            REPO / "scripts",
            root / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", root / "spec")
        for name in ("script", "panels", "lettering", "story-bible"):
            (root / name).mkdir()
        if script is not None:
            self.write_script(root, script)
        if lettering is not None:
            self.write_lettering(root, lettering)
        return root

    def write_script(self, root, text, issue="issue-01"):
        folder = root / "script" / issue
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "script.md").write_bytes(
            text if isinstance(text, bytes) else text.encode("utf-8")
        )

    def write_lettering(self, root, text, issue="issue-01"):
        folder = root / "lettering"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{issue}.md").write_bytes(
            text if isinstance(text, bytes) else text.encode("utf-8")
        )

    @staticmethod
    def write_image(root, issue, panel, size=(1632, 1224), stage="inks", ext="png"):
        folder = root / "panels" / issue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{issue}_p{panel:02d}_{stage}.{ext}"
        path.write_bytes(make_png(*size))
        return path

    def make_valid_art(self, root, issue="issue-01"):
        self.write_image(root, issue, 1)
        self.write_image(root, issue, 2)

    @staticmethod
    def run_tool(root, script, *args, env=None):
        import contextlib
        import io
        import runpy
        import traceback

        out = io.StringIO()
        err = io.StringIO()
        code = 0
        old_cwd = os.getcwd()
        old_argv = sys.argv
        old_path = list(sys.path)
        saved_env = {}
        if env:
            for key, value in env.items():
                saved_env[key] = os.environ.get(key)
                os.environ[key] = value
        try:
            os.chdir(root)
            sys.argv = [f"scripts/{script}", *args]
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    runpy.run_path(
                        str(Path(root) / "scripts" / script),
                        run_name="__main__",
                    )
                except SystemExit as exc:
                    if exc.code is None:
                        code = 0
                    elif isinstance(exc.code, int):
                        code = exc.code
                    else:
                        code = 1
                except BaseException:
                    traceback.print_exc(file=err)
                    code = 1
        finally:
            sys.argv = old_argv
            sys.path[:] = old_path
            try:
                os.chdir(old_cwd)
            except OSError:
                pass
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            for name, module in list(sys.modules.items()):
                filename = getattr(module, "__file__", None)
                if not filename:
                    continue
                try:
                    parent = Path(filename).resolve().parent
                except (OSError, RuntimeError):
                    continue
                if parent.name == "scripts":
                    del sys.modules[name]
        return subprocess.CompletedProcess(
            [sys.executable, f"scripts/{script}", *args],
            code,
            out.getvalue(),
            err.getvalue(),
        )

    def assert_fails_plain(self, result, needle=None):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(result.stderr, "")
        if needle is not None:
            self.assertIn(needle, result.stdout, combined)


class TestArtLetteringFiles(BaseArtLettering):
    def test_symlinked_inputs_are_refused_never_read(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        outside_root = Path(outside.name)
        outside_script = outside_root / "outside.md"
        outside_script.write_text(VALID_SCRIPT, encoding="utf-8")
        outside_lettering = outside_root / "outside-lettering.md"
        outside_lettering.write_text(VALID_LETTERING, encoding="utf-8")
        outside_panels = outside_root / "panels" / "issue-01"
        outside_panels.mkdir(parents=True)
        (outside_panels / "issue-01_p01_inks.png").write_bytes(
            make_png(1632, 1224)
        )
        (outside_panels / "issue-01_p02_inks.png").write_bytes(
            make_png(1632, 1224)
        )

        root = self.make_repo()
        self.make_valid_art(root)
        # Symlinked image.
        (root / "panels" / "issue-01" / "issue-01_p01_inks.png").unlink()
        (root / "panels" / "issue-01" / "issue-01_p01_inks.png").symlink_to(
            outside_panels / "issue-01_p01_inks.png"
        )
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "issue-01_p01_inks.png")
        self.assertIn("symlink", result.stdout.lower())

        # Symlinked panels issue folder.
        root2 = self.make_repo()
        (root2 / "panels" / "issue-01").symlink_to(
            outside_panels, target_is_directory=True
        )
        result = self.run_tool(root2, "art_check.py")
        self.assert_fails_plain(result, "panels/issue-01")
        self.assertIn("symlink", result.stdout.lower())

        # Symlinked script file and script folder.
        root3 = self.make_repo(script=None, lettering=None)
        (root3 / "script" / "issue-01").mkdir()
        (root3 / "script" / "issue-01" / "script.md").symlink_to(outside_script)
        self.make_valid_art(root3)
        (root3 / "lettering" / "issue-01.md").symlink_to(outside_lettering)
        for script, args in (
            ("art_check.py", ()),
            ("lettering_check.py", ()),
            ("panel_spec.py", ("1",)),
        ):
            result = self.run_tool(root3, script, *args)
            self.assert_fails_plain(result, "script/issue-01/script.md")
            self.assertNotIn("ZZZ", result.stdout)
        result = self.run_tool(root3, "lettering_check.py")
        self.assert_fails_plain(result, "lettering/issue-01.md")

        # Symlinked lettering folder.
        root4 = self.make_repo(script=VALID_SCRIPT, lettering=None)
        self.make_valid_art(root4)
        (root4 / "lettering").rmdir()
        outside_lettering_dir = outside_root / "lettering"
        outside_lettering_dir.mkdir()
        (outside_lettering_dir / "issue-01.md").write_text(
            VALID_LETTERING, encoding="utf-8"
        )
        (root4 / "lettering").symlink_to(
            outside_lettering_dir, target_is_directory=True
        )
        result = self.run_tool(root4, "lettering_check.py")
        self.assert_fails_plain(result, "lettering")
        self.assertIn("symlink", result.stdout.lower())

    def test_bad_files_fail_with_plain_lines(self):
        # Images: zero-byte, text named png, unreadable, huge, corrupt jpg.
        cases = (
            ("zero", b"", "empty"),
            ("text", b"not an image", "not a valid PNG or JPEG"),
            ("corrupt-jpg", b"\xff\xd8broken", "not a valid PNG or JPEG"),
        )
        for label, data, needle in cases:
            with self.subTest(image=label):
                root = self.make_repo()
                self.make_valid_art(root)
                path = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
                path.write_bytes(data)
                result = self.run_tool(root, "art_check.py")
                self.assert_fails_plain(result, "issue-01_p01_inks.png")
                self.assertIn(needle, result.stdout)

        root = self.make_repo()
        self.make_valid_art(root)
        path = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
        path.chmod(0)
        self.addCleanup(lambda: path.chmod(0o644) if path.exists() else None)
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "issue-01_p01_inks.png")
        self.assertIn("read", result.stdout.lower())

        root = self.make_repo()
        self.make_valid_art(root)
        path = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
        with open(path, "wb") as handle:
            handle.truncate(LARGE_BYTES + 1)
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "issue-01_p01_inks.png")
        self.assertIn("large", result.stdout.lower())

        # Script files: unreadable, invalid UTF-8, zero-byte, missing.
        script_cases = (
            ("unreadable", None),
            ("invalid-utf8", b"\xff\xfe# Issue\n"),
            ("zero-byte", b""),
            ("missing", None),
        )
        for label, data in script_cases:
            with self.subTest(script=label):
                root = self.make_repo(lettering=None)
                self.make_valid_art(root)
                script_path = root / "script" / "issue-01" / "script.md"
                if label == "missing":
                    script_path.unlink()
                    (root / "script" / "issue-01" / "notes.txt").write_text(
                        "notes\n", encoding="utf-8"
                    )
                elif label == "unreadable":
                    script_path.chmod(0)
                    self.addCleanup(
                        lambda p=script_path: p.chmod(0o644) if p.exists() else None
                    )
                else:
                    script_path.write_bytes(data)
                for script, args in (
                    ("art_check.py", ()),
                    ("lettering_check.py", ()),
                    ("panel_spec.py", ("1",)),
                ):
                    result = self.run_tool(root, script, *args)
                    self.assert_fails_plain(
                        result, "script/issue-01/script.md"
                    )

        # Lettering file cases.
        lettering_cases = (
            ("unreadable", None, "read"),
            ("invalid-utf8", b"\xff\xfe# Lettering\n", "UTF-8"),
            ("zero-byte", b"", "empty"),
            ("json-list", b'["not", "a", "map"]\n', "lettering"),
            ("huge", b"x" * (TEXT_LIMIT + 1), "large"),
        )
        for label, data, needle in lettering_cases:
            with self.subTest(lettering=label):
                root = self.make_repo(lettering=None)
                self.make_valid_art(root)
                lettering_path = root / "lettering" / "issue-01.md"
                if label == "unreadable":
                    lettering_path.write_text(VALID_LETTERING, encoding="utf-8")
                    lettering_path.chmod(0)
                    self.addCleanup(
                        lambda p=lettering_path: p.chmod(0o644)
                        if p.exists()
                        else None
                    )
                else:
                    lettering_path.write_bytes(data)
                result = self.run_tool(root, "lettering_check.py")
                self.assert_fails_plain(result, "lettering/issue-01.md")
                self.assertIn(needle.lower(), result.stdout.lower())

        # panel_spec JSON-list input with a path is refused by name.
        root = self.make_repo(script=None, lettering=None)
        (root / "script" / "issue-01").mkdir()
        (root / "script" / "issue-01" / "spec.json").write_text(
            '["not", "a", "map"]\n', encoding="utf-8"
        )
        result = self.run_tool(root, "panel_spec.py", "script/issue-01/spec.json")
        self.assert_fails_plain(result, "script/issue-01/spec.json")


class TestArtLetteringSpecFields(BaseArtLettering):
    def test_bad_spec_fields_report_field_name_in_all_tools(self):
        cases = (
            ("status-list", "Status: [script]", "Status"),
            ("status-bool", "Status: true", "Status"),
            ("status-null", "Status: null", "Status"),
            ("status-number", "Status: 1", "Status"),
            ("status-empty", "Status:", "Status"),
            ("status-unicode", "Status: f\u00efnal", "Status"),
            ("status-control", "Status: sc\x01ript", "Status"),
            ("status-long", "Status: " + "x" * 80, "Status"),
            ("count-string", 'Page count: "1"', "Page count"),
            ("count-bool", "Page count: true", "Page count"),
            ("count-null", "Page count: null", "Page count"),
            ("count-list", "Page count: []", "Page count"),
            ("count-empty", "Page count:", "Page count"),
            ("count-negative", "Page count: -1", "Page count"),
            ("count-float", "Page count: 1.5", "Page count"),
            ("count-long", "Page count: " + "9" * 80, "Page count"),
            ("count-unicode", "Page count: \uff11", "Page count"),
            ("count-control", "Page count: 1\x01", "Page count"),
            ("refs-list", "Canon references (character and faction IDs): []", "Canon references"),
            ("refs-null", "Canon references (character and faction IDs): null", "Canon references"),
            ("refs-empty", "Canon references (character and faction IDs):", "Canon references"),
            ("refs-long", "Canon references (character and faction IDs): " + "x" * 600, "Canon references"),
            ("refs-unicode", "Canon references (character and faction IDs): CHR-001\u00e9", "Canon references"),
            ("refs-control", "Canon references (character and faction IDs): none\x01", "Canon references"),
            ("unknown-top", "Mood: dark", "Mood"),
            ("unknown-panel", "- Mood: dark", "Mood"),
            ("label-unicode", "- C\u00e4ption: text", "C"),
            ("value-control", "- Action: bad\x01", "Action"),
            ("caption-long", "- Caption: " + "c" * 250, "Caption"),
            ("action-long", "- Action: " + "a" * 1100, "Action"),
        )
        for label, bad_line, field_name in cases:
            with self.subTest(case=label):
                root = self.make_repo(lettering=None)
                self.make_valid_art(root)
                script = VALID_SCRIPT
                if bad_line.startswith("- "):
                    script = script.replace(
                        "- Shot / framing: Wide shot\n",
                        f"- Shot / framing: Wide shot\n{bad_line}\n",
                        1,
                    )
                elif bad_line.startswith("Mood"):
                    script = script.replace(
                        "Status: script\n",
                        f"Status: script\n{bad_line}\n",
                        1,
                    )
                elif bad_line.startswith("Status:") or bad_line.startswith("Page count:") or bad_line.startswith("Canon references"):
                    if bad_line.startswith("Status:"):
                        original = "Status: script"
                    elif bad_line.startswith("Page count:"):
                        original = "Page count: 1"
                    else:
                        original = "Canon references (character and faction IDs): none"
                    script = script.replace(original, bad_line, 1)
                else:
                    script = script.replace("## Page 1\n", f"{bad_line}\n## Page 1\n", 1)
                self.write_script(root, script)
                for script_name, args in (
                    ("panel_spec.py", ("1",)),
                    ("art_check.py", ()),
                    ("lettering_check.py", ()),
                ):
                    result = self.run_tool(root, script_name, *args)
                    self.assert_fails_plain(result, field_name)

    def test_heading_sizes_numbers_and_unicode_are_reported(self):
        bad_headings = (
            ("## Page", "Page"),
            ("## Page 0", "Page"),
            ("## Page -1", "Page"),
            ("## Page true", "Page"),
            ("## Page null", "Page"),
            ("## Page \"1\"", "Page"),
            ("## Page [1]", "Page"),
            ("## Page 1 extra", "Page"),
            ("## Page 12345678", "Page"),
            ("## Page 1\x00", "Page"),
            ("## Page \u0661", "Page"),
        )
        for heading, field_name in bad_headings:
            with self.subTest(page_heading=heading):
                root = self.make_repo(lettering=None)
                self.make_valid_art(root)
                script = VALID_SCRIPT.replace("## Page 1", heading, 1)
                self.write_script(root, script)
                result = self.run_tool(root, "panel_spec.py", "1")
                self.assert_fails_plain(result, field_name)

        for heading, field_name in (
            ("### Panel 0", "Panel"),
            ("### Panel -1", "Panel"),
            ("### Panel true", "Panel"),
            ("### Panel null", "Panel"),
            ("### Panel [1]", "Panel"),
            ("### Panel 1 extra", "Panel"),
            ("### Panel 12345678", "Panel"),
            ("### Panel 1\x00", "Panel"),
        ):
            with self.subTest(panel_heading=heading):
                root = self.make_repo(lettering=None)
                self.make_valid_art(root)
                script = VALID_SCRIPT.replace("### Panel 1", heading, 1)
                self.write_script(root, script)
                result = self.run_tool(root, "panel_spec.py", "1")
                self.assert_fails_plain(result, field_name)

    def test_optional_fields_and_story_unicode_still_pass(self):
        root = self.make_repo()
        self.make_valid_art(root)
        script = VALID_SCRIPT.replace(
            "- Caption: Placeholder caption.",
            "- Caption: Placeholder caption \u00e9 \U0001f600.",
        )
        script = script.replace(
            "- Art notes:\n",
            "- Art notes: Optional art note.\n",
            2,
        )
        self.write_script(root, script)
        for script_name, args in (
            ("panel_spec.py", ("1",)),
            ("art_check.py", ()),
            ("lettering_check.py", ()),
        ):
            result = self.run_tool(root, script_name, *args)
            self.assertEqual(
                result.returncode, 0, result.stdout + result.stderr
            )


class TestArtLetteringFaults(BaseArtLettering):
    def test_negative_faults_each_fail(self):
        # Image does not match its panel box.
        root = self.make_repo(lettering=None)
        self.write_image(root, "issue-01", 1, size=(1600, 1200))
        self.write_image(root, "issue-01", 2)
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "needs 1632 x 1224 pixels")

        # Lettering line overflows.
        root = self.make_repo(lettering=None)
        self.make_valid_art(root)
        self.write_lettering(
            root,
            "# Lettering: issue-01\n\n## Page 1\n### Panel 2\n"
            f"- Captions: {'x' * 250}\n",
        )
        result = self.run_tool(root, "lettering_check.py")
        self.assert_fails_plain(result, "Captions")
        self.assertIn("long", result.stdout.lower())

        # Script caption overflows.
        root = self.make_repo(lettering=None)
        self.make_valid_art(root)
        self.write_lettering(root, VALID_LETTERING)
        script = VALID_SCRIPT.replace(
            "- Caption: Placeholder caption.",
            f"- Caption: {'c' * 250}",
        )
        self.write_script(root, script)
        result = self.run_tool(root, "lettering_check.py")
        self.assert_fails_plain(result, "Caption")
        self.assertIn("long", result.stdout.lower())

        # Empty lettering line and empty entry.
        for text in (
            "# Lettering: issue-01\n\n## Page 1\n### Panel 2\n- Captions:\n",
            "# Lettering: issue-01\n\n## Page 1\n### Panel 2\n",
        ):
            root = self.make_repo(lettering=None)
            self.make_valid_art(root)
            self.write_lettering(root, text)
            result = self.run_tool(root, "lettering_check.py")
            self.assert_fails_plain(result, "lettering/issue-01.md")
            self.assertIn("empty", result.stdout.lower())

        # Missing panel entry / missing panel image.
        root = self.make_repo(lettering="")
        self.make_valid_art(root)
        (root / "lettering" / "issue-01.md").write_text(
            "# Lettering: issue-01\n", encoding="utf-8"
        )
        result = self.run_tool(root, "lettering_check.py")
        self.assert_fails_plain(result, "missing lettering entry")
        root = self.make_repo(lettering=None)
        self.write_image(root, "issue-01", 1)
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "missing panel image")

        # Extra panel on disk / extra lettering entry.
        root = self.make_repo(lettering=None)
        self.make_valid_art(root)
        self.write_image(root, "issue-01", 3)
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "extra panel image")
        root = self.make_repo()
        self.make_valid_art(root)
        self.write_lettering(
            root,
            VALID_LETTERING + "\n### Panel 9\n- Balloons: Extra.\n",
        )
        result = self.run_tool(root, "lettering_check.py")
        self.assert_fails_plain(result, "does not exist")

        # Duplicate lettering panel ids.
        root = self.make_repo()
        self.make_valid_art(root)
        self.write_lettering(
            root,
            VALID_LETTERING + "\n### Panel 2\n- Captions: Again.\n",
        )
        result = self.run_tool(root, "lettering_check.py")
        self.assert_fails_plain(result, "duplicate")
        self.assertIn("panel 2", result.stdout)

        # Duplicate script panel ids.
        root = self.make_repo(lettering=None)
        self.make_valid_art(root)
        script = VALID_SCRIPT.replace(
            "### Panel 2\n- Shot / framing: Close shot\n",
            "### Panel 1\n- Shot / framing: Close shot\n",
            1,
        )
        self.write_script(root, script)
        for script_name, args in (
            ("art_check.py", ()),
            ("lettering_check.py", ()),
            ("panel_spec.py", ("1",)),
        ):
            result = self.run_tool(root, script_name, *args)
            self.assert_fails_plain(result, "duplicate")
            self.assertIn("Panel", result.stdout)

        # Duplicate image stage in two folders for one panel.
        root = self.make_repo(lettering=None)
        self.make_valid_art(root)
        duplicate = root / "panels" / "issue-01" / "inks"
        duplicate.mkdir()
        (duplicate / "issue-01_p01_inks.png").write_bytes(make_png(1632, 1224))
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "duplicate")
        self.assertIn("p01", result.stdout)

        # Zero size PNG dimensions.
        root = self.make_repo(lettering=None)
        self.make_valid_art(root)
        path = root / "panels" / "issue-01" / "issue-01_p01_inks.png"
        def chunk(kind, data):
            return (
                struct.pack(">I", len(data))
                + kind
                + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
            )
        bad_png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 0, 0, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", b"")
            + chunk(b"IEND", b"")
        )
        path.write_bytes(bad_png)
        result = self.run_tool(root, "art_check.py")
        self.assert_fails_plain(result, "issue-01_p01_inks.png")


class TestArtLetteringDeterminism(BaseArtLettering):
    def test_output_is_stable_and_seed_independent(self):
        root = self.make_repo(lettering=None)
        self.make_valid_art(root)
        # Add several faults in different folders.
        (root / "panels" / "issue-01" / "issue-01_p01_inks.png").write_bytes(
            make_png(1600, 1200)
        )
        self.write_image(root, "issue-01", 3)
        (root / "panels" / "issue-01" / "bad.png").write_bytes(b"x")
        self.write_lettering(
            root,
            "# Lettering: issue-01\n\n## Page 1\n### Panel 2\n"
            f"- Captions: {'x' * 250}\n\n### Panel 9\n- Balloons: Extra.\n",
        )
        for script_name, args in (
            ("art_check.py", ()),
            ("lettering_check.py", ()),
            ("panel_spec.py", ("1",)),
        ):
            outputs = []
            for seed in ("0", "0", "12345"):
                result = self.run_tool(
                    root, script_name, *args, env={"PYTHONHASHSEED": seed}
                )
                outputs.append(
                    (result.returncode, result.stdout, result.stderr)
                )
            self.assertEqual(outputs[0], outputs[1], script_name)
            self.assertEqual(outputs[0], outputs[2], script_name)
            self.assertNotIn("Traceback", outputs[0][1] + outputs[0][2])


class TestArtLetteringArguments(BaseArtLettering):
    def test_bad_arguments_plain_error_and_help_prints_usage(self):
        root = self.make_repo()
        for script_name, args_list in (
            (
                "art_check.py",
                (("--bogus",), ("--output",), ("1",), ("--help", "--bogus")),
            ),
            (
                "lettering_check.py",
                (("--bogus",), ("--output",), ("1",), ("--help", "--bogus")),
            ),
            (
                "panel_spec.py",
                (("--bogus",), ("--output",), ("1", "2"), ("--help", "--bogus")),
            ),
        ):
            for args in args_list:
                with self.subTest(script=script_name, args=args):
                    result = self.run_tool(root, script_name, *args)
                    self.assert_fails_plain(result)
                    lines = result.stdout.strip().splitlines()
                    self.assertEqual(len(lines), 1, result.stdout)
                    self.assertTrue(lines[0].startswith("Error: "))
                    self.assertNotIn("usage", result.stdout.lower())
                    self.assertNotIn("usage", result.stderr.lower())
            for help_arg in ("--help", "-h"):
                with self.subTest(script=script_name, help=help_arg):
                    result = self.run_tool(root, script_name, help_arg)
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    self.assertIn("usage", result.stdout.lower())
                    self.assertEqual(result.stderr, "")
                    if script_name == "panel_spec.py":
                        self.assertIn("scripts/panel_spec.py", result.stdout)


class TestArtLetteringReadOnly(BaseArtLettering):
    def test_read_only_runs_leave_tree_unchanged_and_no_pycache(self):
        root = self.make_repo()
        self.make_valid_art(root)
        (root / "story-bible" / "note.md").write_text(
            "story note\n", encoding="utf-8"
        )
        (root / "roles.json").write_text('{"roles": {}}\n', encoding="utf-8")
        before = tree_state(root)
        for script_name, args in (
            ("art_check.py", ()),
            ("lettering_check.py", ()),
            ("panel_spec.py", ("1",)),
        ):
            result = self.run_tool(root, script_name, *args)
            self.assertEqual(
                result.returncode, 0, result.stdout + result.stderr
            )
        self.assertEqual(tree_state(root), before)
        self.assertEqual(list(root.rglob("__pycache__")), [])
        self.assertFalse((root / "build").exists())


if __name__ == "__main__":
    unittest.main()
