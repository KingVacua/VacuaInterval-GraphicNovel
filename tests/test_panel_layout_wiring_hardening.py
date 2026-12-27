"""Adversarial hardening tests for panel_spec, layout_sheet and wiring_check."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import run_python_script  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
PANEL_SPEC = REPO / "scripts" / "panel_spec.py"
LAYOUT_SHEET = REPO / "scripts" / "layout_sheet.py"
WIRING_CHECK = REPO / "scripts" / "wiring_check.py"

MINIMAL_SCRIPT = "# Issue 01: Fixture\n\n## Page 1\n### Panel 1\n- Caption: x\n"
SAMPLE_PLACE = "TEXT_LIMIT = 8 * 1024 * 1024\n"


class BaseCase(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def make_script(self, root, text=MINIMAL_SCRIPT, issue="issue-01"):
        folder = root / "script" / issue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "script.md"
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
        return path

    @staticmethod
    def run_script(script, cwd, *args, seed=None):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if seed is not None:
            env["PYTHONHASHSEED"] = str(seed)
            return subprocess.run(
                [sys.executable, str(script), *args],
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        return run_python_script(script, cwd, args=args, env=env)

    def assert_plain_one_line(self, result, root, name=None):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(result.stderr, "", combined)
        self.assertNotIn("Traceback", combined)
        self.assertNotIn(str(root), combined)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertNotIn("usage", combined.lower())
        if name is not None:
            self.assertIn(name, result.stdout)


class TestBadScriptInputs(BaseCase):
    def test_bad_panel_and_layout_inputs_fail_one_plain_line(self):
        cases = (
            "missing",
            "empty",
            "wrong_type",
            "invalid_utf8",
            "oversized",
            "symlink",
            "absolute",
        )
        for script in (PANEL_SPEC, LAYOUT_SHEET):
            for case in cases:
                with self.subTest(script=script.name, case=case):
                    root = self.make_temp()
                    outside = self.make_temp()
                    path = root / "script" / "issue-01" / "script.md"
                    path.parent.mkdir(parents=True)
                    if case == "missing":
                        (path.parent / "notes.txt").write_text("x", encoding="utf-8")
                        arg = "script/issue-01/script.md"
                    elif case == "empty":
                        path.write_bytes(b"")
                        arg = "1"
                    elif case == "wrong_type":
                        path.mkdir()
                        arg = "1"
                    elif case == "invalid_utf8":
                        path.write_bytes(b"# Issue 01: T\n\xff\xfe\n")
                        arg = "1"
                    elif case == "oversized":
                        with open(path, "wb") as handle:
                            handle.truncate(8 * 1024 * 1024 + 1)
                        arg = "1"
                    elif case == "symlink":
                        target = outside / "outside.md"
                        target.write_text(MINIMAL_SCRIPT, encoding="utf-8")
                        path.symlink_to(target)
                        arg = "1"
                    else:
                        path.write_text(MINIMAL_SCRIPT, encoding="utf-8")
                        arg = str(path)
                    result = self.run_script(script, root, arg)
                    self.assert_plain_one_line(
                        result,
                        root,
                        None if case == "absolute" else "script/issue-01/script.md",
                    )

    def test_corrupt_headings_and_sizes_fail_plainly(self):
        bad_scripts = (
            "dup-page",
            "zero-page",
            "zero-panel",
            "malformed-page",
            "malformed-panel",
            "huge-page",
            "huge-panel",
            "panel-before-page",
            "huge-pages",
            "huge-panels",
            "page-count-mismatch",
            "long-line",
            "long-caption",
            "unknown-field",
            "bad-status",
            "bad-page-count",
        )
        for script in (PANEL_SPEC, LAYOUT_SHEET):
            for case in bad_scripts:
                with self.subTest(script=script.name, case=case):
                    root = self.make_temp()
                    if case == "dup-page":
                        text = (
                            "# Issue 01: T\n\n## Page 1\n### Panel 1\n- Caption: x\n"
                            "## Page 1\n### Panel 2\n- Caption: x\n"
                        )
                    elif case == "zero-page":
                        text = "# Issue 01: T\n\n## Page 0\n### Panel 1\n- Caption: x\n"
                    elif case == "zero-panel":
                        text = "# Issue 01: T\n\n## Page 1\n### Panel 0\n- Caption: x\n"
                    elif case == "malformed-page":
                        text = "# Issue 01: T\n\n## Page one\n### Panel 1\n- Caption: x\n"
                    elif case == "malformed-panel":
                        text = "# Issue 01: T\n\n## Page 1\n### Panel one\n- Caption: x\n"
                    elif case == "huge-page":
                        text = "# Issue 01: T\n\n## Page " + "9" * 5000 + "\n"
                    elif case == "huge-panel":
                        text = (
                            "# Issue 01: T\n\n## Page 1\n### Panel "
                            + "9" * 5000
                            + "\n"
                        )
                    elif case == "panel-before-page":
                        text = "# Issue 01: T\n\n### Panel 1\n- Caption: x\n"
                    elif case == "huge-pages":
                        text = "# Issue 01: T\n" + "".join(
                            f"## Page {n}\n### Panel 1\n- Caption: x\n"
                            for n in range(1, 151)
                        )
                    elif case == "huge-panels":
                        text = "# Issue 01: T\n\n## Page 1\n" + "".join(
                            f"### Panel {n}\n- Caption: x\n"
                            for n in range(1, 31)
                        )
                    elif case == "page-count-mismatch":
                        text = (
                            "# Issue 01: T\n\nPage count: 2\n\n"
                            "## Page 1\n### Panel 1\n- Caption: x\n"
                        )
                    elif case == "long-caption":
                        text = (
                            "# Issue 01: T\n\n## Page 1\n### Panel 1\n"
                            "- Caption: " + "c" * 250 + "\n"
                        )
                    elif case == "unknown-field":
                        text = (
                            "# Issue 01: T\n\n## Page 1\n### Panel 1\n"
                            "- Mood: dark\n"
                        )
                    elif case == "bad-status":
                        text = (
                            "# Issue 01: T\n\nStatus: [script]\n\n"
                            "## Page 1\n### Panel 1\n- Caption: x\n"
                        )
                    elif case == "bad-page-count":
                        text = (
                            "# Issue 01: T\n\nPage count: \"1\"\n\n"
                            "## Page 1\n### Panel 1\n- Caption: x\n"
                        )
                    else:
                        text = (
                            "# Issue 01: T\n\n## Page 1\n### Panel 1\n"
                            "- Action: " + "a" * 150000 + "\n"
                        )
                    self.make_script(root, text)
                    out = root / "out.html"
                    args = ("1",) if script is PANEL_SPEC else (
                        "1", "--output", str(out)
                    )
                    result = self.run_script(script, root, *args)
                    self.assert_plain_one_line(result, root)
                    self.assertFalse(out.exists())

    def test_layout_sample_is_valid_and_bad_api_data_raises_plainly(self):
        code = r"""
import sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import layout_sheet
import panel_spec

def expect_value_error(label, fn):
    try:
        fn()
    except ValueError as exc:
        text = str(exc)
        assert text and "\n" not in text, (label, text)
        return
    except BaseException as exc:
        raise AssertionError(f"{label}: wrong exception {type(exc).__name__}: {exc}")
    raise AssertionError(f"{label}: no ValueError")

def expect_entry_errors(label, entry):
    errors = panel_spec.validate_spec_entry(entry)
    assert errors, f"{label}: no validation errors"
    assert all("\n" not in error for error in errors), (label, errors)

expect_value_error("huge panel count", lambda: panel_spec.panel_pixel_size(10**9))
expect_entry_errors("small image width",
    {"index": 1, "page": 1, "panel": 1, "width": 1, "height": 750})
expect_entry_errors("tiny image height",
    {"index": 1, "page": 1, "panel": 1, "width": 1000, "height": 1})
expect_entry_errors("oversized image",
    {"index": 1, "page": 1, "panel": 1, "width": 999999, "height": 750})
expect_entry_errors("huge page id",
    {"index": 1, "page": 999999, "panel": 1, "width": 1632, "height": 1224})
assert panel_spec.validate_spec_entry(
    {"index": 1, "page": 1, "panel": 1, "width": 1632, "height": 1224}) == []

