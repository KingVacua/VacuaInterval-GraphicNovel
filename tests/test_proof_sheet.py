"""Tests for scripts/proof_sheet.py, its print hook and the rehearsal break."""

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
SHEET = REPO / "scripts" / "proof_sheet.py"
PRINT_CHECK = REPO / "scripts" / "print_check.py"
CHECK_ALL = REPO / "scripts" / "check_all.py"
WIRING = REPO / "scripts" / "wiring_check.py"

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


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def many_pages_script(page_count):
    parts = [
        "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT",
        "",
        "## Summary",
        "TEST FIXTURE ONLY. Fake test text.",
        "",
    ]
    for number in range(1, page_count + 1):
        parts.extend(
            [
                f"## Page {number}",
                "### Panel 1",
                "- Shape: full width",
                "- Shot / framing: wide close medium - TEST FIXTURE ONLY.",
                "- Action: TEST FIXTURE ONLY fake action.",
                "- Caption: TEST FIXTURE ONLY caption.",
                "- Dialogue (CHARACTER):",
                "- SFX:",
                "- Art notes: TEST FIXTURE ONLY.",
                "",
            ]
        )
    return "\n".join(parts)


class TestProofSheet(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b67-test-")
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
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["TMPDIR"] = str(self.tmpdir)
        env["TEMP"] = str(self.tmpdir)
        env["TMP"] = str(self.tmpdir)
        return env

    def run_script(self, script, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd or self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    @staticmethod
    def lines(text):
        return [line for line in text.splitlines() if line.strip()]

    def sheet_path(self, root=None):
        return (root or self.root) / "build" / "proof" / "issue-01" / "sheet.svg"

    def assert_empty_tmp(self):
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def cleanup_real_sheet(self):
        sheet = self.sheet_path(REPO)
        if sheet.exists():
            sheet.unlink()
        for folder in (
            sheet.parent,
            sheet.parent.parent,
            sheet.parent.parent.parent,
        ):
            try:
                folder.rmdir()
            except OSError:
                pass

    def test_real_repo_empty_state_writes_sheet_and_prints_line(self):
        if os.environ.get("FIRST_ISSUE_E2E_CHILD") == "1":
            self.skipTest("nested end-to-end run has a fixture issue")
        self.addCleanup(self.cleanup_real_sheet)
        result = self.run_script(SHEET, cwd=REPO)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (12 pages, 48 panels, 0 pages not ready)",
        )
        self.assertNotIn("network use is blocked", text)
        self.assertNotIn("Traceback", text)
        sheet = self.sheet_path(REPO)
        self.assertTrue(sheet.is_file(), text)
        content = sheet.read_text(encoding="utf-8")
        self.assertIn('class="proof-sheet"', content)
        self.assertIn("Issue: issue-01", content)
        self.assertIn("Pages: 12", content)
        self.assertIn("Panels: 48", content)
        self.assertIn(
            "ok (12 pages, 48 panels, 0 pages not ready)", content
        )
        self.assertNotIn("No pages yet.", content)
        self.assertEqual(
            sorted(path.name for path in sheet.parent.iterdir()),
            ["sheet.svg"],
        )
        self.assert_empty_tmp()

    def test_clean_issue_writes_sheet_with_summary_labels_and_proofs(self):
        result = self.run_script(SHEET)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(),
            "ok (2 pages, 3 panels, 0 pages not ready)",
        )
        self.assertNotIn("network use is blocked", text)
        self.assertNotIn("Traceback", text)
        sheet = self.sheet_path()
        self.assertTrue(sheet.is_file(), text)
        content = sheet.read_text(encoding="utf-8")
        for needle in (
            "Issue: issue-01",
            "Pages: 2",
            "Panels: 3",
            "ok (2 pages, 3 panels, 0 pages not ready)",
            "Page 1 \u2014 2 panels \u2014 print ok",
            "Page 2 \u2014 1 panel \u2014 print ok",
        ):
            self.assertIn(needle, content)
        self.assertEqual(len(re.findall('class="sheet-page"', content)), 2)
        self.assertEqual(len(re.findall('class="page-proof"', content)), 2)
        self.assertEqual(len(re.findall('class="panel-frame"', content)), 3)
        self.assertLess(content.index("Page 1 \u2014"), content.index("Page 2 \u2014"))
        self.assertEqual(
            sorted(path.name for path in sheet.parent.iterdir()),
            ["sheet.svg"],
        )
        self.assert_empty_tmp()

    def test_pages_follow_reading_order_several_to_a_row(self):
        self.script.write_text(many_pages_script(6), encoding="utf-8")
        result = self.run_script(SHEET)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        content = self.sheet_path().read_text(encoding="utf-8")
        positions = {
            int(match.group(1)): (
                float(match.group(2)),
                float(match.group(3)),
            )
            for match in re.finditer(
                r'<svg class="page-proof" data-page="(\d+)" '
                r'x="([0-9.]+)" y="([0-9.]+)"',
                content,
            )
        }
        self.assertEqual(sorted(positions), [1, 2, 3, 4, 5, 6])
        self.assertLess(positions[1][0], positions[2][0])
        self.assertLess(positions[2][0], positions[3][0])
        self.assertLess(positions[3][0], positions[4][0])
        self.assertEqual(positions[1][0], positions[5][0])
        self.assertEqual(positions[2][0], positions[6][0])
        self.assertGreater(positions[5][1], positions[1][1])
        self.assertEqual(positions[5][1], positions[6][1])
        label_indexes = [
            content.index(f"Page {number} \u2014 1 panel \u2014 print ok")
            for number in range(1, 7)
        ]
        self.assertEqual(label_indexes, sorted(label_indexes))
        self.assert_empty_tmp()

    def test_refuses_unknown_issue(self):
        result = self.run_script(SHEET, "--issue", "99")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            self.lines(result.stdout),
            ["Error: unknown issue '99': script/issue-99 is not found"],
        )
        self.assertFalse(
            (self.root / "build" / "proof" / "issue-99" / "sheet.svg").exists()
        )
        self.assert_empty_tmp()

    def test_refuses_no_script_for_issue(self):
        self.script.unlink()
        result = self.run_script(SHEET)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            self.lines(result.stdout),
            ["Error: script/issue-01/script.md: no script for the issue"],
        )
        self.assertFalse(self.sheet_path().exists())
        self.assert_empty_tmp()

    def test_refuses_page_with_no_size_and_names_page(self):
        self.script.write_text(
            CLEAN_SCRIPT.replace("- Shape: half width", "- Shape: no size", 1),
            encoding="utf-8",
        )
        result = self.run_script(SHEET)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            self.lines(result.stdout),
            [
                "Error: script/issue-01/script.md: Page 1 Panel 2 has no "
                "size: shape 'no size' is not in spec/panel_rules.json."
            ],
        )
        self.assertFalse(self.sheet_path().exists())
        self.assert_empty_tmp()

    def test_refuses_page_count_over_sheet_limit_and_names_page(self):
        module = load_module("proof_sheet_under_test", SHEET)
        limit = module.MAX_SHEET_PAGES
        self.script.write_text(
            many_pages_script(limit + 1), encoding="utf-8"
        )
        result = self.run_script(SHEET)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            self.lines(result.stdout),
            [
                f"Error: script/issue-01/script.md: Page {limit + 1} is "
                f"over the sheet page count (max {limit})."
            ],
        )
        self.assertFalse(self.sheet_path().exists())
        self.assert_empty_tmp()

    def test_refuses_build_folder_it_cannot_write(self):
        folder = self.root / "build" / "proof" / "issue-01"
        folder.mkdir(parents=True)
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        result = self.run_script(SHEET)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            self.lines(result.stdout),
            [
                "Error: build/proof/issue-01: cannot write sheet: "
                "permission denied"
            ],
        )
        self.assertFalse(self.sheet_path().exists())
        self.assert_empty_tmp()

    def test_print_check_calls_proof_sheet_and_gate_stays_15(self):
        self.script.write_text(many_pages_script(4), encoding="utf-8")
        write_support(self.root, "issue-01", many_pages_script(4))
        result = self.run_script(PRINT_CHECK, "--rules-only")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertIn(
            "ok (4 pages, 4 panels, 0 pages not ready)", result.stdout
        )
        self.assertIn(
            "OK: print rules passed (no page images checked)", result.stdout
        )
        self.assertTrue(self.sheet_path().is_file(), text)
        self.assertNotIn("network use is blocked", text)
        check_all = load_module("proof_sheet_check_all", CHECK_ALL)
        old = os.getcwd()
        try:
            os.chdir(REPO)
            checks = check_all.build_checks()
            extras = [
                command
                for commands in check_all.EXTRA_RULES.values()
                for command in commands
            ]
        finally:
            os.chdir(old)
        self.assertEqual(len(checks), 15)
        flat = [
            " ".join(command)
            for command in [command for _name, command in checks] + extras
        ]
        self.assertFalse(
            any("proof_sheet.py" in command for command in flat), flat
        )
        wiring = load_module("proof_sheet_wiring", WIRING)
        self.assertIn("proof_sheet.py", wiring.NON_CHECK_SCRIPTS)
        self.assert_empty_tmp()

    def test_help_and_bad_arguments_are_plain(self):
        help_result = self.run_script(SHEET, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertEqual(help_result.stderr, "")
        self.assertIn(
            "Usage: python scripts/proof_sheet.py", help_result.stdout
        )
        for args in (("--bogus",), ("--issue",), ("extra",)):
            with self.subTest(args=args):
                result = self.run_script(SHEET, *args)
                text = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, text)
                self.assertEqual(result.stderr, "", text)
                lines = self.lines(result.stdout)
                self.assertEqual(len(lines), 1, text)
                self.assertTrue(lines[0].startswith("Error: "), text)
                self.assertNotIn("Traceback", text)
        self.assert_empty_tmp()


if __name__ == "__main__":
    unittest.main()
