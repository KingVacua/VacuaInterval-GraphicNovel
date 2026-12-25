"""Tests for scripts/spread_check.py and its print check hook."""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import write_support  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "spread_check.py"
PRINT_CHECK = REPO / "scripts" / "print_check.py"
WIRING = REPO / "scripts" / "wiring_check.py"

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


def make_page(number, markers="", panels=1):
    parts = [f"## Page {number}"]
    if markers:
        parts.append(markers)
    for panel in range(1, panels + 1):
        parts.extend(
            [
                f"### Panel {panel}",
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


def make_script(pages):
    body = "\n".join(pages)
    return (
        "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT\n\n"
        "Status: script\n"
        f"Page count: {len(pages)}\n"
        "Canon references (character and faction IDs): none\n"
        "Game tie-in (class, ability, level), if any:\n\n"
        "## Summary\n"
        "TEST FIXTURE ONLY.\n\n"
        f"{body}\n\n"
        "## Continuity checks\n"
        "- [ ] Characters match Canon files\n"
    )


class TestSpreadCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b69-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "repo"
        self.root.mkdir()
        shutil.copytree(REPO / "spec", self.root / "spec")
        self.folder = self.root / "script" / "issue-01"
        self.folder.mkdir(parents=True)
        self.script = self.folder / "script.md"
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run_check(self, cwd=None, *args):
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=cwd or self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    @staticmethod
    def lines(result):
        return [line for line in result.stdout.splitlines() if line.strip()]

    def assert_refused(self, result, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 1, text)
        self.assertTrue(lines[0].startswith("Error: "), text)
        self.assertTrue(lines[0].endswith("."), text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        for needle in needles:
            self.assertIn(needle, lines[0])

    def write_script(self, text):
        self.script.write_text(text, encoding="utf-8")

    def test_empty_repo_prints_zero_summary(self):
        shutil.rmtree(self.root / "script")
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(), "ok (0 pages, 0 spreads, 0 filler pages)"
        )
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)

    def test_empty_issue_folder_is_empty_state(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.strip(), "ok (0 pages, 0 spreads, 0 filler pages)"
        )

    def test_clean_four_page_script_prints_one_summary_line(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2, "- Spread: A"),
                    make_page(3, "- Spread: A"),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(
            result.stdout.strip(), "ok (4 pages, 1 spreads, 0 filler pages)"
        )

    def test_named_filler_page_is_counted(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2),
                    make_page(3, "filler", panels=0),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.strip(), "ok (4 pages, 1 spreads, 1 filler pages)"
        )

    def test_two_page_script_reports_exact_shortfall(self):
        self.write_script(make_script([make_page(1), make_page(2)]))
        result = self.run_check()
        self.assert_refused(
            result,
            "script/issue-01/script.md",
            "issue-01",
            "need 2 filler pages",
        )

    def test_odd_page_count_reports_shortfall(self):
        self.write_script(
            make_script([make_page(1), make_page(2), make_page(3)])
        )
        result = self.run_check()
        self.assert_refused(result, "need 1 filler page")

    def test_chapter_on_left_page_is_refused(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2, "- Chapter: Chapter 1: The Start"),
                    make_page(3),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assert_refused(
            result,
            "script/issue-01/script.md",
            "issue-01",
            "Page 2",
            "left page",
            "- Chapter: Chapter 1: The Start",
        )

    def test_chapter_on_right_page_passes(self):
        self.write_script(
            make_script(
                [
                    make_page(1, "- Chapter: Chapter 1: The Start"),
                    make_page(2),
                    make_page(3),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_mismatched_spread_tag_names_both_pages(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2, "- Spread: A"),
                    make_page(3, "- Spread: B"),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assert_refused(
            result,
            "issue-01",
            "Pages 2 and 3",
            "spread tag",
            "Page 2 has 'A'",
            "Page 3 has 'B'",
        )

    def test_missing_facing_spread_tag_names_both_pages(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2, "- Spread: A"),
                    make_page(3),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assert_refused(result, "Pages 2 and 3", "no spread tag")

    def test_right_spread_tag_without_left_tag_names_both_pages(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2),
                    make_page(3, "- Spread: A"),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assert_refused(
            result,
            "issue-01",
            "Pages 2 and 3",
            "spread tag",
            "Page 2 has no spread tag",
            "Page 3 has 'A'",
        )

    def test_unnamed_filler_page_is_refused(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2),
                    make_page(3, markers="", panels=0),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assert_refused(
            result,
            "script/issue-01/script.md",
            "issue-01",
            "Page 3",
            "'filler'",
        )

    def test_silent_section_separator_is_refused(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2, "---"),
                    make_page(3),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assert_refused(
            result,
            "script/issue-01/script.md",
            "issue-01",
            "Page 2",
            "silent section break",
        )

    def test_named_section_break_passes(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2, "- Section break: Act Two", panels=0),
                    make_page(3),
                    make_page(4),
                ]
            )
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_page_out_of_reading_order_names_issue_and_two_pages(self):
        self.write_script(
            make_script(
                [make_page(1), make_page(3), make_page(4), make_page(5)]
            )
        )
        result = self.run_check()
        self.assert_refused(
            result,
            "issue-01",
            "page 3",
            "page 2",
        )

    def test_oversized_script_is_refused_before_reading(self):
        module = load_module("spread_check_limits", CHECK)
        limit = module.panel_spec.MAX_TEXT_BYTES
        with self.script.open("wb") as handle:
            handle.seek(limit)
            handle.write(b"x")
        result = self.run_check()
        self.assert_refused(
            result,
            "script/issue-01/script.md",
            "file is too large",
        )

    def test_symlinked_script_is_refused(self):
        outside = self.base / "outside.md"
        outside.write_text(make_script([make_page(1)]), encoding="utf-8")
        self.script.symlink_to(outside)
        result = self.run_check()
        self.assert_refused(result, "script/issue-01/script.md", "symlink")

    def test_symlinked_issue_folder_is_refused(self):
        outside = self.base / "outside-issue"
        outside.mkdir()
        (outside / "script.md").write_text(
            make_script([make_page(1)]), encoding="utf-8"
        )
        shutil.rmtree(self.folder)
        self.folder.symlink_to(outside, target_is_directory=True)
        result = self.run_check()
        self.assert_refused(result, "script/issue-01", "symlink")

    def test_path_outside_repo_is_refused(self):
        outside = self.base / "outside.md"
        outside.write_text(make_script([make_page(1)]), encoding="utf-8")
        module = load_module("spread_check_paths", CHECK)
        _text, error = module.read_script_text(
            self.root, Path("..") / "outside.md"
        )
        self.assertIsNotNone(error)
        self.assertIn("path is outside the repo", error)

    def test_cli_outside_path_argument_is_refused(self):
        result = self.run_check(None, "../outside.md")
        self.assert_refused(result, "../outside.md", "path is outside the repository")

    def test_print_check_calls_spread_check_and_gate_stays_15(self):
        self.write_script(
            make_script(
                [
                    make_page(1),
                    make_page(2),
                    make_page(3),
                    make_page(4),
                ]
            )
        )
        write_support(
            self.root, "issue-01", self.script.read_text(encoding="utf-8")
        )
        result = subprocess.run(
            [sys.executable, str(PRINT_CHECK), "--rules-only"],
            cwd=self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertIn("ok (4 pages, 1 spreads, 0 filler pages)", result.stdout)
        self.assertIn(
            "OK: print rules passed (no page images checked)", result.stdout
        )
        wiring = load_module("spread_check_wiring", WIRING)
        self.assertIn("spread_check.py", wiring.NON_CHECK_SCRIPTS)

    def test_print_check_refuses_bad_page_count(self):
        self.write_script(make_script([make_page(1), make_page(2)]))
        result = subprocess.run(
            [sys.executable, str(PRINT_CHECK), "--rules-only"],
            cwd=self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertIn("need 2 filler pages", result.stdout)
        self.assertNotIn("OK: print rules passed", result.stdout)

    def test_help_and_bad_arguments_are_plain(self):
        help_result = self.run_check(None, "--help")
        self.assertEqual(help_result.returncode, 0, help_result.stdout)
        self.assertIn("Usage: python scripts/spread_check.py", help_result.stdout)
        bad = self.run_check(None, "--bogus")
        self.assert_refused(bad, "unexpected argument")

    def test_socket_guard_blocks_a_real_socket_attempt(self):
        code = (
            "import socket\n"
            "try:\n"
            "    socket.getaddrinfo('example.invalid', 80)\n"
            "except OSError as exc:\n"
            "    print(exc)\n"
            "    raise SystemExit(7)\n"
            "raise SystemExit(0)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertIn("network use is blocked", result.stdout)


if __name__ == "__main__":
    unittest.main()
