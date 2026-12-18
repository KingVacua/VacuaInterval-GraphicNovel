"""Tests for scripts/book_backup.py and scripts/book_restore.py."""

import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKUP = REPO / "scripts" / "book_backup.py"
RESTORE = REPO / "scripts" / "book_restore.py"
ROUNDTRIP = REPO / "scripts" / "backup_roundtrip_check.py"

SKIP_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def make_book(testcase):
    temp = tempfile.TemporaryDirectory()
    testcase.addCleanup(temp.cleanup)
    base = Path(temp.name)
    root = base / "book"
    root.mkdir()
    roles = {
        "roles": {
            "founder": {"title": "Owner", "perms": ["*"]},
            "writer": {"title": "Writer", "perms": ["script.write"]},
        },
        "members": {"KingVacua": {"role": "founder"}},
    }
    (root / "roles.json").write_text(json.dumps(roles), encoding="utf-8")
    script_dir = root / "script" / "issue-01"
    script_dir.mkdir(parents=True)
    (script_dir / "script.md").write_text(
        "# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT\n\n"
        "Status: outline\n",
        encoding="utf-8",
    )
    panel_dir = root / "panels" / "issue-01"
    panel_dir.mkdir(parents=True)
    (panel_dir / "issue-01_p01_inks.png").write_bytes(
        b"\x89PNG\r\n\x1a\nTEST FIXTURE ONLY panel placeholder\n\x00\x01\xff"
    )
    (root / "lettering").mkdir()
    (root / "lettering" / "issue-01.md").write_text(
        "# Lettering: issue-01\n\n"
        "## Page 1\n### Panel 1\n"
        "- Balloons: TEST FIXTURE ONLY fake line.\n",
        encoding="utf-8",
    )
    (root / "story-bible").mkdir()
    (root / "story-bible" / "README.md").write_text(
        "# TEST FIXTURE ONLY story bible placeholder\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text("outside\n", encoding="utf-8")
    (root / "notes.txt").write_text("outside\n", encoding="utf-8")
    cache = root / "script" / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"cache")
    git_dir = root / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("[core]\n", encoding="utf-8")
    return base, root


