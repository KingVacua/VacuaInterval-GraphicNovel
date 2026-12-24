"""Tests for scripts/book_backup.py and scripts/book_restore.py."""

import hashlib
import io
import json
import os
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


def write_zip_archive(path, items, dirs=()):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in items.items():
            archive.writestr(name, data)
        for name in dirs:
            info = zipfile.ZipInfo(name if name.endswith("/") else name + "/")
            info.external_attr = 0o40755 << 16
            archive.writestr(info, b"")


def read_tar_items(path):
    with tarfile.open(path, "r:gz") as archive:
        return {
            member.name: archive.extractfile(member).read()
            for member in archive.getmembers()
            if member.isreg()
        }


def write_tar_archive(path, items, extras=()):
    with tarfile.open(path, "w:gz") as archive:
        for name, data in items.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
        for name, kind, linkname in extras:
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = linkname
            archive.addfile(info)


def manifest_bytes(entries):
    return json.dumps({"files": entries}).encode("utf-8")


def entry_for(path, data):
    return {
        "path": path,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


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

    def test_restore_refuses_tar_symlink_and_hardlink_entries(self):
        base, root = make_book(self)
        archive = base / "backup.tar.gz"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = read_tar_items(archive)
        cases = (
            ("symlink", tarfile.SYMTYPE, str(base / "outside-link.txt")),
            ("hardlink", tarfile.LNKTYPE, "script/issue-01/script.md"),
        )
        for label, kind, linkname in cases:
            with self.subTest(kind=label):
                broken = base / f"{label}.tar.gz"
                write_tar_archive(
                    broken,
                    items,
                    extras=[("script/issue-01/link.md", kind, linkname)],
                )
                target = base / f"restored-{label}"
                result = run_script(
                    RESTORE,
                    ["--from", str(broken), "--into", str(target)],
                    base,
                )
                self.assertNotEqual(result.returncode, 0)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout + result.stderr)
                self.assertIn("unsupported archive entry", lines[0])
                self.assertFalse(target.exists())
                self.assertFalse((base / "outside-link.txt").exists())

    def test_restore_refuses_tar_special_entries_and_unsafe_paths(self):
        base, root = make_book(self)
        archive = base / "backup.tar.gz"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = read_tar_items(archive)
        special = (
            ("char", tarfile.CHRTYPE),
            ("block", tarfile.BLKTYPE),
            ("fifo", tarfile.FIFOTYPE),
        )
        for label, kind in special:
            with self.subTest(kind=label):
                broken = base / f"{label}.tar.gz"
                write_tar_archive(
                    broken,
                    items,
                    extras=[("script/issue-01/special", kind, "")],
                )
                target = base / f"restored-{label}"
                result = run_script(
                    RESTORE,
                    ["--from", str(broken), "--into", str(target)],
                    base,
                )
                self.assertNotEqual(result.returncode, 0)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout + result.stderr)
                self.assertIn("unsupported archive entry", lines[0])
                self.assertFalse(target.exists())
        unsafe = (
            ("absolute", str(base / "abs-escape.txt")),
            ("dotdot", "./../escape.txt"),
        )
        for label, bad_name in unsafe:
            with self.subTest(path=label):
                broken = base / f"{label}.tar.gz"
                bad_items = dict(items)
                bad_items[bad_name] = b"bad"
                write_tar_archive(broken, bad_items)
                target = base / f"restored-{label}"
                result = run_script(
                    RESTORE,
                    ["--from", str(broken), "--into", str(target)],
                    base,
                )
                self.assertNotEqual(result.returncode, 0)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout + result.stderr)
                self.assertIn("unsafe path in archive", lines[0])
                self.assertFalse(target.exists())
                self.assertFalse((base / "abs-escape.txt").exists())
                self.assertFalse((base / "escape.txt").exists())

    def test_restore_refuses_zip_normalized_duplicate_and_directory_conflict(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = zip_items(archive)
        dot_items = dict(items)
        dot_items["./script/issue-01/script.md"] = dot_items[
            "script/issue-01/script.md"
        ]
        case_items = dict(items)
        case_items["Script/issue-01/script.md"] = case_items[
            "script/issue-01/script.md"
        ]
        back_items = dict(items)
        back_items["script\\issue-01\\script.md"] = back_items[
            "script/issue-01/script.md"
        ]
        dir_items = dict(items)
        dir_items.pop("script/issue-01/script.md")
        dir_both_items = dict(items)
        cases = (
            ("dot-slash", dot_items, (), "duplicate file in archive"),
            ("case", case_items, (), "duplicate file in archive"),
            ("backslash", back_items, (), "unsafe path in archive"),
            (
                "dir-conflict",
                dir_items,
                ("script/issue-01/script.md/",),
                "directory conflicts",
            ),
            (
                "dir-and-file",
                dir_both_items,
                ("script/issue-01/script.md/",),
                "directory conflicts",
            ),
        )
        for label, case_items, dirs, needle in cases:
            with self.subTest(case=label):
                broken = base / f"{label}.zip"
                write_zip_archive(broken, case_items, dirs=dirs)
                target = base / f"restored-{label}"
                result = run_script(
                    RESTORE,
                    ["--from", str(broken), "--into", str(target)],
                    base,
                )
                self.assertNotEqual(result.returncode, 0)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout + result.stderr)
                self.assertIn(needle, lines[0])
                self.assertFalse(target.exists())

    def test_restore_refuses_manifest_lies(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = "script/issue-01/script.md"
            data = b"alpha\n"
            good = entry_for(path, data)
            second_path = "script/issue-02/script.md"
            second = entry_for(second_path, b"beta\n")
            bad_type = dict(good)
            bad_type["size"] = "1"
            unknown = dict(good)
            unknown["mode"] = 420
            upper = dict(good)
            upper["sha256"] = upper["sha256"].upper()
            short = dict(good)
            short["sha256"] = short["sha256"][:32]
            negative = dict(good)
            negative["size"] = -1
            cases = (
                (
                    "missing",
                    {
                        path: data,
                        "manifest.json": manifest_bytes(
                            [good, entry_for("script/missing.md", b"x")]
                        ),
                    },
                    "missing file in archive",
                ),
                (
                    "extra",
                    {
                        path: data,
                        "script/extra.md": b"x",
                        "manifest.json": manifest_bytes([good]),
                    },
                    "not in manifest",
                ),
                (
                    "bad-type",
                    {path: data, "manifest.json": manifest_bytes([bad_type])},
                    "bad size",
                ),
                (
                    "unknown-field",
                    {
                        path: data,
                        "manifest.json": manifest_bytes([unknown]),
                    },
                    "unknown field",
                ),
                (
                    "empty",
                    {"manifest.json": manifest_bytes([])},
                    "no content files",
                ),
                (
                    "unsorted",
                    {
                        path: data,
                        second_path: b"beta\n",
                        "manifest.json": manifest_bytes([second, good]),
                    },
                    "not sorted",
                ),
                (
                    "duplicate",
                    {
                        path: data,
                        "manifest.json": manifest_bytes([good, good]),
                    },
                    "duplicate path",
                ),
                (
                    "upper-hash",
                    {path: data, "manifest.json": manifest_bytes([upper])},
                    "bad sha256",
                ),
                (
                    "short-hash",
                    {path: data, "manifest.json": manifest_bytes([short])},
                    "bad sha256",
                ),
                (
                    "negative-size",
                    {
                        path: data,
                        "manifest.json": manifest_bytes([negative]),
                    },
                    "bad size",
                ),
            )
            for label, archive_items, needle in cases:
                with self.subTest(case=label):
                    broken = base / f"{label}.zip"
                    write_zip_archive(broken, archive_items)
                    target = base / f"restored-{label}"
                    result = run_script(
                        RESTORE,
                        ["--from", str(broken), "--into", str(target)],
                        base,
                    )
                    self.assertNotEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    lines = result.stdout.strip().splitlines()
                    self.assertEqual(len(lines), 1, result.stdout + result.stderr)
                    self.assertIn(needle, lines[0])
                    self.assertFalse(target.exists())

    def test_restore_refuses_oversized_manifest_archive_and_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            entries = [
                {
                    "path": f"script/f{i}.md",
                    "size": 0,
                    "sha256": "0" * 64,
                }
                for i in range(100000)
            ]
            huge = base / "huge.tar.gz"
            write_tar_archive(
                huge,
                {"manifest.json": json.dumps({"files": entries}).encode("utf-8")},
            )
            target = base / "restored-huge"
            result = run_script(
                RESTORE, ["--from", str(huge), "--into", str(target)], base
            )
            self.assertNotEqual(result.returncode, 0)
            lines = result.stdout.strip().splitlines()
            self.assertEqual(len(lines), 1, result.stdout + result.stderr)
            self.assertTrue(
                "too large" in lines[0] or "too many" in lines[0], lines[0]
            )
            self.assertFalse(target.exists())

            many_items = {
                f"script/f{i}.md": b"" for i in range(10001)
            }
            many_items["manifest.json"] = manifest_bytes(
                [entry_for("script/f0.md", b"")]
            )
            many = base / "many.zip"
            write_zip_archive(many, many_items)
            target = base / "restored-many"
            result = run_script(
                RESTORE, ["--from", str(many), "--into", str(target)], base
            )
            self.assertNotEqual(result.returncode, 0)
            lines = result.stdout.strip().splitlines()
            self.assertEqual(len(lines), 1, result.stdout + result.stderr)
            self.assertIn("too many", lines[0])
            self.assertFalse(target.exists())

            data = b"abc"
            big_manifest = manifest_bytes(
                [
                    {
                        "path": "script/issue-01/script.md",
                        "size": 10**12,
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                ]
            )
            big = base / "big.zip"
            write_zip_archive(
                big,
                {
                    "script/issue-01/script.md": data,
                    "manifest.json": big_manifest,
                },
            )
            target = base / "restored-big"
            result = run_script(
                RESTORE, ["--from", str(big), "--into", str(target)], base
            )
            self.assertNotEqual(result.returncode, 0)
            lines = result.stdout.strip().splitlines()
            self.assertEqual(len(lines), 1, result.stdout + result.stderr)
            self.assertIn("too large", lines[0])
            self.assertFalse(target.exists())

    def test_restore_hash_failure_leaves_target_untouched(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        run_script(BACKUP, ["--out", str(archive)], root).check_returncode()
        items = zip_items(archive)
        manifest = json.loads(items["manifest.json"].decode("utf-8"))
        self.assertGreaterEqual(len(manifest["files"]), 3)
        third = manifest["files"][2]["path"]
        data = items[third]
        items[third] = bytes([data[0] ^ 1]) + data[1:]
        broken = base / "broken.zip"
        write_zip_archive(broken, items)
        missing_target = base / "restored-missing"
        result = run_script(
            RESTORE,
            ["--from", str(broken), "--into", str(missing_target)],
            base,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sha256 does not match manifest", result.stdout)
        self.assertFalse(missing_target.exists())
        empty_target = base / "restored-empty"
        empty_target.mkdir()
        result = run_script(
            RESTORE,
            ["--from", str(broken), "--into", str(empty_target)],
            base,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(empty_target.rglob("*")), [])

    def test_backup_refuses_existing_output_without_force(self):
        base, root = make_book(self)
        archive = base / "backup.zip"
        archive.write_bytes(b"old archive\n")
        result = run_script(BACKUP, ["--out", str(archive)], root)
        self.assertNotEqual(result.returncode, 0)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        self.assertIn("already exists", lines[0])
        self.assertIn("--force", lines[0])
        self.assertEqual(archive.read_bytes(), b"old archive\n")
        result = run_script(
            BACKUP, ["--out", str(archive), "--force"], root
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(result.stdout.strip().splitlines()), 1)
        with zipfile.ZipFile(archive) as zip_archive:
            names = zip_archive.namelist()
        self.assertIn("manifest.json", names)
        self.assertIn("roles.json", names)

    def test_backup_unreadable_source_leaves_no_archive(self):
        if os.geteuid() == 0:
            self.skipTest("root can read chmod 000 files")
        base, root = make_book(self)
        source = root / "script" / "issue-01" / "script.md"
        source.chmod(0)
        self.addCleanup(source.chmod, 0o644)
        archive = base / "backup.zip"
        result = run_script(BACKUP, ["--out", str(archive)], root)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        self.assertIn("Error:", lines[0])
        self.assertFalse(archive.exists())
        self.assertEqual(list(base.glob(".backup*")), [])

    def test_backup_skips_content_symlinks_and_refuses_roles_symlink(self):
        base, root = make_book(self)
        outside = base / "outside.txt"
        outside.write_text("outside\n", encoding="utf-8")
        (root / "script" / "issue-01" / "link.md").symlink_to(outside)
        (root / "panels" / "linked-panels").symlink_to(
            root / "panels" / "issue-01"
        )
        archive = base / "backup.zip"
        result = run_script(BACKUP, ["--out", str(archive)], root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        items = zip_items(archive)
        self.assertNotIn("script/issue-01/link.md", items)
        self.assertFalse(
            any(name.startswith("panels/linked-panels/") for name in items)
        )
        self.assertNotIn("outside.txt", items)
        base2, root2 = make_book(self)
        roles = root2 / "roles.json"
        real = base2 / "real-roles.json"
        shutil.copy2(roles, real)
        roles.unlink()
        roles.symlink_to(real)
        archive2 = base2 / "backup.zip"
        result = run_script(BACKUP, ["--out", str(archive2)], root2)
        self.assertNotEqual(result.returncode, 0)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        self.assertIn("symlink", lines[0])
        self.assertFalse(archive2.exists())

    def test_tampered_byte_makes_roundtrip_check_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "scripts").mkdir(parents=True)
            for name in (
                "book_backup.py",
                "book_restore.py",
                "backup_roundtrip_check.py",
                "safe_write.py",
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