original = {name: getattr(layout_sheet, name) for name in (
    "ROOT_FONT_PX", "PAGE_MAX_REM", "PAGE_PADDING_REM", "PANEL_GAP_REM",
    "PANEL_MIN_REM", "PANEL_BORDER_PX", "PANEL_PADDING_REM", "ART_RATIO",
)}
patches = (
    ("ROOT_FONT_PX", "x"),
    ("PAGE_MAX_REM", 0),
    ("PAGE_PADDING_REM", -1),
    ("PAGE_PADDING_REM", 20),
    ("PANEL_GAP_REM", -1),
    ("PANEL_MIN_REM", 0),
    ("PANEL_BORDER_PX", -1),
    ("PANEL_PADDING_REM", float("nan")),
    ("ART_RATIO", (0, 3)),
    ("ART_RATIO", ("4", 3)),
    ("PAGE_MAX_REM", 1000),
)
pages = [{"number": 1, "panels": [{"number": 1}, {"number": 2}]}]
for name, value in patches:
    for key, old in original.items():
        setattr(layout_sheet, key, old)
    setattr(layout_sheet, name, value)
    expect_value_error(f"layout {name}={value!r} pixel", lambda: panel_spec.panel_pixel_size(2))
    expect_value_error(f"layout {name}={value!r} render", lambda: layout_sheet.render_sheet(pages))
for key, old in original.items():
    setattr(layout_sheet, key, old)

bad_pages = (
    ("dict pages", {"number": 1, "panels": []}),
    ("too many pages", [{"number": n, "panels": []} for n in range(1, 102)]),
    ("too many panels", [{"number": 1, "panels": [{"number": n} for n in range(1, 22)]}]),
    ("duplicate page", [{"number": 1, "panels": []}, {"number": 1, "panels": []}]),
    ("duplicate panel", [{"number": 1, "panels": [{"number": 1}, {"number": 1}]}]),
    ("zero page", [{"number": 0, "panels": []}]),
    ("huge panel", [{"number": 1, "panels": [{"number": 999999}]}]),
)
for label, value in bad_pages:
    expect_value_error("render " + label, lambda v=value: layout_sheet.render_sheet(v))
print("API_OK")
"""
        root = self.make_temp()
        result = subprocess.run(
            [sys.executable, "-B", "-c", code, str(REPO / "scripts")],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("API_OK", result.stdout)

        sample = root / "sample.html"
        result = self.run_script(
            LAYOUT_SHEET, root, "--sample", "--output", str(sample)
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(sample.is_file())


class TestArguments(BaseCase):
    def test_bad_arguments_are_one_plain_line_and_help_works(self):
        root = self.make_temp()
        self.make_script(root)
        (root / "script" / "issue-01" / "script.md").write_text(
            MINIMAL_SCRIPT, encoding="utf-8"
        )
        absolute = str(root / "script" / "issue-01" / "script.md")
        cases = (
            (PANEL_SPEC, ("--bogus",)),
            (PANEL_SPEC, ("--output",)),
            (PANEL_SPEC, ("1", "2")),
            (PANEL_SPEC, ("--help", "--bogus")),
            (PANEL_SPEC, ("",)),
            (PANEL_SPEC, ("9" * 5000,)),
            (PANEL_SPEC, ("1\n2",)),
            (PANEL_SPEC, (absolute,)),
            (PANEL_SPEC, ("../outside.md",)),
            (LAYOUT_SHEET, ("--bogus",)),
            (LAYOUT_SHEET, ("1", "--output")),
            (LAYOUT_SHEET, ("1", "2")),
            (LAYOUT_SHEET, ("--sample", "1")),
            (LAYOUT_SHEET, ()),
            (LAYOUT_SHEET, ("--help", "--bogus")),
            (LAYOUT_SHEET, ("",)),
            (LAYOUT_SHEET, ("9" * 5000,)),
            (LAYOUT_SHEET, ("1\n2",)),
            (LAYOUT_SHEET, (absolute,)),
            (LAYOUT_SHEET, ("--output", "")),
            (LAYOUT_SHEET, ("--output", "bad\nname")),
            (WIRING_CHECK, ("--bogus",)),
            (WIRING_CHECK, ("--help", "--bogus")),
            (WIRING_CHECK, ("a", "b")),
            (WIRING_CHECK, ("bad\narg",)),
            (WIRING_CHECK, ("",)),
        )
        for script, args in cases:
            with self.subTest(script=script.name, args=args):
                result = self.run_script(script, root, *args)
                self.assert_plain_one_line(result, root)
                self.assertNotEqual(result.stdout.strip(), "")
        for script in (PANEL_SPEC, LAYOUT_SHEET, WIRING_CHECK):
            for help_arg in ("--help", "-h"):
                with self.subTest(script=script.name, help=help_arg):
                    result = self.run_script(script, root, help_arg)
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    self.assertIn("usage", result.stdout.lower())
                    self.assertEqual(result.stderr, "")

    def test_layout_refuses_output_outside_repo_and_short_write(self):
        root = self.make_temp()
        outside = self.make_temp()
        self.make_script(root)
        escape = outside / "escape.html"
        result = self.run_script(
            LAYOUT_SHEET, root, "--sample", "--output", str(escape)
        )
        self.assert_plain_one_line(result, root)
        self.assertFalse(escape.exists())

        old = outside / "old.html"
        old.write_text("OLD", encoding="utf-8")
        result = self.run_script(
            LAYOUT_SHEET, root, "--sample", "--output", str(old)
        )
        self.assert_plain_one_line(result, root)
        self.assertEqual(old.read_text(encoding="utf-8"), "OLD")

        # A rejected input must not replace or truncate an existing sheet.
        existing = root / "build" / "layout-issue-01.html"
        existing.parent.mkdir()
        existing.write_text("OLD", encoding="utf-8")
        bad = self.make_script(
            root,
            "# Issue 01: T\n\n## Page 1\n" + "### Panel 1\n- Caption: x\n" * 30,
        )
        result = self.run_script(
            LAYOUT_SHEET, root, "1", "--output", str(existing)
        )
        self.assert_plain_one_line(result, root)
        self.assertEqual(existing.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(
            sorted(p.name for p in existing.parent.iterdir()), [existing.name]
        )
        self.assertTrue(bad.is_file())

    def test_write_output_is_atomic_on_replace_failure(self):
        code = r"""