def run_script(script, args, cwd):
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def content_files(root):
    files = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        parts = path.relative_to(root).parts
        if any(part in SKIP_NAMES for part in parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        if rel == "roles.json" or parts[0] in (
            "script",
            "panels",
            "lettering",
            "story-bible",
        ):
            files[rel] = path
    return files


def zip_items(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def write_zip_items(path, items):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in items.items():
            archive.writestr(name, data)


class TestBookBackup(unittest.TestCase):
    def test_backup_and_restore_roundtrip_identical(self):
        base, root = make_book(self)
        expected = content_files(root)
        total = sum(path.stat().st_size for path in expected.values())

        for suffix in (".zip", ".tar.gz"):
            with self.subTest(suffix=suffix):
                archive = base / f"backup{suffix}"
                result = run_script(BACKUP, ["--out", str(archive)], root)
                self.assertEqual(
                    result.returncode, 0, result.stdout + result.stderr
                )
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn(f"{len(expected)} files", lines[0])
                self.assertIn(f"{total} bytes", lines[0])
                self.assertIn(str(archive), lines[0])

                if suffix == ".zip":
                    with zipfile.ZipFile(archive) as zip_archive:
                        names = zip_archive.namelist()
                        manifest = json.loads(
                            zip_archive.read("manifest.json").decode("utf-8")
                        )
                else:
                    with tarfile.open(archive, "r:gz") as tar_archive:
                        names = tar_archive.getnames()
                        manifest = json.loads(
                            tar_archive.extractfile("manifest.json")
                            .read()
                            .decode("utf-8")
                        )

                manifest_paths = [
                    entry["path"] for entry in manifest["files"]
                ]
                self.assertEqual(manifest_paths, sorted(expected))
                self.assertEqual(
                    sorted(
                        name for name in names if name != "manifest.json"
                    ),
                    sorted(expected),
                )
                for entry in manifest["files"]:
                    path = root / entry["path"]
                    self.assertEqual(entry["size"], path.stat().st_size)
                    self.assertEqual(
                        entry["sha256"],
                        hashlib.sha256(path.read_bytes()).hexdigest(),
                    )
                for bad in (
                    ".git/config",
                    "script/__pycache__/x.pyc",
                    "README.md",
                    "notes.txt",
                ):
                    self.assertNotIn(bad, names)

                restored = base / f"restored{suffix.replace('.', '_')}"
                if suffix == ".tar.gz":
                    restored.mkdir()
                result = run_script(
                    RESTORE,
                    ["--from", str(archive), "--into", str(restored)],
                    base,
                )
                self.assertEqual(
                    result.returncode, 0, result.stdout + result.stderr
                )
                actual = content_files(restored)
                self.assertEqual(sorted(actual), sorted(expected))
                for rel in expected:
                    self.assertEqual(
                        actual[rel].read_bytes(),
                        expected[rel].read_bytes(),
                        rel,
                    )
                self.assertFalse((restored / "manifest.json").exists())

    def test_backup_refuses_output_inside_copied_folder(self):
        base, root = make_book(self)
        cases = (
            (["--out", "script/out.zip"], root / "script" / "out.zip"),
            (
                ["--out", "panels/issue-01/out.tar.gz"],
                root / "panels" / "issue-01" / "out.tar.gz",
            ),
        )
        for args, target in cases:
            with self.subTest(args=args):
                result = run_script(BACKUP, args, root)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("inside copied folder", result.stdout)
                self.assertEqual(len(result.stdout.strip().splitlines()), 1)
                self.assertFalse(target.exists())

    def test_restore_missing_file_in_archive_fails(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = zip_items(archive)
        items.pop("lettering/issue-01.md")
        broken = base / "broken.zip"
        write_zip_items(broken, items)
        target = base / "restored"
        result = run_script(
            RESTORE, ["--from", str(broken), "--into", str(target)], base
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing file", result.stdout)
        self.assertIn("lettering/issue-01.md", result.stdout)
        self.assertFalse(target.exists())

    def test_restore_changed_byte_fails(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = zip_items(archive)
        data = items["script/issue-01/script.md"]
        items["script/issue-01/script.md"] = bytes([data[0] ^ 1]) + data[1:]
        broken = base / "broken.zip"
        write_zip_items(broken, items)
        target = base / "restored"
        result = run_script(
            RESTORE, ["--from", str(broken), "--into", str(target)], base
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sha256 does not match manifest", result.stdout)
        self.assertIn("script/issue-01/script.md", result.stdout)
        self.assertFalse(target.exists())

    def test_restore_size_mismatch_fails(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = zip_items(archive)
        items["lettering/issue-01.md"] += b"x"
        broken = base / "broken.zip"
        write_zip_items(broken, items)
        target = base / "restored"
        result = run_script(
            RESTORE, ["--from", str(broken), "--into", str(target)], base
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("size", result.stdout)
        self.assertIn("does not match manifest size", result.stdout)
        self.assertIn("sha256 does not match manifest", result.stdout)
        self.assertFalse(target.exists())

    def test_restore_refuses_traversal_and_absolute_manifest_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for bad in ("../escape.txt", str(base / "abs-escape.txt")):
                with self.subTest(path=bad):
                    data = b"bad"
                    manifest = json.dumps(
                        {
                            "files": [
                                {
                                    "path": bad,
                                    "size": len(data),
                                    "sha256": hashlib.sha256(data).hexdigest(),
                                }
                            ]
                        }
                    ).encode("utf-8")
                    archive = base / "bad.zip"
                    write_zip_items(
                        archive, {"manifest.json": manifest, bad: data}
                    )
                    target = base / "restored"
                    result = run_script(
                        RESTORE,
                        ["--from", str(archive), "--into", str(target)],
                        base,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("unsafe path", result.stdout)
                    self.assertIn(bad, result.stdout)
                    self.assertFalse(target.exists())
                    self.assertFalse((base / "escape.txt").exists())
                    self.assertFalse((base / "abs-escape.txt").exists())

    def test_restore_refuses_unsafe_archive_member(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = zip_items(archive)
        items["../escape.txt"] = b"bad"
        broken = base / "broken.zip"
        write_zip_items(broken, items)
        target = base / "restored"
        result = run_script(
            RESTORE, ["--from", str(broken), "--into", str(target)], base
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsafe path in archive", result.stdout)
        self.assertIn("../escape.txt", result.stdout)
        self.assertFalse(target.exists())
        self.assertFalse((base / "escape.txt").exists())

    def test_restore_refuses_missing_or_bad_manifest(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = zip_items(archive)
        cases = []
        missing = dict(items)
        missing.pop("manifest.json")
        cases.append(("missing", missing))
        bad_json = dict(items)
        bad_json["manifest.json"] = b"not json\n"
        cases.append(("bad json", bad_json))
        bad_shape = dict(items)
        bad_shape["manifest.json"] = json.dumps({"nope": []}).encode("utf-8")
        cases.append(("bad shape", bad_shape))
        for label, case_items in cases:
            with self.subTest(case=label):
                broken = base / "broken.zip"
                write_zip_items(broken, case_items)
                target = base / "restored"
                result = run_script(
                    RESTORE,
                    ["--from", str(broken), "--into", str(target)],
                    base,
                )
                self.assertNotEqual(result.returncode, 0)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn("manifest", lines[0].lower())
                self.assertFalse(target.exists())

    def test_restore_refuses_archive_with_no_content_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = base / "empty.zip"
            write_zip_items(
                archive,
                {
                    "manifest.json": json.dumps({"files": []}).encode("utf-8")
                },
            )
            target = base / "restored"
            result = run_script(
                RESTORE, ["--from", str(archive), "--into", str(target)], base
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(result.stdout.strip().splitlines()), 1)
            self.assertIn("no content files", result.stdout)
            self.assertFalse(target.exists())

    def test_restore_refuses_non_empty_target(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        target = base / "restored"
        target.mkdir()
        (target / "keep.txt").write_text("keep\n", encoding="utf-8")
        result = run_script(
            RESTORE, ["--from", str(archive), "--into", str(target)], base
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not empty", result.stdout)
        self.assertEqual(
            sorted(path.name for path in target.iterdir()), ["keep.txt"]
        )
        self.assertEqual(
            (target / "keep.txt").read_text(encoding="utf-8"), "keep\n"
        )

    def test_tampered_byte_makes_roundtrip_check_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "scripts").mkdir(parents=True)
            for name in (
                "book_backup.py",
                "book_restore.py",
                "backup_roundtrip_check.py",
            ):
                shutil.copy2(REPO / "scripts" / name, repo / "scripts" / name)
            shutil.copy2(REPO / "roles.json", repo / "roles.json")
            restore_script = repo / "scripts" / "book_restore.py"
            text = restore_script.read_text(encoding="utf-8")
            needle = "                    handle.write(chunk)\n"
            self.assertIn(needle, text)
            restore_script.write_text(
                text.replace(
                    needle,
                    "                    handle.write("
                    "bytes([chunk[0] ^ 1]) + chunk[1:] if chunk else "
                    "chunk)\n",
                ),
                encoding="utf-8",
            )
            result = run_script(
                repo / "scripts" / "backup_roundtrip_check.py", [], repo
            )
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("FAIL", result.stdout)
            self.assertIn("changed file", result.stdout)
            self.assertNotIn("PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
