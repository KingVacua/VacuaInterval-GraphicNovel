#!/usr/bin/env python3
"""Restore a book archive into a new or empty folder and verify each file.

Every file is checked against the archive manifest for size and sha256 before
anything is written. Paths that would leave the target folder are refused.
"""
import argparse
import hashlib
import json
import re
import stat
import sys
import tarfile
import zipfile
from pathlib import Path

MANIFEST_NAME = "manifest.json"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_MANIFEST_FILES = 10000
MAX_ARCHIVE_ENTRIES = 10000
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class RestoreError(Exception):
    """A plain refusal for the restore command."""


def safe_rel_path(raw):
    if not isinstance(raw, str) or not raw:
        return None
    if "\x00" in raw or "\\" in raw:
        return None
    if raw.startswith("/"):
        return None
    parts = raw.split("/")
    if any(part == ".." for part in parts):
        return None
    cleaned = [part for part in parts if part not in ("", ".")]
    if not cleaned:
        return None
    if any(len(part) >= 2 and part[1] == ":" for part in cleaned):
        return None
    return "/".join(cleaned)


class ArchiveReader:
    def __init__(self, path):
        self.path = path
        self.zip = None
        self.tar = None
        if zipfile.is_zipfile(path):
            try:
                self.zip = zipfile.ZipFile(path, "r")
            except (zipfile.BadZipFile, OSError) as exc:
                raise RestoreError("archive is not a valid .zip file") from exc
            self.kind = "zip"
            return
        try:
            self.tar = tarfile.open(path, "r:gz")
        except (tarfile.TarError, OSError) as exc:
            raise RestoreError(
                "archive is not a valid .tar.gz or .zip file"
            ) from exc
        self.kind = "tar"

    def entries(self):
        if self.kind == "zip":
            return iter(self.zip.infolist())
        return iter(self.tar)

    def close(self):
        if self.zip is not None:
            self.zip.close()
        if self.tar is not None:
            self.tar.close()

    def name(self, info):
        return info.filename if self.kind == "zip" else info.name

    def is_dir(self, info):
        if self.kind == "zip":
            return info.is_dir()
        return info.isdir()

    def is_regular(self, info):
        if self.kind == "zip":
            if info.is_dir():
                return False
            mode = stat.S_IFMT((info.external_attr >> 16) & 0xFFFF)
            return mode in (0, stat.S_IFREG)
        return info.isreg()

    def size(self, info):
        if self.kind == "zip":
            return info.file_size
        return info.size

    def chunks(self, info):
        if self.kind == "zip":
            with self.zip.open(info, "r") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    yield chunk
            return
        handle = self.tar.extractfile(info)
        if handle is None:
            raise RestoreError(f"cannot read archive member '{self.name(info)}'")
        with handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                yield chunk


def fail(message):
    print(f"Error: {message}")
    return 1


def read_limited(reader, info, limit):
    data = bytearray()
    for chunk in reader.chunks(info):
        if len(data) + len(chunk) > limit:
            raise RestoreError(
                f"manifest is too large (limit {limit} bytes)"
            )
        data.extend(chunk)
    return bytes(data)


