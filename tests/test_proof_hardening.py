"""Hardening tests for scripts/page_proof.py and scripts/proof_sheet.py."""

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
PROOF = REPO / "scripts" / "page_proof.py"
PROOF_CHECK = REPO / "scripts" / "page_proof_check.py"
SHEET = REPO / "scripts" / "proof_sheet.py"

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
- Shot / framing: TEST FIXTURE ONLY.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY caption one.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY.

### Panel 2
- Shape: half width
- Shot / framing: TEST FIXTURE ONLY.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): TEST FIXTURE ONLY dialogue two.
- SFX:
- Art notes: TEST FIXTURE ONLY.

## Page 2
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY.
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
                "- Shot / framing: TEST FIXTURE ONLY.",
                "- Action: TEST FIXTURE ONLY fake action.",
                "- Caption: TEST FIXTURE ONLY caption.",
                "- Dialogue (CHARACTER):",
                "- SFX:",
                "- Art notes: TEST FIXTURE ONLY.",
                "",
            ]
        )
    return "\n".join(parts)


class TestProofHardening(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b68-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()
        self.reset()

    def reset(self):
        if self.root.exists() if hasattr(self, "root") else False:
            shutil.rmtree(self.root)
        self.root = self.base / "repo"
        self.root.mkdir()
        shutil.copytree(REPO / "spec", self.root / "spec")
        folder = self.root / "script" / "issue-01"
        folder.mkdir(parents=True)
        self.script = folder / "script.md"
        self.script.write_text(CLEAN_SCRIPT, encoding="utf-8")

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

    def assert_refused(self, result, expected):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(self.lines(result.stdout), [expected], text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assertNotIn(str(self.base), text)
        self.assertNotIn("FixtureUser", text)
        self.assert_tmp_empty()

    def assert_ok(self, result, expected):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        self.assertEqual(result.stdout.strip(), expected, text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("network use is blocked", text)
        self.assert_tmp_empty()

    def assert_tmp_empty(self):
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def run_inprocess(self, module, argv):
        out = io.StringIO()
        err = io.StringIO()
        old = os.getcwd()
        try:
            os.chdir(self.root)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(
                err
            ):
                code = module.main(argv)
        finally:
            os.chdir(old)
        return code, out.getvalue(), err.getvalue()

    def test_output_path_outside_repo_is_refused_and_inside_passes(self):
        outside = self.base / "home" / "FixtureUser" / "out"
        result = self.run_script(PROOF, "--output", str(outside))
        self.assert_refused(
            result, "Error: output path is outside the repository"
        )
        self.assertFalse(outside.exists())
        self.assertFalse((self.base / "home").exists())

        result = self.run_script(PROOF, "--output", "../escape")
        self.assert_refused(
            result, "Error: output path is outside the repository"
        )
        self.assertFalse((self.base / "escape").exists())

        result = self.run_script(PROOF, "--output", "custom/out")
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")
        output = self.root / "custom" / "out"
        self.assertEqual(
            sorted(path.name for path in output.iterdir()),
            ["page-01.svg", "page-02.svg"],
        )
        self.assertFalse((self.root / "proofs").exists())

    def test_symlinked_proofs_folder_is_refused_and_real_folder_passes(self):
        outside = self.base / "outside"
        outside.mkdir()
        (self.root / "proofs").symlink_to(outside, target_is_directory=True)
        result = self.run_script(PROOF)
        self.assert_refused(
            result,
            "Error: proofs/issue-01: path is a symlink; refusing to write "
            "through it",
        )
        self.assertEqual(list(outside.iterdir()), [])

        (self.root / "proofs").unlink()
        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")
        output = self.root / "proofs" / "issue-01"
        self.assertEqual(
            sorted(path.name for path in output.iterdir()),
            ["page-01.svg", "page-02.svg"],
        )
        self.assertTrue((output / "page-01.svg").read_text("utf-8").startswith("<?xml"))

    def test_symlinked_proof_file_is_refused_and_old_proofs_stay_whole(self):
        output = self.root / "proofs" / "issue-01"
        output.mkdir(parents=True)
        old = output / "page-01.svg"
        old.write_text("OLD", encoding="utf-8")
        outside = self.base / "outside.txt"
        outside.write_text("KEEP", encoding="utf-8")
        link = output / "page-02.svg"
        link.symlink_to(outside)

        result = self.run_script(PROOF)
        self.assert_refused(
            result,
            "Error: proofs/issue-01/page-02.svg: path is a symlink; "
            "refusing to write through it",
        )
        self.assertEqual(old.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(outside.read_text(encoding="utf-8"), "KEEP")
        self.assertEqual(
            sorted(path.name for path in output.iterdir()),
            ["page-01.svg", "page-02.svg"],
        )

        link.unlink()
        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")
        self.assertEqual(
            sorted(path.name for path in output.iterdir()),
            ["page-01.svg", "page-02.svg"],
        )
        self.assertTrue(
            old.read_text(encoding="utf-8").startswith("<?xml")
        )
        self.assertEqual(outside.read_text(encoding="utf-8"), "KEEP")

        old.write_text("OLD", encoding="utf-8")
        wrong = output / "page-02.svg"
        wrong.unlink()
        wrong.mkdir()
        result = self.run_script(PROOF)
        self.assert_refused(
            result,
            "Error: proofs/issue-01/page-02.svg: not a regular file",
        )
        self.assertEqual(old.read_text(encoding="utf-8"), "OLD")
        wrong.rmdir()
        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")

    def test_unwritable_proofs_folder_and_readonly_proof_are_refused(self):
        output = self.root / "proofs" / "issue-01"
        output.mkdir(parents=True)
        output.chmod(0o555)
        self.addCleanup(
            lambda: output.chmod(0o755) if output.exists() else None
        )
        result = self.run_script(PROOF)
        self.assert_refused(
            result,
            "Error: proofs/issue-01: cannot write proof: permission denied",
        )
        output.chmod(0o755)

        old = output / "page-01.svg"
        old.write_text("OLD", encoding="utf-8")
        old.chmod(0o444)
        self.addCleanup(lambda: old.chmod(0o644) if old.exists() else None)
        result = self.run_script(PROOF)
        self.assert_refused(
            result,
            "Error: proofs/issue-01/page-01.svg: cannot replace: "
            "permission denied",
        )
        self.assertEqual(old.read_text(encoding="utf-8"), "OLD")
        old.chmod(0o644)

        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")
        self.assertTrue(old.read_text(encoding="utf-8").startswith("<?xml"))

        shutil.rmtree(self.root / "proofs")
        parent = self.root / "proofs"
        parent.mkdir()
        parent.chmod(0o555)
        self.addCleanup(
            lambda: parent.chmod(0o755) if parent.exists() else None
        )
        result = self.run_script(PROOF)
        self.assert_refused(
            result,
            "Error: proofs: cannot write proof: permission denied",
        )
        parent.chmod(0o755)

    def test_symlinked_script_inputs_are_refused(self):
        outside = self.base / "outside"
        outside.mkdir()
        outside_script = outside / "script.md"
        outside_script.write_text(CLEAN_SCRIPT, encoding="utf-8")

        real_script_dir = self.base / "real-script"
        shutil.move(str(self.root / "script"), str(real_script_dir))
        (self.root / "script").symlink_to(
            real_script_dir, target_is_directory=True
        )
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/: path is a symlink; refusing to read "
                "outside the repo",
            )
        (self.root / "script").unlink()
        shutil.move(str(real_script_dir), str(self.root / "script"))
        self.assertEqual(
            (self.root / "script" / "issue-01" / "script.md").read_text(
                encoding="utf-8"
            ),
            CLEAN_SCRIPT,
        )

        folder = self.root / "script" / "issue-01"
        shutil.rmtree(folder)
        outside_issue = self.base / "outside-issue"
        outside_issue.mkdir()
        (outside_issue / "script.md").write_text(
            CLEAN_SCRIPT, encoding="utf-8"
        )
        folder.symlink_to(outside_issue, target_is_directory=True)
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01: path is a symlink; refusing to "
                "read outside the repo",
            )
        folder.unlink()

        folder.mkdir()
        link = folder / "script.md"
        link.symlink_to(outside_script)
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01/script.md: path is a symlink; "
                "refusing to read outside the repo",
            )
        link.unlink()
        self.script = folder / "script.md"
        self.script.write_text(CLEAN_SCRIPT, encoding="utf-8")
        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")

    def test_unreadable_script_folders_are_refused_plainly(self):
        script_dir = self.root / "script"
        script_dir.chmod(0o000)
        self.addCleanup(
            lambda: script_dir.chmod(0o755) if script_dir.exists() else None
        )
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/: cannot read folder: permission denied",
            )
        script_dir.chmod(0o755)

        folder = script_dir / "issue-01"
        folder.chmod(0o000)
        self.addCleanup(
            lambda: folder.chmod(0o755) if folder.exists() else None
        )
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01: cannot read folder: permission "
                "denied",
            )
        folder.chmod(0o755)
        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")

        self.script.chmod(0o000)
        self.addCleanup(
            lambda: self.script.chmod(0o644) if self.script.exists() else None
        )
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01/script.md: cannot read: permission "
                "denied",
            )
        self.script.chmod(0o644)

    def test_missing_script_folder_keeps_the_empty_state(self):
        shutil.rmtree(self.root / "script")
        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (0 pages, 0 panels, 0 gaps)")
        self.assertFalse((self.root / "proofs").exists())

        result = self.run_script(SHEET)
        self.assert_ok(result, "ok (0 pages, 0 panels, 0 pages not ready)")
        sheet = self.root / "build" / "proof" / "issue-01" / "sheet.svg"
        self.assertTrue(sheet.is_file())
        self.assertIn("No pages yet.", sheet.read_text(encoding="utf-8"))

        self.reset()
        self.script.unlink()
        (self.script.parent / "notes.txt").write_text(
            "TEST FIXTURE ONLY.", encoding="utf-8"
        )
        result = self.run_script(PROOF)
        self.assert_refused(
            result,
            "Error: script/issue-01/script.md: script.md is missing",
        )
        result = self.run_script(SHEET)
        self.assert_refused(
            result,
            "Error: script/issue-01/script.md: no script for the issue",
        )

    def test_invalid_and_oversized_scripts_are_refused(self):
        self.script.write_bytes(b"a" * (8 * 1024 * 1024 + 1))
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01/script.md: file is too large "
                "(8388609 bytes)",
            )
        self.reset()

        self.script.write_text(
            "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT\n\n"
            + ("X" * 200000)
            + "\n",
            encoding="utf-8",
        )
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01/script.md: line 3: line is too "
                "long (200000 characters; max 100000)",
            )
        self.reset()

        self.script.write_text("hello\n", encoding="utf-8")
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01/script.md: line 1: Title field is "
                "missing: expected '# Issue NN: Title'",
            )
        self.reset()

        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")
        result = self.run_script(SHEET)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 pages not ready)")

    def test_page_count_over_limits_is_refused(self):
        self.script.write_text(many_pages_script(33), encoding="utf-8")
        result = self.run_script(SHEET)
        self.assert_refused(
            result,
            "Error: script/issue-01/script.md: Page 33 is over the sheet "
            "page count (max 32).",
        )
        self.assertFalse((self.root / "build").exists())

        self.reset()
        text = many_pages_script(120)
        self.script.write_text(text, encoding="utf-8")
        line_no = next(
            index
            for index, line in enumerate(text.splitlines(), start=1)
            if line == "## Page 101"
        )
        for tool in (PROOF, SHEET):
            result = self.run_script(tool)
            self.assert_refused(
                result,
                "Error: script/issue-01/script.md: line "
                f"{line_no}: script has too many pages (max 100)",
            )
        self.assertFalse((self.root / "proofs").exists())

        self.reset()
        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")

    def test_symlinked_build_folder_and_readonly_sheet_are_refused(self):
        outside = self.base / "outside"
        outside.mkdir()
        (self.root / "build").symlink_to(outside, target_is_directory=True)
        result = self.run_script(SHEET)
        self.assert_refused(
            result,
            "Error: build/proof/issue-01: path is a symlink; refusing to "
            "write through it",
        )
        self.assertEqual(list(outside.iterdir()), [])
        (self.root / "build").unlink()

        result = self.run_script(SHEET)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 pages not ready)")
        sheet = self.root / "build" / "proof" / "issue-01" / "sheet.svg"
        self.assertTrue(sheet.is_file())

        outside_sheet = self.base / "outside-sheet.svg"
        outside_sheet.write_text("KEEP", encoding="utf-8")
        sheet.unlink()
        sheet.symlink_to(outside_sheet)
        result = self.run_script(SHEET)
        self.assert_refused(
            result,
            "Error: build/proof/issue-01/sheet.svg: path is a symlink; "
            "refusing to write through it",
        )
        self.assertEqual(outside_sheet.read_text(encoding="utf-8"), "KEEP")
        sheet.unlink()

        sheet.write_text("OLD", encoding="utf-8")
        sheet.chmod(0o444)
        self.addCleanup(lambda: sheet.chmod(0o644) if sheet.exists() else None)
        result = self.run_script(SHEET)
        self.assert_refused(
            result,
            "Error: build/proof/issue-01/sheet.svg: cannot write sheet: "
            "permission denied",
        )
        self.assertEqual(sheet.read_text(encoding="utf-8"), "OLD")
        sheet.chmod(0o644)

        result = self.run_script(SHEET)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 pages not ready)")
        self.assertTrue(sheet.read_text(encoding="utf-8").startswith("<?xml"))

        folder = sheet.parent
        folder.chmod(0o555)
        self.addCleanup(
            lambda: folder.chmod(0o755) if folder.exists() else None
        )
        result = self.run_script(SHEET)
        self.assert_refused(
            result,
            "Error: build/proof/issue-01: cannot write sheet: permission "
            "denied",
        )
        folder.chmod(0o755)

    def test_failed_replace_keeps_old_outputs_and_leaves_no_temp(self):
        output = self.root / "proofs" / "issue-01"
        output.mkdir(parents=True)
        old_proof = output / "page-01.svg"
        old_proof.write_text("OLD", encoding="utf-8")
        module = load_module("b68_page_proof_atomic", PROOF)
        with mock.patch.object(
            module.os, "replace", side_effect=OSError("disk full")
        ):
            code, out, err = self.run_inprocess(
                module, ["--issue", "issue-01"]
            )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            self.lines(out),
            ["Error: proofs/issue-01/page-01.svg: cannot write proof: "
             "write failed"],
        )
        self.assertEqual(old_proof.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(
            sorted(path.name for path in output.iterdir()), ["page-01.svg"]
        )
        self.assert_tmp_empty()

        code, out, err = self.run_inprocess(module, ["--issue", "issue-01"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.strip(), "ok (2 pages, 3 panels, 0 gaps)")
        self.assertTrue(old_proof.read_text(encoding="utf-8").startswith("<?xml"))

        self.reset()
        sheet_dir = self.root / "build" / "proof" / "issue-01"
        sheet_dir.mkdir(parents=True)
        old_sheet = sheet_dir / "sheet.svg"
        old_sheet.write_text("OLD", encoding="utf-8")
        module = load_module("b68_proof_sheet_atomic", SHEET)
        with mock.patch.object(
            module.os, "replace", side_effect=OSError("disk full")
        ):
            code, out, err = self.run_inprocess(module, ["--issue", "01"])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            self.lines(out),
            ["Error: build/proof/issue-01/sheet.svg: cannot write sheet: "
             "write failed"],
        )
        self.assertEqual(old_sheet.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(
            sorted(path.name for path in sheet_dir.iterdir()), ["sheet.svg"]
        )
        self.assert_tmp_empty()

        code, out, err = self.run_inprocess(module, ["--issue", "01"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(
            out.strip(), "ok (2 pages, 3 panels, 0 pages not ready)"
        )
        self.assertTrue(
            old_sheet.read_text(encoding="utf-8").startswith("<?xml")
        )

    def test_script_change_between_read_and_write_is_refused(self):
        output = self.root / "proofs" / "issue-01"
        output.mkdir(parents=True)
        old_proof = output / "page-01.svg"
        old_proof.write_text("OLD", encoding="utf-8")
        module = load_module("b68_page_proof_changed", PROOF)
        original = module.render_page_svg

        def mutate_script(page, print_rules, panel_rules):
            self.script.write_text(
                CLEAN_SCRIPT.replace("caption one", "changed one"),
                encoding="utf-8",
            )
            return original(page, print_rules, panel_rules)

        module.render_page_svg = mutate_script
        code, out, err = self.run_inprocess(module, ["--issue", "issue-01"])
        module.render_page_svg = original
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            self.lines(out),
            ["Error: script/issue-01/script.md: script changed while "
             "building the proof; run it again"],
        )
        self.assertEqual(old_proof.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(
            sorted(path.name for path in output.iterdir()), ["page-01.svg"]
        )
        self.assert_tmp_empty()

        self.reset()
        sheet_dir = self.root / "build" / "proof" / "issue-01"
        sheet_dir.mkdir(parents=True)
        old_sheet = sheet_dir / "sheet.svg"
        old_sheet.write_text("OLD", encoding="utf-8")
        module = load_module("b68_proof_sheet_changed", SHEET)
        original = module.build_sheet_svg

        def mutate_script_sheet(*args, **kwargs):
            self.script.write_text(
                CLEAN_SCRIPT.replace("caption one", "changed one"),
                encoding="utf-8",
            )
            return original(*args, **kwargs)

        module.build_sheet_svg = mutate_script_sheet
        code, out, err = self.run_inprocess(module, ["--issue", "01"])
        module.build_sheet_svg = original
        self.assertEqual(code, 1, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            self.lines(out),
            ["Error: script/issue-01/script.md: script changed while "
             "building the sheet; run it again"],
        )
        self.assertEqual(old_sheet.read_text(encoding="utf-8"), "OLD")
        self.assertEqual(
            sorted(path.name for path in sheet_dir.iterdir()), ["sheet.svg"]
        )
        self.assert_tmp_empty()

        self.script.write_text(CLEAN_SCRIPT, encoding="utf-8")
        code, out, err = self.run_inprocess(module, ["--issue", "01"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(
            out.strip(), "ok (2 pages, 3 panels, 0 pages not ready)"
        )

    def test_caption_frame_words_do_not_fake_a_frame_count(self):
        caption = 'TEST FIXTURE ONLY class="panel-frame" caption one.'
        self.script.write_text(
            CLEAN_SCRIPT.replace("TEST FIXTURE ONLY caption one.", caption),
            encoding="utf-8",
        )
        result = self.run_script(PROOF_CHECK)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")
        self.assertFalse((self.root / "proofs").exists())

        result = self.run_script(PROOF)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 gaps)")
        first = (
            self.root / "proofs" / "issue-01" / "page-01.svg"
        ).read_text(encoding="utf-8")
        self.assertIn(caption, first)
        self.assertEqual(
            first.count('<rect class="panel-frame"'), 2
        )

        result = self.run_script(SHEET)
        self.assert_ok(result, "ok (2 pages, 3 panels, 0 pages not ready)")
        sheet = self.root / "build" / "proof" / "issue-01" / "sheet.svg"
        content = sheet.read_text(encoding="utf-8")
        self.assertIn(caption, content)
        self.assertNotIn('data-status="not-ready"', content)


if __name__ == "__main__":
    unittest.main()
