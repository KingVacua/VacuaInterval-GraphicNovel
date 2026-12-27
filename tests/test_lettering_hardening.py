"""Adversarial tests for the lettering fit pass and shared safe writer."""

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PREFLIGHT = REPO / "scripts" / "preflight.py"
SCRIPT = REPO / "scripts" / "lettering_fit.py"

GUARD_SOURCE = """\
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
"""

import socket  # noqa: E402

spec = importlib.util.spec_from_file_location("lettering_fit_hardening", SCRIPT)
lettering_fit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lettering_fit)

PANEL_RULES = json.loads(
    (REPO / "spec" / "panel_rules.json").read_text(encoding="utf-8")
)
FIT_RULES = lettering_fit.load_fit_rules(REPO)
BOX = {"x": 3.175, "y": 3.175, "w": 155.0, "h": 60.0}
CONTEXT = "issue-01 page 1 panel 1 (panel p01)"
GOOD_RULES = json.loads(
    (REPO / "spec" / "lettering_fit.json").read_text(encoding="utf-8")
)


def entries(text, label="Captions"):
    return [{"label": label, "text": text}]


def make_script(pages=(1,)):
    lines = [
        "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT",
        "",
        "Status: script",
        f"Page count: {len(pages)}",
        "Canon references (character and faction IDs): none",
        "Game tie-in (class, ability, level), if any:",
        "",
        "## Summary",
        "TEST FIXTURE ONLY ZZZ_STORY_TOKEN.",
        "",
    ]
    for page_number, count in enumerate(pages, start=1):
        lines.extend([f"## Page {page_number}", ""])
        for panel_number in range(1, count + 1):
            lines.extend(
                [
                    f"### Panel {panel_number}",
                    "- Shot / framing: TEST FIXTURE ONLY fake shot.",
                    "- Action: TEST FIXTURE ONLY fake action.",
                    "",
                ]
            )
    lines.extend(
        [
            "## Continuity checks",
            "- [ ] TEST FIXTURE ONLY.",
            "",
        ]
    )
    return "\n".join(lines)


def good_lettering():
    return (
        "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
        "- Captions: TEST FIXTURE ONLY short caption.\n"
    )


class LetteringHardeningCase(unittest.TestCase):
    def setUp(self):
        self._orig_getaddrinfo = socket.getaddrinfo
        self._orig_create_connection = socket.create_connection

        def _blocked(*args, **kwargs):
            raise OSError("network use is blocked")

        socket.getaddrinfo = _blocked
        socket.create_connection = _blocked
        self.addCleanup(
            setattr, socket, "getaddrinfo", self._orig_getaddrinfo
        )
        self.addCleanup(
            setattr, socket, "create_connection", self._orig_create_connection
        )
        self.assert_socket_blocked()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.root = self.base / "repo"
        self.make_repo()

    def assert_socket_blocked(self):
        with self.assertRaises(OSError) as caught:
            socket.getaddrinfo("example.invalid", 80)
        self.assertIn("network use is blocked", str(caught.exception))

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + os.pathsep + existing
            if existing
            else str(self.guard)
        )
        return env

    def run_tool(self, script=SCRIPT):
        return subprocess.run(
            [sys.executable, str(script)],
            cwd=self.root,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )

    def make_repo(self):
        for folder in ("script/issue-01", "spec", "lettering"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        for name in (
            "panel_rules.json",
            "print_rules.json",
            "lettering_fit.json",
        ):
            (self.root / "spec" / name).write_bytes(
                (REPO / "spec" / name).read_bytes()
            )
        (self.root / "script" / "issue-01" / "script.md").write_text(
            make_script(), encoding="utf-8"
        )
        (self.root / "lettering" / "issue-01.md").write_text(
            good_lettering(), encoding="utf-8"
        )
        review = self.root / "docs" / "art-review"
        review.mkdir(parents=True, exist_ok=True)
        review.joinpath("missing-panels.md").write_text(
            "| Issue | Page | Panel id | Required size | Status |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| issue-01 | 1 | p01 | 1632 x 1224 | present |\n",
            encoding="utf-8",
        )

    def write_rules(self, data):
        path = self.root / "spec" / "lettering_fit.json"
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data), encoding="utf-8")

    def assert_plain_error(self, result, needle):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        lines = [line for line in result.stdout.splitlines() if line]
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), lines[0])
        self.assertIn(needle, lines[0])
        self.assertNotIn("Traceback", result.stdout)


