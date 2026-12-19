"""Tests for scripts/canon_drift_check.py with local archive fixtures."""

import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
DRIFT = SCRIPTS / "canon_drift_check.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import canon_sources_check as SOURCES  # noqa: E402

BOOK_REPO = "KingVacua/VacuaInterval"
CANON_REPO = "KingVacua/VacuaInterval-Canon"
BOOK_PREFIX = "VacuaInterval-main"
CANON_PREFIX = "VacuaInterval-Canon-main"

ENV_KEYS = (
    "VACUAINTERVAL_ARCHIVE_URL",
    "CANON_ARCHIVE_URL",
    "PYTHONHASHSEED",
    "PYTHONDONTWRITEBYTECODE",
)


def pinned_keys():
    keys = []
    for repo in sorted(SOURCES.REPOS):
        for path in sorted(SOURCES.REPOS[repo]["paths"]):
            keys.append(f"{repo}/{path}")
    return sorted(keys)


class DriftFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b44-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "repo"
        (self.root / "docs").mkdir(parents=True)
        self.outside = self.base / "outside"
        self.outside.mkdir()
        self.book_zip = self.base / "book.zip"
        self.canon_zip = self.base / "canon.zip"
        self.write_archives()

    def archive_bytes(self, prefix, paths, overrides=None):
        files = {path: f"v1 content for {path}\n".encode("utf-8") for path in paths}
        for path, content in (overrides or {}).items():
            if content is None:
                files.pop(path, None)
            elif isinstance(content, bytes):
                files[path] = content
            else:
                files[path] = content.encode("utf-8")
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for path in sorted(files):
                archive.writestr(f"{prefix}/{path}", files[path])
        return data.getvalue()

    def write_archives(self, book_overrides=None, canon_overrides=None):
        self.book_zip.write_bytes(
            self.archive_bytes(
                BOOK_PREFIX,
                SOURCES.REPOS[BOOK_REPO]["paths"],
                book_overrides,
            )
        )
        self.canon_zip.write_bytes(
            self.archive_bytes(
                CANON_PREFIX,
                SOURCES.REPOS[CANON_REPO]["paths"],
                canon_overrides,
            )
        )

    def run_drift(self, args=(), env_extra=None, cwd=None, seed=None):
        env = os.environ.copy()
        for key in ENV_KEYS:
            env.pop(key, None)
        env["VACUAINTERVAL_ARCHIVE_URL"] = self.book_zip.as_uri()
        env["CANON_ARCHIVE_URL"] = self.canon_zip.as_uri()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env_extra:
            env.update(env_extra)
        if seed is not None:
            env["PYTHONHASHSEED"] = seed
        return subprocess.run(
            [sys.executable, str(DRIFT), *args],
            cwd=cwd or self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def assert_plain_error(self, result, needle=None):
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(result.stderr.strip(), "", combined)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, combined)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])
        self.assertNotIn("usage:", combined.lower())
        self.assertNotIn(str(self.base), result.stdout)
        if needle is not None:
            self.assertIn(needle, lines[0])

    @property
    def baseline(self):
        return self.root / "docs" / "CANON-BASELINE.json"

    def make_baseline(self):
        result = self.run_drift(("--update",))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.strip(), "", result.stderr)
        self.assertTrue(self.baseline.is_file())
        return json.loads(self.baseline.read_text(encoding="utf-8"))

    def temp_files(self):
        return sorted(
            path.name
            for path in (self.root / "docs").iterdir()
            if path.name.startswith(".CANON-BASELINE.")
        )


