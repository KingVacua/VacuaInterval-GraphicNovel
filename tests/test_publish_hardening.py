"""Hardening tests for scripts/publish_check.py and scripts/publish_pack.py."""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
PACK_SCRIPT = REPO / "scripts" / "publish_pack.py"


def load_helper_module():
    helper_path = REPO / "tests" / "test_publish_check.py"
    spec = importlib.util.spec_from_file_location(
        "b77_publish_test_helpers", helper_path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HELPERS = load_helper_module()
STEP_NAMES = HELPERS.STEP_NAMES
GUARD_SOURCE = HELPERS.GUARD_SOURCE


class PublishHardeningCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b78-test-")
        self.addCleanup(temp.cleanup)
        self.setup_workspace(Path(temp.name))

    def setup_workspace(self, base):
        self.base = base
        self.repo = self.base / "repo"
        self.make_repo(self.repo, with_issue=True)
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()
        self.canon_archive = self.base / "fixture-canon.zip"
        with zipfile.ZipFile(self.canon_archive, "w") as archive:
            archive.writestr(
                "VacuaInterval-Canon-main/README.md", "# Fixture canon\n"
            )
            archive.writestr(
                "VacuaInterval-Canon-main/characters/fixture.md",
                "# Fixture\n\nCanon ID: CHR-901\n",
            )

    @classmethod
    def prepared_workspace(cls, key, tool):
        cache = cls.__dict__.get("_prepared_cache")
        if cache is None:
            cache = {}
            cls._prepared_cache = cache
        if key not in cache:
            temp = tempfile.TemporaryDirectory(prefix="b78-class-")
            cls.addClassCleanup(temp.cleanup)
            case = cls("test_ready_and_empty_exit_codes_are_unchanged")
            case.setup_workspace(Path(temp.name))
            result = case.run_tool(tool, "issue-01")
            cache[key] = (case, result)
        return cache[key]

    def use_prepared_pack(self):
        case, result = self.prepared_workspace("pack", "publish_pack.py")
        shutil.rmtree(self.repo)
        shutil.copytree(case.repo, self.repo)
        return result

    def prepared_check_result(self):
        _case, result = self.prepared_workspace("check", "publish_check.py")
        return result

    def make_repo(self, repo, with_issue=True):
        repo.mkdir(parents=True)
        shutil.copytree(
            REPO / "scripts",
            repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", repo / "spec")
        shutil.copy2(REPO / "roles.json", repo / "roles.json")
        shutil.copy2(REPO / "README.md", repo / "README.md")
        shutil.copy2(REPO / ".gitattributes", repo / ".gitattributes")
        (repo / "docs").mkdir()
        shutil.copy2(
            REPO / "docs" / "CANON-BASELINE.json",
            repo / "docs" / "CANON-BASELINE.json",
        )
        (repo / "script").mkdir()
        shutil.copy2(
            REPO / "script" / "_ISSUE_TEMPLATE.md",
            repo / "script" / "_ISSUE_TEMPLATE.md",
        )
        if not with_issue:
            return
        issue_dir = repo / "script" / "issue-01"
        issue_dir.mkdir(parents=True)
        (issue_dir / "script.md").write_text(
            HELPERS.FAKE_SCRIPT, encoding="utf-8"
        )
        (repo / "lettering").mkdir()
        (repo / "lettering" / "issue-01.md").write_text(
            HELPERS.FAKE_LETTERING, encoding="utf-8"
        )
        pages = repo / "pages" / "issue-01"
        pages.mkdir(parents=True)
        data = HELPERS.page_png()
        for index in range(1, 5):
            (pages / f"page-{index:02d}.png").write_bytes(data)
        panels = repo / "panels" / "issue-01"
        panels.mkdir(parents=True)
        panel_data = HELPERS.panel_png()
        for index in range(1, 6):
            (panels / f"issue-01_p{index:02d}_inks.png").write_bytes(
                panel_data
            )

    def env(self):
        env = os.environ.copy()
        env["TMPDIR"] = str(self.tmpdir)
        env["TEMP"] = str(self.tmpdir)
        env["TMP"] = str(self.tmpdir)
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["CANON_ARCHIVE_URL"] = self.canon_archive.as_uri()
        for key in (
            "http_proxy",
            "https_proxy",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
        ):
            env[key] = "http://127.0.0.1:9"
        env.pop("NO_PROXY", None)
        env.pop("no_proxy", None)
        return env

    def run_tool(self, script, *args, env=None, repo=None, timeout=180):
        target_repo = repo or self.repo
        return subprocess.run(
            [
                sys.executable,
                str(target_repo / "scripts" / script),
                *args,
            ],
            cwd=target_repo,
            env=env or self.env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )

    def assert_one_error_line(self, result, expected):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(lines, [expected], text)
        self.assertNotIn("Traceback", text)

    def assert_no_temps(self, parent):
        if not parent.exists():
            return
        leftovers = [
            path.name
            for path in parent.iterdir()
            if path.name.endswith(".tmp")
        ]
        self.assertEqual(leftovers, [])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def prepare_build_artifacts(self, repo, size=20):
        build = repo / "build"
        handoff = build / "handoff" / "issue-01"
        handoff.mkdir(parents=True)
        (handoff / "checklist.txt").write_bytes(b"c" * size)
        (handoff / "delivery-note.txt").write_bytes(b"n" * size)
        (handoff / "issue-01.pdf").write_bytes(b"p" * size)
        (build / "unacceptable.epub").write_bytes(b"e" * size)
        (build / "reader.html").write_bytes(b"h" * size)
        return build

    def load_pack_module(self):
        spec = importlib.util.spec_from_file_location(
            "b78_publish_pack_module", self.repo / "scripts" / "publish_pack.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_path_refusals_write_nothing_outside_repo(self):
        outside = self.base / "outside-issue"
        cases = (
            ("../x", "Error: ../x: path is outside the repository"),
            (
                "issue-01/sub",
                "Error: issue-01/sub: path is outside the repository",
            ),
            (
                str(outside),
                "Error: outside-issue: path is outside the repository",
            ),
            ("", "Error: --issue needs an issue name"),
            (
                "issue-99",
                "Error: unknown issue 'issue-99': "
                "script/issue-99/script.md is not found",
            ),
            (
                "issue-01/../issue-02",
                "Error: issue-01/../issue-02: path is outside the "
                "repository",
            ),
        )
        for script in ("publish_check.py", "publish_pack.py"):
            for raw, expected in cases:
                with self.subTest(script=script, raw=raw):
                    result = self.run_tool(script, raw)
                    self.assert_one_error_line(result, expected)
                    self.assertFalse((self.repo / "build").exists())
                    self.assertFalse(outside.exists())
        for script in ("publish_check.py", "publish_pack.py"):
            result = self.run_tool(script, "--issue", "")
            self.assert_one_error_line(
                result, "Error: --issue needs an issue name"
            )

    def test_symlinked_build_and_publish_are_refused(self):
        outside = self.base / "outside-build"
        outside.mkdir()
        marker = outside / "keep.txt"
        marker.write_text("keep\n", encoding="utf-8")
        build = self.repo / "build"
        build.symlink_to(outside, target_is_directory=True)
        result = self.run_tool("publish_check.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/: path is a symlink; refusing to "
            "write through it",
        )
        result = self.run_tool("publish_pack.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/publish/issue-01: build/: path is a "
            "symlink; refusing to write through it",
        )
        self.assertEqual(
            sorted(path.name for path in outside.iterdir()), ["keep.txt"]
        )
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep\n")
        build.unlink()

        build.mkdir()
        (build / "publish").symlink_to(outside, target_is_directory=True)
        expected = (
            "Error: cannot write build/publish/issue-01: build/publish: "
            "path is a symlink; refusing to write through it"
        )
        for script in ("publish_check.py", "publish_pack.py"):
            with self.subTest(script=script):
                result = self.run_tool(script, "issue-01")
                self.assert_one_error_line(result, expected)
                self.assertEqual(
                    sorted(path.name for path in outside.iterdir()),
                    ["keep.txt"],
                )

    def test_symlinked_issue_script_pages_and_step_outputs_are_refused(self):
        moved = self.base / "real-script"
        script = self.repo / "script" / "issue-01" / "script.md"
        script.rename(moved)
        script.symlink_to(moved)
        expected = (
            "Error: script/issue-01/script.md: path is a symlink; refusing "
            "to read outside the repo"
        )
        for tool in ("publish_check.py", "publish_pack.py"):
            with self.subTest(tool=tool, target="script.md"):
                result = self.run_tool(tool, "issue-01")
                self.assert_one_error_line(result, expected)
        script.unlink()
        moved.rename(script)

        pages = self.repo / "pages" / "issue-01"
        moved_pages = self.base / "real-pages"
        pages.rename(moved_pages)
        pages.symlink_to(moved_pages, target_is_directory=True)
        result = self.run_tool("publish_check.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: pages/issue-01: path is a symlink; refusing to read "
            "outside the repo",
        )
        pages.unlink()
        moved_pages.rename(pages)

        build = self.repo / "build"
        (build / "pdf").mkdir(parents=True)
        outside_pdf = self.base / "outside.pdf"
        outside_pdf.write_bytes(b"keep pdf\n")
        (build / "pdf" / "issue-01.pdf").symlink_to(outside_pdf)
        result = self.run_tool("publish_check.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/pdf/issue-01.pdf: path is a symlink; "
            "refusing to write through it",
        )
        self.assertEqual(outside_pdf.read_bytes(), b"keep pdf\n")
        self.assertFalse((build / "spec").exists())
        (build / "pdf" / "issue-01.pdf").unlink()

        outside_reader = self.base / "outside.html"
        outside_reader.write_text("keep html\n", encoding="utf-8")
        (build / "reader.html").symlink_to(outside_reader)
        result = self.run_tool("publish_check.py", "issue-01")
        self.assert_one_error_line(
            result,
            "Error: cannot write build/reader.html: path is a symlink; "
            "refusing to write through it",
        )
        self.assertEqual(
            outside_reader.read_text(encoding="utf-8"), "keep html\n"
        )

    def test_stale_publish_folder_and_temps_are_replaced_cleanly(self):
        result = self.use_prepared_pack()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target = self.repo / "build" / "publish" / "issue-01"
        (target / "old-extra.txt").write_text("old\n", encoding="utf-8")
        publish_dir = target.parent
        stale = publish_dir / ".issue-01.stale.tmp"
        stale.mkdir()
        (stale / "partial.bin").write_bytes(b"partial")
        old_backup = publish_dir / ".issue-01.old-9-9.tmp"
        old_backup.mkdir()
        (old_backup / "older.txt").write_text("old\n", encoding="utf-8")
        result = self.run_tool("publish_pack.py", "issue-01")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(
            lines[-1],
            "PUBLISH: issue-01 ready to ship (print pack, EPUB, reader)",
        )
        self.assertEqual(
            sorted(path.name for path in target.iterdir()),
            [
                "checklist.txt",
                "delivery-note.txt",
                "issue-01.pdf",
                "reader.html",
                "ship-note.txt",
                "unacceptable.epub",
            ],
        )
        self.assertFalse((target / "old-extra.txt").exists())
        self.assertEqual(
            [path.name for path in publish_dir.iterdir()], ["issue-01"]
        )
        self.assert_no_temps(publish_dir)

    def test_stale_temp_that_cannot_be_cleaned_is_refused_plainly(self):
        self.prepare_build_artifacts(self.repo)
        publish_dir = self.repo / "build" / "publish"
        stale = publish_dir / ".issue-01.locked.tmp"
        stale.mkdir(parents=True)
        (stale / "partial.bin").write_bytes(b"partial")
        stale.chmod(0o555)
        module = self.load_pack_module()
        try:
            with self.assertRaises(module.PackError) as caught:
                module.pack_issue(self.repo, "issue-01")
            self.assertIn("cannot clean stale temp", str(caught.exception))
            self.assertIn(
                "build/publish/.issue-01.locked.tmp", str(caught.exception)
            )
            self.assertFalse((publish_dir / "issue-01").exists())
        finally:
            stale.chmod(0o755)

    def test_failed_run_keeps_earlier_good_folder_unchanged(self):
        result = self.use_prepared_pack()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target = self.repo / "build" / "publish" / "issue-01"
        before = {
            path.name: path.read_bytes() for path in target.iterdir()
        }
        page_one = self.repo / "pages" / "issue-01" / "page-01.png"
        page_one.write_bytes(HELPERS.trim_page_png())
        result = self.run_tool("publish_pack.py", "issue-01")
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertTrue(
            lines[-1].startswith(
                "PUBLISH: issue-01 not ready: page images: not ready: "
                "pages/issue-01/page-01.png: no bleed area:"
            ),
            result.stdout,
        )
        self.assertEqual(
            len([line for line in lines if line.startswith("PUBLISH:")]), 1
        )
        after = {
            path.name: path.read_bytes() for path in target.iterdir()
        }
        self.assertEqual(after, before)
        self.assert_no_temps(target.parent)

    def test_huge_single_file_and_total_cap_refuse_before_writing(self):
        build = self.prepare_build_artifacts(self.repo)
        module = self.load_pack_module()
        epub = build / "unacceptable.epub"
        with open(epub, "wb") as handle:
            handle.truncate(module.MAX_PACK_BYTES + 1)
        publish_dir = build / "publish"
        with self.assertRaises(module.PackError) as caught:
            module.pack_issue(self.repo, "issue-01")
        message = str(caught.exception)
        self.assertIn(
            "build/publish/issue-01/unacceptable.epub: file is too large:",
            message,
        )
        self.assertIn("cap is 400 MB", message)
        self.assertFalse(publish_dir.exists())
        self.assert_no_temps(publish_dir)

        with open(epub, "wb") as handle:
            handle.write(b"e" * 20)
        with self.assertRaises(module.PackError) as caught:
            module.pack_issue(self.repo, "issue-01", max_bytes=100)
        message = str(caught.exception)
        self.assertIn(
            "build/publish/issue-01: folder is too large:", message
        )
        self.assertIn("cap is 100 bytes", message)
        self.assertFalse(publish_dir.exists())
        self.assertFalse(
            any(path.name.endswith(".tmp") for path in build.rglob("*"))
        )

    def test_read_only_output_file_and_read_only_old_file_are_refused(self):
        build = self.repo / "build"
        build.mkdir()
        reader = build / "reader.html"
        reader.write_bytes(b"keep reader\n")
        reader.chmod(0o444)
        try:
            for tool in ("publish_check.py", "publish_pack.py"):
                with self.subTest(tool=tool, case="output"):
                    result = self.run_tool(tool, "issue-01")
                    self.assert_one_error_line(
                        result,
                        "Error: cannot write build/reader.html: file is "
                        "read-only",
                    )
                    self.assertEqual(reader.read_bytes(), b"keep reader\n")
                    self.assertFalse((build / "spec").exists())
        finally:
            reader.chmod(0o644)
        reader.unlink()

        target = build / "publish" / "issue-01"
        target.mkdir(parents=True)
        old_file = target / "old.txt"
        old_file.write_bytes(b"old good\n")
        old_file.chmod(0o444)
        try:
            result = self.run_tool("publish_pack.py", "issue-01")
            self.assert_one_error_line(
                result,
                "Error: cannot write build/publish/issue-01/old.txt: file "
                "is read-only",
            )
            self.assertEqual(old_file.read_bytes(), b"old good\n")
            self.assertEqual(
                [path.name for path in target.parent.iterdir()],
                ["issue-01"],
            )
            self.assert_no_temps(target.parent)
        finally:
            old_file.chmod(0o644)

    def test_write_failure_part_way_cleans_temp_and_keeps_old_folder(self):
        self.prepare_build_artifacts(self.repo)
        target = self.repo / "build" / "publish" / "issue-01"
        target.mkdir(parents=True)
        (target / "old-good.txt").write_bytes(b"good old folder\n")
        module = self.load_pack_module()
        with mock.patch.object(
            module,
            "_write_file_bytes",
            side_effect=OSError(28, "No space left on device"),
        ):
            with self.assertRaises(module.PackError) as caught:
                module.pack_issue(self.repo, "issue-01")
        message = str(caught.exception)
        self.assertIn(
            "cannot write build/publish/issue-01/ship-note.txt", message
        )
        self.assertIn("No space left on device", message)
        self.assertEqual(
            sorted(path.name for path in target.iterdir()), ["old-good.txt"]
        )
        self.assertEqual(
            (target / "old-good.txt").read_bytes(), b"good old folder\n"
        )
        self.assertEqual(
            [path.name for path in target.parent.iterdir()], ["issue-01"]
        )
        self.assert_no_temps(target.parent)

    def test_not_ready_lists_every_blocker_then_one_final_line(self):
        page_one = self.repo / "pages" / "issue-01" / "page-01.png"
        page_one.write_bytes(HELPERS.trim_page_png())
        lettering = self.repo / "lettering" / "issue-01.md"
        text = lettering.read_text(encoding="utf-8")
        words = " ".join(["aaaaaaaaaa"] * 17)
        lettering.write_text(
            text.replace("TEST FIXTURE ONLY fake line two.", words, 1),
            encoding="utf-8",
        )
        for tool in ("publish_check.py", "publish_pack.py"):
            with self.subTest(tool=tool):
                result = self.run_tool(tool, "issue-01")
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, output)
                self.assertEqual(result.stderr, "", output)
                lines = [
                    line
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                self.assertGreaterEqual(
                    sum(
                        line.startswith("issue ready: FAIL:")
                        for line in lines
                    ),
                    2,
                    result.stdout,
                )
                self.assertIn(
                    "issue ready: FAIL: page images: not ready: "
                    "pages/issue-01/page-01.png: no bleed area:",
                    result.stdout,
                )
                self.assertIn(
                    "issue ready: FAIL: lettering: not ready: "
                    "lettering/issue-01.md: issue-01 page 1 panel 2: "
                    "Balloons text needs 9 lines",
                    result.stdout,
                )
                self.assertTrue(
                    lines[-1].startswith(
                        "PUBLISH: issue-01 not ready: page images: not ready:"
                    ),
                    result.stdout,
                )
                self.assertEqual(
                    len(
                        [
                            line
                            for line in lines
                            if line.startswith("PUBLISH:")
                        ]
                    ),
                    1,
                )
                self.assertNotIn(
                    "PUBLISH: issue-01 ready to ship", result.stdout
                )
                self.assertNotIn("Traceback", output)
                self.assertFalse(
                    (self.repo / "build" / "publish" / "issue-01").exists()
                )

    def test_ready_and_empty_exit_codes_are_unchanged(self):
        result = self.prepared_check_result()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertEqual(result.stderr, "", text)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        expected = [f"{step}: PASS" for step in STEP_NAMES]
        expected.append(
            "PUBLISH: issue-01 ready to ship (print pack, EPUB, reader)"
        )
        self.assertEqual(lines, expected, result.stdout)
        empty = self.base / "empty"
        self.make_repo(empty, with_issue=False)
        expected_empty = (
            "PUBLISH: nothing to ship (0 issues, 0 folders written)\n"
        )
        for script in ("publish_check.py", "publish_pack.py"):
            with self.subTest(script=script):
                result = self.run_tool(script, repo=empty)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertEqual(result.stdout, expected_empty)
                self.assertEqual(result.stderr, "")
                self.assertFalse((empty / "build").exists())

    def test_socket_guard_blocks_network_and_tools_work_under_it(self):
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
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertIn("network use is blocked", result.stdout)
        result = self.prepared_check_result()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertNotIn("network use is blocked", text)
        self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()