class TestSpecFileAttacks(LetteringHardeningCase):
    def test_spec_missing_empty_and_invalid_json(self):
        path = self.root / "spec" / "lettering_fit.json"
        cases = [
            (None, "spec/lettering_fit.json is not found"),
            ("", "spec/lettering_fit.json: file is empty"),
            ("{bad json", "spec/lettering_fit.json: invalid JSON:"),
            ("[]", "spec/lettering_fit.json: must be a JSON object (got [])"),
        ]
        for content, needle in cases:
            with self.subTest(content=content):
                if content is None:
                    if path.exists():
                        path.unlink()
                else:
                    path.write_text(content, encoding="utf-8")
                result = self.run_tool()
                self.assert_plain_error(result, needle)

    def test_spec_wrong_types_and_values(self):
        cases = [
            ([], "allowed_font_sizes_pt must be a non-empty list"),
            (["12", 9], "allowed_font_sizes_pt value \"12\""),
            ([True, 9], "allowed_font_sizes_pt value true"),
            ([0, 9], "allowed_font_sizes_pt value 0 must be a positive number"),
            ([-5, 9], "allowed_font_sizes_pt value -5 must be a positive number"),
            ([100000, 9], "allowed_font_sizes_pt value 100000 is too large"),
            ("12", "minimum_font_size_pt must be a positive number"),
            (True, "minimum_font_size_pt must be a positive number"),
        ]
        for value, needle in cases:
            with self.subTest(value=value):
                data = dict(GOOD_RULES)
                data["allowed_font_sizes_pt"] = [12, 11, 10, 9]
                data["minimum_font_size_pt"] = 9
                data["step_pt"] = 1
                if needle.startswith("allowed_font_sizes"):
                    data["allowed_font_sizes_pt"] = value
                elif needle.startswith("minimum_font_size"):
                    data["minimum_font_size_pt"] = value
                self.write_rules(data)
                result = self.run_tool()
                self.assert_plain_error(result, needle)

    def test_spec_minimum_order_duplicate_and_step(self):
        cases = [
            ({"minimum_font_size_pt": 20}, "minimum_font_size_pt (20) must equal the smallest allowed size (9)"),
            ({"allowed_font_sizes_pt": [9, 12, 10]}, "must be largest first with no duplicates"),
            ({"allowed_font_sizes_pt": [12, 12, 9]}, "must be largest first with no duplicates"),
            ({"step_pt": 0}, "step_pt must be a positive number (got 0)"),
            ({"step_pt": -1}, "step_pt must be a positive number (got -1)"),
            ({"allowed_font_sizes_pt": [12, 9], "step_pt": 2}, "steps must be multiples of step_pt"),
        ]
        for change, needle in cases:
            with self.subTest(change=change):
                data = dict(GOOD_RULES)
                data.update(change)
                self.write_rules(data)
                result = self.run_tool()
                self.assert_plain_error(result, needle)


class TestPanelDataAttacks(LetteringHardeningCase):
    def test_panel_id_repeats_in_lettering_file(self):
        (self.root / "lettering" / "issue-01.md").write_text(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            "- Captions: TEST FIXTURE ONLY first.\n\n"
            "### Panel 1\n- Captions: TEST FIXTURE ONLY second.\n",
            encoding="utf-8",
        )
        result = self.run_tool(PREFLIGHT)
        self.assert_plain_error(
            result,
            "lettering/issue-01.md: issue-01 page 1 panel 1: "
            "duplicate lettering panel id",
        )

    def test_panel_entry_not_a_dict(self):
        with self.assertRaises(lettering_fit.FitError) as caught:
            lettering_fit.fit_panel(
                ["not a dict"],
                "full width",
                PANEL_RULES,
                FIT_RULES,
                BOX,
                context=CONTEXT,
            )
        line = str(caught.exception)
        self.assertIn(CONTEXT, line)
        self.assertIn("panel entry 1 is not an object (got \"not a dict\")", line)

    def test_text_bad_values_and_very_long_word(self):
        cases = [
            ("", "panel text is empty"),
            ("   \t ", "panel text is empty"),
            ("bad\x07text", "panel text contains control characters"),
            ("bad \ud800 text", "panel text contains a lone surrogate"),
            ("x" * 10001, "panel text is too long (10001 characters; max 10000)"),
            ("x" * 20000, "panel text is too long (20000 characters; max 10000)"),
        ]
        for text, needle in cases:
            with self.subTest(text=repr(text[:20])):
                with self.assertRaises(lettering_fit.FitError) as caught:
                    lettering_fit.fit_panel(
                        entries(text),
                        "full width",
                        PANEL_RULES,
                        FIT_RULES,
                        BOX,
                        context=CONTEXT,
                    )
                line = str(caught.exception)
                self.assertIn(CONTEXT, line)
                self.assertIn(needle, line)
                self.assertNotIn("Traceback", line)

    def test_very_long_and_control_text_refused_by_preflight(self):
        (self.root / "lettering" / "issue-01.md").write_text(
            "# Lettering: issue-01\n\n## Page 1\n### Panel 1\n"
            "- Captions: " + "x" * 10001 + "\n",
            encoding="utf-8",
        )
        result = self.run_tool(PREFLIGHT)
        self.assert_plain_error(
            result,
            "lettering/issue-01.md: issue-01 page 1 panel 1 (panel p01): "
            "panel text is too long (10001 characters; max 10000)",
        )