class TestCanonDriftCheck(DriftFixture):
    def test_no_drift_passes_and_read_only_when_not_updating(self):
        data = self.make_baseline()
        self.assertEqual(list(data), sorted(data))
        self.assertEqual(
            set(data) - {"generated_at", "source_urls"},
            set(pinned_keys()),
        )
        self.assertRegex(data["generated_at"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(
            set(data["source_urls"]), {BOOK_REPO, CANON_REPO}
        )
        for key in pinned_keys():
            self.assertRegex(data[key], r"^[0-9a-f]{64}$")
        before = self.baseline.read_bytes()
        (self.root / "docs").chmod(0o555)
        self.baseline.chmod(0o444)
        self.addCleanup(lambda: (self.root / "docs").chmod(0o755))
        self.addCleanup(lambda: self.baseline.chmod(0o644))
        result = self.run_drift()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "No canon drift\n")
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.baseline.read_bytes(), before)
        self.assertEqual(self.temp_files(), [])

    def test_changed_reports_plain_line_and_keeps_baseline(self):
        self.make_baseline()
        before = self.baseline.read_bytes()
        key = f"{BOOK_REPO}/canon/BRAIN.md"
        self.write_archives({key.split("/", 2)[2]: "changed upstream\n"})
        result = self.run_drift()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, f"Changed: {key}\n")
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.baseline.read_bytes(), before)

    def test_added_reports_path_absent_from_baseline(self):
        data = self.make_baseline()
        key = f"{CANON_REPO}/README.md"
        removed = data.pop(key)
        self.assertRegex(removed, r"^[0-9a-f]{64}$")
        self.baseline.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        result = self.run_drift()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, f"Added: {key}\n")
        self.assertEqual(result.stderr, "")

    def test_removed_reports_extra_baseline_path(self):
        data = self.make_baseline()
        key = f"{BOOK_REPO}/canon/OLD-STALE.md"
        data[key] = "a" * 64
        self.baseline.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        result = self.run_drift()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, f"Removed: {key}\n")
        self.assertEqual(result.stderr, "")

    def test_missing_upstream_fails_and_refuses_update(self):
        self.make_baseline()
        before = self.baseline.read_bytes()
        key = f"{CANON_REPO}/BOUNDARIES.md"
        self.write_archives(
            canon_overrides={"BOUNDARIES.md": None}
        )
        result = self.run_drift()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout, f"Missing upstream: {key}\n")
        self.assertEqual(result.stderr, "")
        result = self.run_drift(("--update",))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout, f"Missing upstream: {key}\n")
        self.assertEqual(self.baseline.read_bytes(), before)
        self.assertEqual(self.temp_files(), [])

    def test_corrupt_archive_is_one_plain_error(self):
        self.make_baseline()
        before = self.baseline.read_bytes()
        self.book_zip.write_bytes(b"PK\x03\x04not a real archive")
        result = self.run_drift()
        self.assert_plain_error(result, "repo archive is not usable")
        self.assertNotIn(str(self.base), result.stdout)
        self.assertEqual(self.baseline.read_bytes(), before)

    def test_unreachable_archive_is_one_plain_error(self):
        self.make_baseline()
        before = self.baseline.read_bytes()
        missing = self.base / "missing-book.zip"
        for url in (missing.as_uri(), "http://[bad"):
            with self.subTest(url=url):
                result = self.run_drift(
                    env_extra={"VACUAINTERVAL_ARCHIVE_URL": url}
                )
                self.assert_plain_error(result, "KingVacua/VacuaInterval")
                self.assertNotIn(str(self.base), result.stdout)
                self.assertEqual(self.baseline.read_bytes(), before)

    def test_oversized_archive_is_one_plain_error(self):
        self.make_baseline()
        before = self.baseline.read_bytes()
        huge = self.base / "huge.zip"
        limit = 64 * 1024 * 1024
        with huge.open("wb") as handle:
            handle.truncate(limit + 1)
        result = self.run_drift(
            env_extra={"VACUAINTERVAL_ARCHIVE_URL": huge.as_uri()}
        )
        self.assert_plain_error(result, "too large")
        self.assertNotIn(str(self.base), result.stdout)
        self.assertEqual(self.baseline.read_bytes(), before)

    def test_bad_arguments_are_one_plain_error(self):
        secret = self.base / "secret-local-path"
        cases = (
            ("--bad\n\x01flag",),
            ("a" * 5000,),
            (str(secret),),
            ("--update", "--update"),
            ("--root", "x"),
        )
        for args in cases:
            with self.subTest(args=args[:1]):
                result = self.run_drift(args)
                self.assert_plain_error(result)
                self.assertLess(len(result.stdout), 300)
                self.assertNotIn("\x01", result.stdout)
                self.assertFalse(self.baseline.exists())
        result = self.run_drift(("--help",))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Usage:", result.stdout)

    def test_baseline_not_written_without_update(self):
        result = self.run_drift()
        self.assert_plain_error(result, "docs/CANON-BASELINE.json")
        self.assertFalse(self.baseline.exists())
        self.make_baseline()
        before = self.baseline.read_bytes()
        key = f"{BOOK_REPO}/canon/BRAIN.md"
        self.write_archives({"canon/BRAIN.md": "changed upstream\n"})
        result = self.run_drift()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, f"Changed: {key}\n")
        self.assertEqual(self.baseline.read_bytes(), before)

    def test_baseline_atomic_write_keeps_old_on_failure(self):
        spec = importlib.util.spec_from_file_location(
            "canon_drift_check_test", str(DRIFT)
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        old = b"old baseline\n"
        self.baseline.write_bytes(old)
        payload = {
            "generated_at": "2026-12-19",
            "source_urls": {
                BOOK_REPO: "https://example.invalid/book.zip",
                CANON_REPO: "https://example.invalid/canon.zip",
            },
            f"{BOOK_REPO}/canon/BRAIN.md": "b" * 64,
        }
        seen = []
        real_replace = os.replace

        def recording_replace(src, dst):
            seen.append((Path(src), Path(dst)))
            self.assertEqual(Path(src).parent, self.root / "docs")
            self.assertTrue(
                Path(src).name.startswith(".CANON-BASELINE.")
            )
            real_replace(src, dst)

        with mock.patch.object(
            module.os, "replace", side_effect=recording_replace
        ):
            module.write_baseline_atomic(self.root, payload)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], self.baseline)
        self.assertEqual(json.loads(self.baseline.read_text()), payload)
        self.assertEqual(self.temp_files(), [])

        self.baseline.write_bytes(old)
        with mock.patch.object(
            module.os, "replace", side_effect=OSError("disk full")
        ):
            with self.assertRaises(module.DriftError):
                module.write_baseline_atomic(self.root, payload)
        self.assertEqual(self.baseline.read_bytes(), old)
        self.assertEqual(self.temp_files(), [])

    def test_symlinked_baseline_is_refused(self):
        target = self.outside / "CANON-BASELINE.json"
        target.write_text("outside\n", encoding="utf-8")
        self.baseline.symlink_to(target)
        result = self.run_drift()
        self.assert_plain_error(result, "symlink")
        self.assertEqual(target.read_text(encoding="utf-8"), "outside\n")
        result = self.run_drift(("--update",))
        self.assert_plain_error(result, "symlink")
        self.assertEqual(target.read_text(encoding="utf-8"), "outside\n")
        self.assertEqual(self.temp_files(), [])

        repo2 = self.base / "repo2"
        outside2 = self.base / "outside2"
        outside2.mkdir()
        repo2.mkdir()
        (repo2 / "docs").symlink_to(outside2)
        result = self.run_drift(cwd=repo2)
        self.assert_plain_error(result, "symlink")
        outside_baseline = outside2 / "CANON-BASELINE.json"
        self.assertFalse(outside_baseline.exists())

    def test_bad_baseline_json_types_and_missing_fields(self):
        urls = {
            BOOK_REPO: "https://example.invalid/book.zip",
            CANON_REPO: "https://example.invalid/canon.zip",
        }
        valid = {
            "generated_at": "2026-12-19",
            "source_urls": urls,
        }
        cases = {
            "invalid json": "{",
            "top level list": "[]",
            "missing generated_at": json.dumps(
                {"source_urls": urls}
            ),
            "missing source_urls": json.dumps(
                {"generated_at": "2026-12-19"}
            ),
            "generated_at wrong type": json.dumps(
                {"generated_at": 20261219, "source_urls": urls}
            ),
            "generated_at bad date": json.dumps(
                {"generated_at": "2026-13-99", "source_urls": urls}
            ),
            "source_urls wrong type": json.dumps(
                {"generated_at": "2026-12-19", "source_urls": []}
            ),
            "missing canon url": json.dumps(
                {
                    "generated_at": "2026-12-19",
                    "source_urls": {BOOK_REPO: urls[BOOK_REPO]},
                }
            ),
            "hash wrong type": json.dumps(
                {
                    **valid,
                    f"{BOOK_REPO}/canon/BRAIN.md": 123,
                }
            ),
            "hash wrong shape": json.dumps(
                {
                    **valid,
                    f"{BOOK_REPO}/canon/BRAIN.md": "abc",
                }
            ),
            "unknown key": json.dumps({**valid, "other": "x"}),
        }
        for label, text in cases.items():
            with self.subTest(label=label):
                self.baseline.write_text(text, encoding="utf-8")
                result = self.run_drift()
                self.assert_plain_error(result, "CANON-BASELINE.json")
        duplicate = (
            '{"generated_at": "2026-12-19", '
            '"generated_at": "2026-12-19", '
            '"source_urls": '
            + json.dumps(urls)
            + "}"
        )
        self.baseline.write_text(duplicate, encoding="utf-8")
        result = self.run_drift()
        self.assert_plain_error(result, "duplicate key")

    def test_output_is_deterministic_under_hash_seeds(self):
        data = self.make_baseline()
        key_removed = f"{BOOK_REPO}/canon/OLD-STALE.md"
        data[key_removed] = "c" * 64
        key_added = f"{CANON_REPO}/README.md"
        del data[key_added]
        self.baseline.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        key_changed = f"{BOOK_REPO}/canon/BRAIN.md"
        self.write_archives({"canon/BRAIN.md": "changed upstream\n"})
        first = self.run_drift(seed="1")
        second = self.run_drift(seed="987654")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.stderr, second.stderr)
        self.assertEqual(
            first.stdout.splitlines(),
            [
                f"Changed: {key_changed}",
                f"Added: {key_added}",
                f"Removed: {key_removed}",
            ],
        )
        first_update = self.run_drift(("--update",), seed="1")
        self.assertEqual(
            first_update.returncode, 0,
            first_update.stdout + first_update.stderr,
        )
        baseline_one = self.baseline.read_bytes()
        second_update = self.run_drift(("--update",), seed="987654")
        self.assertEqual(
            second_update.returncode, 0,
            second_update.stdout + second_update.stderr,
        )
        self.assertEqual(self.baseline.read_bytes(), baseline_one)


if __name__ == "__main__":
    unittest.main()
