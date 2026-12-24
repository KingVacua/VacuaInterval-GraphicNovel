#!/usr/bin/env python3
"""Make one archive of the book's working files and a manifest.

The archive holds the content folders that exist (script/, panels/, lettering/
and story-bible/) plus roles.json. It does not include .git, caches or files
outside those paths. The manifest records each file path, size and sha256.
"""
import argparse
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import safe_write  # noqa: E402

CONTENT_FOLDERS = ("script", "panels", "lettering", "story-bible")
ROLES_FILE = "roles.json"
MANIFEST_NAME = "manifest.json"
SKIP_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
}
SKIP_SUFFIXES = {".pyc", ".pyo"}


class BackupError(Exception):
    """A plain refusal for the backup command."""


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def collect_files(root):
    files = []
    for folder in CONTENT_FOLDERS:
        base = root / folder
        if base.is_symlink() or not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in SKIP_NAMES and not (current / name).is_symlink()
            )
            for name in sorted(filenames):
                path = current / name
                if path.is_symlink() or not path.is_file():
                    continue
                if name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIXES:
                    continue
                rel = path.relative_to(root).as_posix()
                files.append((rel, path))

    roles = root / ROLES_FILE
    if roles.is_symlink():
        raise BackupError(f"{ROLES_FILE} is a symlink; refusing to copy it")
    if not roles.is_file():
        raise BackupError(f"{ROLES_FILE} is missing")
    files.append((ROLES_FILE, roles))
    files.sort(key=lambda item: item[0])
    return files


def archive_format(out):
    name = out.name.lower()
    if name.endswith(".zip"):
        return "zip"
    if name.endswith(".tar.gz"):
        return "tar.gz"
    raise BackupError("output file must end with .tar.gz or .zip")


def check_output_path(out, root, force=False):
    out_path = out if out.is_absolute() else Path.cwd() / out
    out_resolved = out_path.resolve()
    root_resolved = root.resolve()
    if out_path.exists() and out_path.is_dir():
        raise BackupError(f"output path '{out}' is a folder")
    for folder in CONTENT_FOLDERS:
        folder_resolved = (root_resolved / folder).resolve()
        try:
            out_resolved.relative_to(folder_resolved)
        except ValueError:
            continue
        raise BackupError(
            f"output path '{out}' is inside copied folder '{folder}/'"
        )
    if out_resolved == (root_resolved / ROLES_FILE).resolve():
        raise BackupError(f"output path '{out}' must not overwrite {ROLES_FILE}")
    if out_path.exists() and not force:
        raise BackupError(
            f"output path '{out}' already exists; use --force to overwrite"
        )
    return out_path


def build_manifest(files):
    entries = []
    total = 0
    for rel, path in files:
        size = path.stat().st_size
        total += size
        entries.append(
            {"path": rel, "size": size, "sha256": sha256_file(path)}
        )
    data = json.dumps({"files": entries}, indent=2) + "\n"
    return data.encode("utf-8"), len(files), total


def write_zip(out, files, manifest_bytes):
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST_NAME, manifest_bytes)
        for rel, path in files:
            archive.write(path, rel)


def write_tar_gz(out, files, manifest_bytes):
    with tarfile.open(out, "w:gz") as archive:
        info = tarfile.TarInfo(MANIFEST_NAME)
        info.size = len(manifest_bytes)
        info.mode = 0o644
        info.mtime = 0
        archive.addfile(info, io.BytesIO(manifest_bytes))
        for rel, path in files:
            archive.add(path, arcname=rel, recursive=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        required=True,
        help="archive path ending with .tar.gz or .zip",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing archive file",
    )
    args = parser.parse_args()

    root = Path(".").resolve()
    try:
        out = Path(args.out)
        fmt = archive_format(out)
        out_path = check_output_path(out, root, args.force)
        files = collect_files(root)
        manifest_bytes, count, total = build_manifest(files)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        def write_archive(temp_path):
            if fmt == "zip":
                write_zip(temp_path, files, manifest_bytes)
            else:
                write_tar_gz(temp_path, files, manifest_bytes)

        safe_write.write_with(
            out_path.parent,
            out_path,
            write_archive,
            mode=0o600,
            preserve_mode=False,
        )
    except BackupError as exc:
        print(f"Error: {exc}")
        return 1
    except (OSError, ValueError) as exc:
        print(f"Error: backup failed: {exc}")
        return 1

    print(f"Backup: {count} files, {total} bytes, {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