def load_manifest(data):
    try:
        text = data.decode("utf-8")
        parsed = json.loads(text)
    except (UnicodeDecodeError, ValueError):
        raise RestoreError("manifest is not valid JSON")
    if not isinstance(parsed, dict):
        raise RestoreError("manifest is not valid: missing files list")
    unknown = sorted(set(parsed) - {"files"})
    if unknown:
        raise RestoreError(f"manifest has unknown field: {unknown[0]}")
    if not isinstance(parsed.get("files"), list):
        raise RestoreError("manifest is not valid: missing files list")
    if len(parsed["files"]) > MAX_MANIFEST_FILES:
        raise RestoreError(
            f"manifest has too many entries (limit {MAX_MANIFEST_FILES})"
        )
    entries = []
    seen = set()
    for index, item in enumerate(parsed["files"], start=1):
        if not isinstance(item, dict):
            raise RestoreError(f"manifest entry {index} is not an object")
        extra = sorted(set(item) - {"path", "size", "sha256"})
        if extra:
            raise RestoreError(
                f"manifest entry {index} has unknown field: {extra[0]}"
            )
        path = item.get("path")
        size = item.get("size")
        digest = item.get("sha256")
        if not isinstance(path, str) or not path:
            raise RestoreError(f"manifest entry {index} has no path")
        if (
            not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
        ):
            raise RestoreError(f"manifest entry {index} has a bad size")
        if size > MAX_FILE_BYTES:
            raise RestoreError(
                f"manifest entry {index} size is too large "
                f"(limit {MAX_FILE_BYTES} bytes)"
            )
        if not isinstance(digest, str) or not digest:
            raise RestoreError(f"manifest entry {index} has no sha256")
        if not SHA256_RE.fullmatch(digest):
            raise RestoreError(f"manifest entry {index} has a bad sha256")
        rel = safe_rel_path(path)
        if rel is None:
            raise RestoreError(f"unsafe path in manifest: {path}")
        if rel == MANIFEST_NAME:
            raise RestoreError(
                f"manifest must not list {MANIFEST_NAME} as a content file"
            )
        fold = rel.casefold()
        if fold in seen:
            raise RestoreError(f"duplicate path in manifest: {rel}")
        seen.add(fold)
        entries.append({"path": rel, "size": size, "sha256": digest})
    if not entries:
        raise RestoreError("archive has no content files")
    paths = [entry["path"] for entry in entries]
    if paths != sorted(paths):
        raise RestoreError("manifest paths are not sorted")
    total = sum(entry["size"] for entry in entries)
    if total > MAX_TOTAL_BYTES:
        raise RestoreError(
            f"manifest total size is too large (limit {MAX_TOTAL_BYTES} bytes)"
        )
    return entries


def check_target(target):
    if target.exists():
        if not target.is_dir():
            raise RestoreError(f"target '{target}' is not a folder")
        try:
            next(target.iterdir())
        except StopIteration:
            return
        raise RestoreError(f"target '{target}' is not empty")