import os
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import layout_sheet
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    out = root / "out.html"
    out.write_text("OLD", encoding="utf-8")
    original = os.replace
    def boom(src, dst):
        raise OSError(28, "No space left on device")
    os.replace = boom
    try:
        try:
            layout_sheet.write_output(out, "NEW")
        except OSError:
            pass
        else:
            raise AssertionError("write_output did not raise")
    finally:
        os.replace = original
    assert out.read_text(encoding="utf-8") == "OLD", out.read_text()
    assert sorted(p.name for p in root.iterdir()) == ["out.html"], list(root.iterdir())
print("ATOMIC_OK")
"""
        root = self.make_temp()
        result = subprocess.run(
            [sys.executable, "-B", "-c", code, str(REPO / "scripts")],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ATOMIC_OK", result.stdout)


class TestWiringHardening(BaseCase):
    def make_repo(self):
        root = self.make_temp()
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / "scripts").mkdir()
        (root / "tests").mkdir()
        (root / ".github" / "workflows" / "ci.yml").write_text(
            "name: ci\n"
            "jobs:\n"
            "  checks:\n"
            "    steps:\n"
            "      - run: python scripts/check_a.py\n"
            "      - run: python -m unittest discover -s tests -v\n",
            encoding="utf-8",
        )
        (root / "scripts" / "check_a.py").write_text(
            "print('OK')\n", encoding="utf-8"
        )
        (root / "scripts" / "new_issue.py").write_text(
            "print('tool')\n", encoding="utf-8"
        )
        (root / "tests" / "test_ok.py").write_text("# test\n", encoding="utf-8")
        return root

    def test_bad_python_workflow_and_test_inputs_fail_plainly(self):
        cases = (
            ("script-invalid-utf8", "scripts/check_a.py", b"\xff\xfe\n"),
            ("test-invalid-utf8", "tests/test_ok.py", b"\xff\xfe\n"),
            ("script-syntax", "scripts/check_a.py", b"def broken(:\n"),
            ("test-syntax", "tests/test_ok.py", b"def broken(:\n"),
            (
                "workflow-invalid-utf8",
                ".github/workflows/bad.yml",
                b"name: bad\n\xff\xfe",
            ),
            ("workflow-empty-yaml", ".github/workflows/bad.yaml", b""),
        )
        for label, rel, data in cases:
            with self.subTest(case=label):
                root = self.make_repo()
                path = root / rel
                path.write_bytes(data)
                result = self.run_script(WIRING_CHECK, root)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                self.assertNotIn("Traceback", result.stdout + result.stderr)
                self.assertNotIn(str(root), result.stdout + result.stderr)
                self.assertIn(rel, result.stdout)
                lines = result.stdout.strip().splitlines()
                self.assertTrue(all(line.startswith("Error:") for line in lines), lines)

        root = self.make_repo()
        bad_dir = root / "tests" / "test_folder.py"
        bad_dir.mkdir()
        result = self.run_script(WIRING_CHECK, root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertIn("tests/test_folder.py", result.stdout)
        lines = result.stdout.strip().splitlines()
        self.assertTrue(all(line.startswith("Error:") for line in lines), lines)

        root = self.make_repo()
        outside = self.make_temp()
        target = outside / "evil.yaml"
        target.write_text("name: evil\n", encoding="utf-8")
        (root / ".github" / "workflows" / "link.yaml").symlink_to(target)
        result = self.run_script(WIRING_CHECK, root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertIn(".github/workflows/link.yaml", result.stdout)

    def test_output_is_deterministic_across_hash_seeds(self):
        root = self.make_repo()
        (root / "scripts" / "extra_check.py").write_text(
            "print('OK')\n", encoding="utf-8"
        )
        outputs = []
        for seed in ("0", "12345"):
            result = self.run_script(WIRING_CHECK, root, seed=seed)
            outputs.append((result.returncode, result.stdout, result.stderr))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0][0], 1)
        self.assertNotIn("Traceback", outputs[0][1] + outputs[0][2])


class TestRepeatRunsAndPanelAssets(BaseCase):
    def test_repeat_runs_are_identical_across_hash_seeds(self):
        script = (
            "# Issue 01: Fixture\n\nPage count: 2\n\n"
            "## Page 1\n### Panel 1\n- Caption: x\n"
            "### Panel 2\n- Caption: x\n"
            "## Page 2\n### Panel 1\n- Caption: x\n"
        )
        for name, script_path in (("panel", PANEL_SPEC), ("layout", LAYOUT_SHEET)):
            with self.subTest(tool=name):
                root = self.make_temp()
                self.make_script(root, script)
                outputs = []
                for seed in ("0", "12345"):
                    args = ["1"]
                    if name == "layout":
                        args += ["--output", "out.html"]
                    result = self.run_script(
                        script_path, root, *args, seed=seed
                    )
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    sheet = (
                        (root / "out.html").read_bytes()
                        if name == "layout"
                        else b""
                    )
                    outputs.append((result.stdout, result.stderr, sheet))
                self.assertEqual(outputs[0], outputs[1])

    def test_missing_or_bad_panel_art_and_text_are_named_and_others_continue(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        shutil.copytree(
            REPO / "scripts",
            root / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        for name in ("script", "panels", "lettering"):
            (root / name).mkdir()
        script = (
            "# Issue 01: Fixture\n\nStatus: script\nPage count: 1\n"
            "Canon references (character and faction IDs): none\n"
            "Game tie-in (class, ability, level), if any:\n\n"
            "## Page 1\n"
            "### Panel 1\n- Caption: Caption one.\n"
            "### Panel 2\n- Caption: Caption two.\n"
        )
        self.make_script(root, script)
        art = root / "panels" / "issue-01"
        art.mkdir()
        (art / "issue-01_p01_inks.png").write_bytes(b"not an image")
        (root / "lettering" / "issue-01.md").write_text(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            f"- Captions: {'x' * 250}\n",
            encoding="utf-8",
        )
        result = self.run_script(root / "scripts" / "art_check.py", root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertIn("issue-01_p01_inks.png", result.stdout)
        self.assertIn("missing panel image", result.stdout)
        self.assertIn("panel p02", result.stdout)

        result = self.run_script(root / "scripts" / "lettering_check.py", root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertIn("lettering/issue-01.md", result.stdout)
        self.assertIn("panel 1", result.stdout)
        self.assertIn("panel 2", result.stdout)
        self.assertIn("long", result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
