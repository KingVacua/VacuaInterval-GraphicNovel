"""Tests for scripts/ready_digest.py and its workflow."""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "ready-digest.yml"

CLEAN_SCRIPT = """# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 4
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. This is fake test text, not story text and not canon.

## Page 1
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY fake caption.
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake line one.
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shape: half width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake line two.
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 2
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action three.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 3
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action four.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 4
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action five.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

CLEAN_LETTERING = """# Lettering: {folder}

## Page 1
### Panel 1
- Captions: TEST FIXTURE ONLY fake caption.
- Balloons: TEST FIXTURE ONLY fake line one.

### Panel 2
- Balloons: TEST FIXTURE ONLY fake line two.
"""

CANON_FILES = {
    "README.md": "# VacuaInterval Canon\n",
    "characters/_TEMPLATE.md": "# Character Name\n\nCanon ID: CHR-000\n",
    "characters/vacua.md": "# Vacua\n\nCanon ID: CHR-001\n",
    "factions/README.md": "# Factions\n",
    "factions/ashen.md": "# Ashen\n",
}


def make_jpeg(width, height, components=3):
    payload = struct.pack(">BHHB", 8, height, width, components)
    payload += b"".join(
        struct.pack(">BBB", index + 1, 0x11, 0) for index in range(components)
    )
    sof = b"\xff\xc0" + struct.pack(">H", len(payload) + 2) + payload
    return b"\xff\xd8" + sof + b"\xff\xd9"


PASS_PAGE = make_jpeg(2063, 3132)


def write_baseline(root, entries=("characters/vacua.md", "factions/ashen.md")):
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    data = {
        "generated_at": "2026-12-19",
        "source_urls": {
            "KingVacua/VacuaInterval": "https://example.invalid/book.zip",
            "KingVacua/VacuaInterval-Canon": "https://example.invalid/canon.zip",
        },
    }
    for entry in entries:
        data[f"KingVacua/VacuaInterval-Canon/{entry}"] = "a" * 64
    (docs / "CANON-BASELINE.json").write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


class TestReadyDigest(unittest.TestCase):
    def make_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def make_repo(self):
        base = self.make_temp()
        root = base / "repo"
        root.mkdir()
        shutil.copytree(
            REPO / "scripts",
            root / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", root / "spec")
        shutil.copy2(REPO / "roles.json", root / "roles.json")
        (root / "script").mkdir()
        (root / "lettering").mkdir()
        (root / "panels").mkdir()
        (root / "story-bible").mkdir()
        (root / "pages").mkdir()
        write_baseline(root)
        self.add_issue(root, "issue-01")
        archive = base / "canon.zip"
        with zipfile.ZipFile(archive, "w") as zip_file:
            for rel, content in sorted(CANON_FILES.items()):
                zip_file.writestr(
                    f"VacuaInterval-Canon-main/{rel}", content
                )
        return root, archive

    def add_issue(
        self,
        root,
        folder,
        lettering=True,
        page=True,
        canon_refs="none",
    ):
        script = CLEAN_SCRIPT.replace("Issue 01", f"Issue {folder}")
        script = script.replace(
            "Canon references (character and faction IDs): none",
            f"Canon references (character and faction IDs): {canon_refs}",
        )
        issue = root / "script" / folder
        issue.mkdir(parents=True, exist_ok=True)
        (issue / "script.md").write_text(script, encoding="utf-8")
        if lettering:
            (root / "lettering" / f"{folder}.md").write_text(
                CLEAN_LETTERING.format(folder=folder), encoding="utf-8"
            )
        if page:
            pages = root / "pages" / folder
            pages.mkdir(parents=True, exist_ok=True)
            for index in range(1, 5):
                (pages / f"page-{index:02d}.jpg").write_bytes(PASS_PAGE)

    @staticmethod
    def run_digest(root, *args, archive=None, env_extra=None, timeout=120):
        import contextlib
        import io
        import runpy
        import traceback

        script = Path(root) / "scripts" / "ready_digest.py"
        out = io.StringIO()
        err = io.StringIO()
        code = 0
        old_cwd = os.getcwd()
        old_argv = sys.argv
        old_path = list(sys.path)
        changes = {"PYTHONDONTWRITEBYTECODE": "1"}
        if archive is not None:
            changes["CANON_ARCHIVE_URL"] = archive.as_uri()
        if env_extra:
            changes.update(env_extra)
        saved_env = {key: os.environ.get(key) for key in changes}
        os.environ.update(changes)
        try:
            os.chdir(root)
            sys.argv = [str(script), *args]
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    runpy.run_path(str(script), run_name="__main__")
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
            [sys.executable, str(script), *args],
            code,
            out.getvalue(),
            err.getvalue(),
        )

    @staticmethod
    def lines(result):
        return [line for line in result.stdout.splitlines() if line.strip()]

    def assert_refused(self, result, needle):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn(needle, lines[0])
        self.assertNotIn("| Issue |", result.stdout)

    def test_table_for_ready_and_not_ready_issue_with_summary(self):
        root, archive = self.make_repo()
        self.add_issue(root, "issue-02", lettering=False)
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertEqual(
            lines[0],
            "| Issue | Ready | Pages | Canon | First missing | Page images |",
        )
        self.assertEqual(
            lines[1], "| --- | --- | --- | --- | --- | --- |"
        )
        self.assertEqual(
            lines[2],
            "| issue-01 | yes | 4/4 | ok | none | "
            "page-01.jpg, page-02.jpg, page-03.jpg, page-04.jpg |",
        )
        self.assertTrue(
            lines[3].startswith(
                "| issue-02 | no | 4/4 | ok | lettering: "
                "lettering/issue-02.md: "
                "issue-02 page 1 panel 1: missing lettering entry"
            ),
            result.stdout,
        )
        self.assertTrue(
            lines[3].endswith(
                " | page-01.jpg, page-02.jpg, page-03.jpg, page-04.jpg |"
            ),
            result.stdout,
        )
        self.assertEqual(lines[4], "Pages with art: 8")
        self.assertEqual(lines[5], "Pages without art: 0")
        self.assertEqual(lines[6], "Panels without a script id: 0")
        self.assertEqual(
            lines[-1],
            "Summary: 1 of 2 issues ready; closest to ready: "
            "issue-01 (ready)",
        )
        self.assertEqual(len(lines), 8, result.stdout)

    def test_table_for_unknown_issue_with_summary(self):
        root, _archive = self.make_repo()
        missing = root.parent / "missing-canon.zip"
        result = self.run_digest(
            root,
            env_extra={"CANON_ARCHIVE_URL": missing.as_uri()},
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertTrue(
            lines[2].startswith(
                "| issue-01 | unknown | 4/4 | ok | canon references: canon "
                "source cannot be reached: "
            ),
            result.stdout,
        )
        self.assertTrue(
            lines[2].endswith(
                " | page-01.jpg, page-02.jpg, page-03.jpg, page-04.jpg |"
            ),
            result.stdout,
        )
        self.assertTrue(
            lines[-1].startswith(
                "Summary: 0 of 1 issues ready; closest to ready: issue-01 "
                "(first unknown is canon references: "
            ),
            result.stdout,
        )

    def test_summary_names_closest_not_ready_issue(self):
        root, archive = self.make_repo()
        self.add_issue(root, "issue-02", page=False)
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        lines = self.lines(result)
        self.assertEqual(
            lines[2],
            "| issue-01 | yes | 4/4 | ok | none | "
            "page-01.jpg, page-02.jpg, page-03.jpg, page-04.jpg |",
        )
        self.assertTrue(
            lines[3].startswith("| issue-02 | no | 0/4 | ok | page images: "),
            result.stdout,
        )
        self.assertEqual(
            lines[-1],
            "Summary: 1 of 2 issues ready; closest to ready: "
            "issue-01 (ready)",
        )

    def test_summary_picks_later_missing_item_as_closest(self):
        root, archive = self.make_repo()
        self.add_issue(root, "issue-02", lettering=False)
        first = root / "lettering" / "issue-01.md"
        self.assertTrue(first.is_file())
        first.unlink()
        (root / "pages" / "issue-01" / "page-01.jpg").write_bytes(PASS_PAGE)
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        lines = self.lines(result)
        self.assertIn("| issue-01 | no | 4/4 | ok | lettering: ", lines[2])
        self.assertIn("| issue-02 | no | 4/4 | ok | lettering: ", lines[3])
        self.assertTrue(
            lines[-1].startswith(
                "Summary: 0 of 2 issues ready; closest to ready: issue-01 "
                "(first missing is lettering: "
            ),
            result.stdout,
        )
        # Make the second issue fail earlier so the first issue stays closest.
        shutil.rmtree(root / "pages" / "issue-02")
        self.add_issue(root, "issue-02", lettering=True, page=False)
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        lines = self.lines(result)
        self.assertIn("| issue-01 | no | 4/4 | ok | lettering: ", lines[2])
        self.assertIn("| issue-02 | no | 0/4 | ok | page images: ", lines[3])
        self.assertTrue(
            lines[-1].startswith(
                "Summary: 0 of 2 issues ready; closest to ready: issue-01 "
                "(first missing is lettering: "
            ),
            result.stdout,
        )

    def test_write_flag_matches_stdout_and_stays_inside_repo(self):
        root, archive = self.make_repo()
        result = self.run_digest(
            root, "--write", "build/ready-digest.md", archive=archive
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        saved = root / "build" / "ready-digest.md"
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_text(encoding="utf-8"), result.stdout)
        outside = root.parent / "outside.md"
        result = self.run_digest(
            root, "--write", "../outside.md", archive=archive
        )
        self.assert_refused(result, "path is outside the repository")
        self.assertFalse(outside.exists())

    def test_pages_short_and_missing_canon_name_are_carried_into_table(self):
        root, archive = self.make_repo()
        self.add_issue(root, "issue-02")
        (root / "pages" / "issue-02" / "page-04.jpg").unlink()
        write_baseline(root, entries=("characters/vacua.md",))
        self.add_issue(root, "issue-03", canon_refs="ashen")
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        rows = [line for line in self.lines(result) if line.startswith("| issue-")]
        self.assertEqual(
            rows[0],
            "| issue-01 | yes | 4/4 | ok | none | "
            "page-01.jpg, page-02.jpg, page-03.jpg, page-04.jpg |",
        )
        self.assertTrue(
            rows[1].startswith("| issue-02 | no | 3/4 | ok | "), result.stdout
        )
        self.assertTrue(
            rows[2].startswith(
                "| issue-03 | no | 4/4 | ashen | canon: canon name "
                "'ashen' is missing from docs/CANON-BASELINE.json |"
            ),
            result.stdout,
        )
        self.assertTrue(
            rows[2].endswith(
                " | page-01.jpg, page-02.jpg, page-03.jpg, page-04.jpg |"
            ),
            result.stdout,
        )

    def test_reports_art_pages_and_panels_without_script_id(self):
        root, archive = self.make_repo()
        self.add_issue(root, "issue-02", page=False)
        script = root / "script" / "issue-02" / "script.md"
        text = script.read_text(encoding="utf-8")
        text = text.replace("### Panel 2", "### Panel", 1)
        script.write_text(text, encoding="utf-8")
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertIn("Pages with art: 4", lines)
        self.assertIn("Pages without art: 4", lines)
        self.assertIn("Panels without a script id: 1", lines)

    def test_missing_pages_folder_reports_empty_state(self):
        root, archive = self.make_repo()
        shutil.rmtree(root / "pages")
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertIn("No pages yet.", lines)
        self.assertIn("Pages with art: 0", lines)
        self.assertIn("Pages without art: 4", lines)
        self.assertIn("Panels without a script id: 0", lines)
        self.assertNotIn("Error:", result.stdout)
        self.assertNotIn("Traceback", text)

    def test_empty_repo_prints_plain_lines_and_exits_zero(self):
        root, archive = self.make_repo()
        shutil.rmtree(root / "pages")
        shutil.rmtree(root / "script" / "issue-01")
        expected = (
            "No pages yet.\n"
            "No script yet.\n"
            "\n"
            "Pages with art: 0\n"
            "Pages without art: 0\n"
            "Panels without a script id: 0\n"
        )
        for label, remove_script in (("empty script", False), ("missing script", True)):
            with self.subTest(state=label):
                if remove_script:
                    shutil.rmtree(root / "script")
                result = self.run_digest(root, archive=archive)
                text = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, text)
                self.assertEqual(result.stderr, "", text)
                self.assertEqual(result.stdout, expected)
                self.assertNotIn("Error:", result.stdout)
                self.assertNotIn("Traceback", text)
                self.assertNotIn("| Issue |", result.stdout)
                if remove_script:
                    (root / "script").mkdir()

    def test_broken_page_plan_refuses_with_plain_line(self):
        root, archive = self.make_repo()
        script = root / "script" / "issue-01" / "script.md"
        text = script.read_text(encoding="utf-8")
        script.write_text(
            text.replace("## Page 1\n", "## Page 1\n\n## Page 1\n", 1),
            encoding="utf-8",
        )
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn("script/issue-01/script.md: page 1 is repeated.", lines[0])
        self.assertNotIn("| Issue |", result.stdout)

    def test_unreadable_script_file_refuses_with_plain_line(self):
        root, archive = self.make_repo()
        script = root / "script" / "issue-01" / "script.md"
        script.chmod(0)
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        self.assertNotIn("Traceback", text)
        lines = self.lines(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error: "), result.stdout)
        self.assertIn("cannot read: permission denied", lines[0])
        self.assertNotIn("| Issue |", result.stdout)

    def test_refuses_unsupported_file_in_issue_folder(self):
        root, archive = self.make_repo()
        (root / "pages" / "issue-01" / "notes.txt").write_text(
            "not a page image\n", encoding="utf-8"
        )
        result = self.run_digest(root, archive=archive)
        self.assert_refused(result, "pages/issue-01/notes.txt")
        self.assertIn("unsupported file", result.stdout)

        root, archive = self.make_repo()
        (root / "script" / "issue-01" / "notes.txt").write_text(
            "not a script file\n", encoding="utf-8"
        )
        result = self.run_digest(root, archive=archive)
        self.assert_refused(result, "script/issue-01/notes.txt")
        self.assertIn("unsupported file", result.stdout)

    def test_empty_issue_list_reports_empty_state(self):
        root, archive = self.make_repo()
        shutil.rmtree(root / "script" / "issue-01")
        result = self.run_digest(root, archive=archive)
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = self.lines(result)
        self.assertIn("No script yet.", lines)
        self.assertIn("Pages with art: 0", lines)
        self.assertIn("Pages without art: 0", lines)
        self.assertIn("Panels without a script id: 0", lines)
        self.assertNotIn("Error:", result.stdout)
        self.assertNotIn("| Issue |", result.stdout)
        self.assertNotIn("Traceback", text)

    def test_help_and_bad_arguments(self):
        root, archive = self.make_repo()
        result = self.run_digest(root, "--help", archive=archive)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Usage", result.stdout)
        self.assertEqual(result.stderr, "")
        for args in (
            ("--bogus",),
            ("--write",),
            ("--write", ""),
            ("extra",),
            ("--help", "--bogus"),
        ):
            with self.subTest(args=args):
                result = self.run_digest(root, *args, archive=archive)
                self.assert_refused(result, "Error:"[7:])

    def test_workflow_shape(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(text.count("Book readiness"), 1)
        self.assertIn("ISSUE_TITLE: Book readiness", text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("group: ready-digest-${{ github.ref }}-${{ github.sha }}", text)
        crons = re.findall(
            r"(?m)^\s*-\s*cron:\s*[\"']?([^\"'\n]+)[\"']?\s*$", text
        )
        self.assertEqual(crons, ["52 9 * * 1"])
        before_jobs = text.split("\njobs:\n", 1)[0]
        after_jobs = text.split("\njobs:\n", 1)[1]
        self.assertEqual(before_jobs.count("schedule:"), 1)
        self.assertIsNone(re.search(r":\s*write\b", before_jobs))
        self.assertNotIn("issues: write", before_jobs)
        self.assertIn("issues: write", after_jobs)
        self.assertEqual(after_jobs.count("issues: write"), 1)
        self.assertIn("contents: read", after_jobs)
        self.assertIn("GH_TOKEN: ${{ github.token }}", text)
        self.assertNotIn("secrets.", text)
        self.assertEqual(text.count("gh issue create"), 1)
        self.assertEqual(text.count("issue create"), 1)
        self.assertLess(text.index("gh issue list"), text.index("gh issue create"))
        self.assertIn("--state all", text)
        self.assertIn("gh issue edit", text)
        self.assertIn("gh issue close", text)
        self.assertIn("gh issue reopen", text)
        self.assertNotIn("gh api", text)


if __name__ == "__main__":
    unittest.main()