def restore(archive_path, target):
    archive_path = Path(archive_path)
    target = Path(target)

    if not archive_path.is_file():
        return fail(f"archive '{archive_path}' is not found")
    try:
        check_target(target)
    except RestoreError as exc:
        return fail(str(exc))

    try:
        reader = ArchiveReader(archive_path)
    except RestoreError as exc:
        return fail(str(exc))

    try:
        problems = []
        manifest_infos = []
        archive_files = {}
        archive_dirs = set()
        archive_seen = {}
        unsupported_paths = set()
        for count, info in enumerate(reader.entries(), start=1):
            if count > MAX_ARCHIVE_ENTRIES:
                return fail(
                    f"archive has too many entries "
                    f"(limit {MAX_ARCHIVE_ENTRIES})"
                )
            raw = reader.name(info)
            rel = safe_rel_path(raw)
            if reader.is_dir(info):
                if rel is None:
                    problems.append(f"unsafe path in archive: {raw}")
                else:
                    archive_dirs.add(rel.casefold())
                continue
            if not reader.is_regular(info):
                if rel is None:
                    problems.append(f"unsafe path in archive: {raw}")
                else:
                    problems.append(f"unsupported archive entry: {raw}")
                    unsupported_paths.add(rel.casefold())
                continue
            if rel is None:
                problems.append(f"unsafe path in archive: {raw}")
                continue
            if rel == MANIFEST_NAME:
                manifest_infos.append(info)
                continue
            fold = rel.casefold()
            if fold in archive_seen:
                problems.append(f"duplicate file in archive: {rel}")
                continue
            archive_seen[fold] = rel
            archive_files[rel] = info

        if not manifest_infos:
            return fail(f"archive has no {MANIFEST_NAME}")
        if len(manifest_infos) > 1:
            return fail(f"archive has more than one {MANIFEST_NAME}")

        manifest_info = manifest_infos[0]
        if reader.size(manifest_info) > MAX_MANIFEST_BYTES:
            return fail(
                f"manifest is too large (limit {MAX_MANIFEST_BYTES} bytes)"
            )
        try:
            manifest_bytes = read_limited(
                reader, manifest_info, MAX_MANIFEST_BYTES
            )
            entries = load_manifest(manifest_bytes)
        except RestoreError as exc:
            return fail(str(exc))

        manifest_paths = {entry["path"] for entry in entries}
        for entry in entries:
            path = entry["path"]
            if path in archive_files:
                continue
            if path.casefold() in archive_dirs:
                problems.append(
                    f"archive directory conflicts with manifest file: {path}"
                )
            elif path.casefold() in unsupported_paths:
                continue
            else:
                problems.append(f"missing file in archive: {path}")
        for rel in sorted(archive_files):
            if rel not in manifest_paths:
                problems.append(f"file in archive is not in manifest: {rel}")
            if rel.casefold() in archive_dirs:
                problems.append(f"archive directory conflicts with file: {rel}")
        if problems:
            for problem in problems:
                print(f"Error: {problem}")
            return 1

        for entry in entries:
            info = archive_files[entry["path"]]
            size = 0
            digest = hashlib.sha256()
            limit = min(entry["size"], MAX_FILE_BYTES)
            for chunk in reader.chunks(info):
                size += len(chunk)
                digest.update(chunk)
                if size > limit:
                    break
            if size != entry["size"]:
                problems.append(
                    f"{entry['path']}: size {size} does not match manifest "
                    f"size {entry['size']}"
                )
            if digest.hexdigest() != entry["sha256"]:
                problems.append(
                    f"{entry['path']}: sha256 does not match manifest"
                )
        if problems:
            for problem in problems:
                print(f"Error: {problem}")
            return 1

        target_abs = target if target.is_absolute() else Path.cwd() / target
        target_resolved = target_abs.resolve()
        target_existed = target.exists()
        if not target_existed:
            target.mkdir(parents=True)
        created_files = []
        created_dirs = []
        try:
            for entry in entries:
                dest = target / entry["path"]
                dest_resolved = dest.resolve()
                try:
                    dest_resolved.relative_to(target_resolved)
                except ValueError as exc:
                    raise RestoreError(
                        f"unsafe path in manifest: {entry['path']}"
                    ) from exc
                missing_dirs = []
                parent = dest.parent
                while not parent.exists():
                    missing_dirs.append(parent)
                    parent = parent.parent
                dest.parent.mkdir(parents=True, exist_ok=True)
                created_dirs.extend(missing_dirs)
                info = archive_files[entry["path"]]
                created_files.append(dest)
                with dest.open("wb") as handle:
                    for chunk in reader.chunks(info):
                        handle.write(chunk)
        except BaseException:
            for path in reversed(created_files):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            for path in created_dirs:
                try:
                    path.rmdir()
                except OSError:
                    pass
            if not target_existed:
                try:
                    target.rmdir()
                except OSError:
                    pass
            raise
    except (RestoreError, OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
        return fail(str(exc))
    finally:
        reader.close()

    print(f"Restored {len(entries)} files to {target}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from",
        dest="archive",
        required=True,
        help="archive path ending with .tar.gz or .zip",
    )
    parser.add_argument(
        "--into",
        required=True,
        help="target folder; it must be empty or not exist",
    )
    args = parser.parse_args()
    try:
        return restore(args.archive, args.into)
    except Exception as exc:  # keep refusals to one plain line
        return fail(str(exc) or exc.__class__.__name__)


if __name__ == "__main__":
    sys.exit(main())