class TestFilesystemAttacks(LetteringHardeningCase):
    def test_lettering_file_symlink_and_outside(self):
        outside = self.base / "outside.md"
        outside.write_text(good_lettering(), encoding="utf-8")
        target = self.root / "lettering" / "issue-01.md"
        target.unlink()
        target.symlink_to(outside)
        result = self.run_tool(PREFLIGHT)
        self.assert_plain_error(
            result,
            "lettering/issue-01.md: path is a symlink; refusing to read "
            "outside the repo",
        )
        target.unlink()
        target.write_text(good_lettering(), encoding="utf-8")
        lettering_dir = self.root / "lettering"
        for path in list(lettering_dir.iterdir()):
            path.unlink()
        lettering_dir.rmdir()
        lettering_dir.symlink_to(self.base)
        result = self.run_tool(PREFLIGHT)
        self.assert_plain_error(
            result,
            "lettering: folder is a symlink; refusing to read outside the repo",
        )

    def test_unreadable_panel_folder_and_lettering_folder(self):
        panel_dir = self.root / "panels" / "issue-01"
        panel_dir.mkdir(parents=True)
        panel_dir.chmod(0)
        self.addCleanup(lambda: panel_dir.chmod(0o755))
        result = self.run_tool(PREFLIGHT)
        self.assert_plain_error(
            result,
            "panels/issue-01: cannot read folder: permission denied",
        )
        panel_dir.chmod(0o755)
        lettering_dir = self.root / "lettering"
        lettering_dir.chmod(0)
        self.addCleanup(lambda: lettering_dir.chmod(0o755))
        result = self.run_tool(PREFLIGHT)
        self.assert_plain_error(
            result,
            "lettering: cannot read folder: permission denied",
        )

    def test_report_folder_cannot_write_keeps_old_reports(self):
        docs = self.root / "docs"
        old_report = docs / "lettering.md"
        old_data = docs / "lettering.json"
        old_report.write_text("OLD REPORT\n", encoding="utf-8")
        old_data.write_text("OLD DATA\n", encoding="utf-8")
        docs.chmod(0o555)
        self.addCleanup(lambda: docs.chmod(0o755))
        result = self.run_tool(PREFLIGHT)
        self.assert_plain_error(
            result, "cannot write docs/lettering.md: permission denied"
        )
        self.assertEqual(old_report.read_text(encoding="utf-8"), "OLD REPORT\n")
        self.assertEqual(old_data.read_text(encoding="utf-8"), "OLD DATA\n")
        self.assertFalse((docs / ".lettering.md.tmp").exists())
        self.assertFalse((docs / ".lettering.json.tmp").exists())

    def test_failed_halfway_write_leaves_both_old_reports(self):
        docs = self.root / "docs"
        old_report = docs / "lettering.md"
        old_data = docs / "lettering.json"
        old_report.write_text("OLD REPORT\n", encoding="utf-8")
        old_data.write_text("OLD DATA\n", encoding="utf-8")
        (docs / ".lettering.json.tmp").write_text("BLOCK\n", encoding="utf-8")
        result = self.run_tool()
        self.assert_plain_error(
            result,
            "cannot write docs/lettering.json: temp path already exists",
        )
        self.assertEqual(old_report.read_text(encoding="utf-8"), "OLD REPORT\n")
        self.assertEqual(old_data.read_text(encoding="utf-8"), "OLD DATA\n")
        self.assertFalse((docs / ".lettering.md.tmp").exists())


class TestSocketGuard(LetteringHardeningCase):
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
