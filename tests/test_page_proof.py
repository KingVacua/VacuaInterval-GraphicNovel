"""Tests for scripts/page_proof.py, page_proof_check.py and the print hook."""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import write_support  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
PROOF = REPO / "scripts" / "page_proof.py"
PROOF_CHECK = REPO / "scripts" / "page_proof_check.py"
PRINT_CHECK = REPO / "scripts" / "print_check.py"
CHECK_ALL = REPO / "scripts" / "check_all.py"

CLEAN_SCRIPT = """# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 2
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. Fake test text.

## Page 1
### Panel 1
- Shape: full width
- Shot / framing: wide close medium - TEST FIXTURE ONLY.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY caption one.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY.

### Panel 2
- Shape: half width
- Shot / framing: wide close medium - TEST FIXTURE ONLY.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): TEST FIXTURE ONLY dialogue two.
- SFX:
- Art notes: TEST FIXTURE ONLY.

## Page 2
### Panel 1
- Shape: full width
- Shot / framing: wide close medium - TEST FIXTURE ONLY.
- Action: TEST FIXTURE ONLY fake action three.
- Caption: TEST FIXTURE ONLY caption three.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""


class TestPageProof(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b66-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "repo"
        self.root.mkdir()
        shutil.copytree(REPO / "spec", self.root / "spec")
        folder = self.root / "script" / "issue-01"
        folder.mkdir(parents=True)
        self.script = folder / "script.md"
        self.script.write_text(CLEAN_SCRIPT, encoding="utf-8")
        write_support(self.root, "issue-01", CLEAN_SCRIPT)

    def env(self):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run_script(self, script, *args):
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    @staticmethod
    def lines(text):
        return [line for line in text.splitlines() if line.strip()]

    def test_svg_exists_per_page_with_frames_and_safe_boxes(self):
        result = self.run_script(PROOF)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(), "ok (2 pages, 3 panels, 0 gaps)"
        )
        first = self.root / "proofs" / "issue-01" / "page-01.svg"
        second = self.root / "proofs" / "issue-01" / "page-02.svg"
        self.assertTrue(first.is_file(), result.stdout)
        self.assertTrue(second.is_file(), result.stdout)
        first_text = first.read_text(encoding="utf-8")
        second_text = second.read_text(encoding="utf-8")
        for needle in (
            'class="bleed-box"',
            'class="trim-box"',
            'class="safe-margin"',
        ):
            self.assertIn(needle, first_text)
        self.assertIn('class="panel-frame"', first_text)
        self.assertEqual(
            len(re.findall('class="panel-frame"', first_text)), 2
        )
        self.assertEqual(
            len(re.findall('class="panel-frame"', second_text)), 1
        )
        self.assertEqual(
            len(re.findall('class="panel-number"', first_text)), 2
        )
        self.assertIn("Panel 1", first_text)
        self.assertIn("Panel 2", first_text)
        self.assertIn("TEST FIXTURE ONLY caption one.", first_text)
        self.assertIn("TEST FIXTURE ONLY dialogue two.", first_text)
        self.assertIn("TEST FIXTURE ONLY caption three.", second_text)
        self.assertNotIn("Traceback", text)

    def test_bleed_box_is_larger_than_trim_box(self):
        result = self.run_script(PROOF)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        svg = (
            self.root / "proofs" / "issue-01" / "page-01.svg"
        ).read_text(encoding="utf-8")

        def box(name):
            match = re.search(
                rf'class="{name}"[^>]*width="([0-9.]+)" '
                rf'height="([0-9.]+)"',
                svg,
            )
            self.assertIsNotNone(match, svg)
            return float(match.group(1)), float(match.group(2))

        bleed_w, bleed_h = box("bleed-box")
        trim_w, trim_h = box("trim-box")
        self.assertGreater(bleed_w, trim_w)
        self.assertGreater(bleed_h, trim_h)
        # Page is 6.875 x 10.437 in at 100 units per inch.
        self.assertAlmostEqual(bleed_w, 687.5, places=1)
        self.assertAlmostEqual(bleed_h, 1043.7, places=1)
        self.assertAlmostEqual(trim_w, 662.5, places=1)
        self.assertAlmostEqual(trim_h, 1018.7, places=1)
        self.assertLess(trim_w, bleed_w)
        self.assertLess(trim_h, bleed_h)

    def test_refuses_missing_panel_and_names_page_and_panel(self):
        self.script.write_text(
            CLEAN_SCRIPT.replace("### Panel 2", "### Panel 3", 1),
            encoding="utf-8",
        )
        result = self.run_script(PROOF)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.lines(result.stdout),
            [
                "Error: script/issue-01/script.md: page 1 panel 2 is "
                "skipped."
            ],
        )
        self.assertFalse(
            (self.root / "proofs" / "issue-01" / "page-01.svg").exists()
        )

    def test_refuses_missing_page(self):
        self.script.write_text(
            CLEAN_SCRIPT.replace("## Page 2", "## Page 3", 1),
            encoding="utf-8",
        )
        result = self.run_script(PROOF)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.lines(result.stdout),
            [
                "Error: script/issue-01/script.md: page 2 is skipped."
            ],
        )

    def test_refuses_page_with_no_panels_naming_page_and_panel(self):
        broken = CLEAN_SCRIPT.replace(
            "## Page 2\n### Panel 1\n- Shape: full width\n"
            "- Shot / framing: wide close medium - TEST FIXTURE ONLY.\n"
            "- Action: TEST FIXTURE ONLY fake action three.\n"
            "- Caption: TEST FIXTURE ONLY caption three.\n"
            "- Dialogue (CHARACTER):\n- SFX:\n"
            "- Art notes: TEST FIXTURE ONLY.\n",
            "## Page 2\n",
            1,
        )
        self.script.write_text(broken, encoding="utf-8")
        result = self.run_script(PROOF)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.lines(result.stdout),
            [
                "Error: script/issue-01/script.md: Page 2 has no panels; "
                "Panel 1 is missing."
            ],
        )

    def test_refuses_panel_with_no_size_and_names_page_and_panel(self):
        self.script.write_text(
            CLEAN_SCRIPT.replace(
                "- Shape: half width", "- Shape: no size", 1
            ),
            encoding="utf-8",
        )
        result = self.run_script(PROOF)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            self.lines(result.stdout),
            [
                "Error: script/issue-01/script.md: Page 1 Panel 2 has no "
                "size: shape 'no size' is not in spec/panel_rules.json."
            ],
        )

    def test_empty_repo_prints_ok_line(self):
        shutil.rmtree(self.root / "script")
        result = self.run_script(PROOF)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.stdout.strip(), "ok (0 pages, 0 panels, 0 gaps)"
        )
        self.assertFalse((self.root / "proofs").exists())

    def test_page_proof_check_runs_in_temp_folder_and_prints_ok(self):
        result = self.run_script(PROOF_CHECK)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(), "ok (2 pages, 3 panels, 0 gaps)"
        )
        self.assertFalse((self.root / "proofs").exists())

    def test_page_proof_check_refuses_missing_panel_size(self):
        self.script.write_text(
            CLEAN_SCRIPT.replace(
                "- Shape: half width", "- Shape: no size", 1
            ),
            encoding="utf-8",
        )
        result = self.run_script(PROOF_CHECK)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "")
        lines = self.lines(result.stdout)
        self.assertEqual(len(lines), 1, text)
        self.assertEqual(
            lines[0],
            "Error: script/issue-01/script.md: Page 1 Panel 2 has no "
            "size: shape 'no size' is not in spec/panel_rules.json.",
        )
        self.assertNotIn("ok (", result.stdout)

    def test_page_proof_check_detects_missing_proof_frame(self):
        spec = importlib.util.spec_from_file_location(
            "page_proof_check_under_test", PROOF_CHECK
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original = module.run_proof_child

        def fake_child(root, issue, output_dir):
            folder = Path(output_dir)
            (folder / "page-01.svg").write_text(
                '<svg><rect class="panel-frame"/></svg>\n',
                encoding="utf-8",
            )
            (folder / "page-02.svg").write_text(
                '<svg><rect class="panel-frame"/></svg>\n',
                encoding="utf-8",
            )
            return 0, "ok (2 pages, 3 panels, 0 gaps)"

        module.run_proof_child = fake_child
        old_cwd = os.getcwd()
        try:
            os.chdir(self.root)
            pages, panels, gaps, errors = module.check_proofs(Path("."))
        finally:
            os.chdir(old_cwd)
            module.run_proof_child = original
        self.assertEqual(pages, 2)
        self.assertEqual(panels, 3)
        self.assertEqual(gaps, 1)
        self.assertEqual(
            errors,
            [
                "Error: Page 1 proof has 1 frame(s) for 2 panel(s). "
                "Panel 2 is missing."
            ],
        )

    def test_print_check_calls_page_proof_check_and_gate_stays_15(self):
        no_script = self.base / "spec-only"
        no_script.mkdir()
        shutil.copytree(REPO / "spec", no_script / "spec")
        result = subprocess.run(
            [sys.executable, str(PRINT_CHECK), "--rules-only"],
            cwd=no_script,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertIn("ok (0 pages, 0 panels, 0 gaps)", result.stdout)
        self.assertIn(
            "OK: print rules passed (no page images checked)", result.stdout
        )
        spec = importlib.util.spec_from_file_location(
            "page_proof_check_all", CHECK_ALL
        )
        module = importlib.util.module_from_spec(spec)
        old = os.getcwd()
        try:
            os.chdir(REPO)
            spec.loader.exec_module(module)
            checks = module.build_checks()
            extra = module.EXTRA_RULES["panel art"]
        finally:
            os.chdir(old)
        self.assertEqual(len(checks), 15)
        flat = [" ".join(command) for command in extra]
        self.assertEqual(
            sum("print_check.py" in command for command in flat), 1
        )
        self.assertFalse(
            any("page_proof_check.py" in command for command in flat)
        )
        extra_pages = """## Page 3
### Panel 1
- Shape: full width
- Shot / framing: wide close medium - TEST FIXTURE ONLY.
- Action: TEST FIXTURE ONLY fake action four.
- Caption: TEST FIXTURE ONLY caption four.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY.

## Page 4
### Panel 1
- Shape: full width
- Shot / framing: wide close medium - TEST FIXTURE ONLY.
- Action: TEST FIXTURE ONLY fake action five.
- Caption: TEST FIXTURE ONLY caption five.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY.

"""
        self.script.write_text(
            CLEAN_SCRIPT.replace(
                "## Continuity checks", extra_pages + "## Continuity checks", 1
            ),
            encoding="utf-8",
        )
        write_support(
            self.root, "issue-01", self.script.read_text(encoding="utf-8")
        )
        fixture = self.run_script(PRINT_CHECK, "--rules-only")
        fixture_text = fixture.stdout + fixture.stderr
        self.assertEqual(fixture.returncode, 0, fixture_text)
        self.assertIn(
            "ok (4 pages, 5 panels, 0 gaps)", fixture.stdout
        )

    def test_help_and_bad_arguments_are_plain(self):
        for script, usage in (
            (PROOF, "Usage: python scripts/page_proof.py"),
            (PROOF_CHECK, "Usage: python scripts/page_proof_check.py"),
        ):
            with self.subTest(script=script.name):
                result = self.run_script(script, "--help")
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn(usage, result.stdout)
        bad = self.run_script(PROOF, "--bogus")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertEqual(bad.stderr, "")
        self.assertEqual(len(self.lines(bad.stdout)), 1)
        self.assertTrue(bad.stdout.startswith("Error: "))
        self.assertNotIn("Traceback", bad.stdout)
        bad_check = self.run_script(PROOF_CHECK, "--bogus")
        self.assertEqual(
            bad_check.returncode, 1, bad_check.stdout + bad_check.stderr
        )
        self.assertEqual(bad_check.stderr, "")
        self.assertTrue(bad_check.stdout.startswith("Error: "))


if __name__ == "__main__":
    unittest.main()
