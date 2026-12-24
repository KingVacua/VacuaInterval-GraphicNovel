#!/usr/bin/env python3
"""Check one issue or all issues, then write one complete publish folder.

Usage:
  python scripts/publish_pack.py issue-01
  python scripts/publish_pack.py
  python scripts/publish_pack.py --help

It runs the same ship steps as publish_check.py and stops before writing when
any step fails. When every step passes it writes build/publish/<issue>/ with
the handoff folder contents, unacceptable.epub, reader.html and a one-page
ship-note.txt that names every file and its size. The whole folder has a
400 MB cap. Files are staged in a hidden temp folder beside the target and
swapped into place in one step; temp files are cleared on failure and an old
folder is restored byte-for-byte. It makes no network calls.
"""
import itertools
import os
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402
import publish_check  # noqa: E402
import safe_write  # noqa: E402

MAX_PACK_BYTES = 400 * 1024 * 1024
PACK_DIR_REL = Path("build") / "publish"
NOTE_NAME = "ship-note.txt"
RESERVED_NAMES = (NOTE_NAME, "unacceptable.epub", "reader.html")
_SWAP_SEQUENCE = itertools.count()


class PackError(Exception):
    """One plain refusal line naming the problem."""


def format_byte_cap(value):
    value = int(value)
    if value >= 1024 * 1024 and value % (1024 * 1024) == 0:
        return f"{value // (1024 * 1024)} MB"
    if value >= 1024 and value % 1024 == 0:
        return f"{value // 1024} KB"
    return f"{value} bytes"


def print_usage():
    print(
        "Usage: python scripts/publish_pack.py [issue]\n"
        "\n"
        "Run the real ship steps, then write build/publish/<issue>/ with\n"
        "the handoff files, the EPUB, the reader HTML and ship-note.txt.\n"
        "Print one line per step and a final PUBLISH line. An empty repo\n"
        "prints 'PUBLISH: nothing to ship (0 issues, 0 folders written)'.\n"
        "  issue  issue name such as issue-01 (optional)\n"
    )


def target_rel_for(issue):
    return PACK_DIR_REL / issue


def validate_output_path(root, issue):
    """Refuse an unwritable, non-folder or symlinked publish destination."""
    rel = target_rel_for(issue)
    shown = rel.as_posix()
    build_rel = Path("build")
    if panel_spec.has_symlink_component(root, build_rel):
        raise PackError(
            f"cannot write {shown}: build/: path is a symlink; refusing to "
            "write through it"
        )
    build_path = root / build_rel
    if build_path.exists():
        if not build_path.is_dir():
            raise PackError(f"cannot write {shown}: parent path is not a folder")
        if (build_path.stat().st_mode & 0o222) == 0:
            raise PackError(f"cannot write {shown}: folder is read-only")
    else:
        try:
            mode = root.stat().st_mode
        except OSError:
            mode = 0
        if (mode & 0o222) == 0:
            raise PackError(f"cannot write {shown}: folder is read-only")
    pub_rel = PACK_DIR_REL
    if panel_spec.has_symlink_component(root, pub_rel):
        raise PackError(
            f"cannot write {shown}: build/publish: path is a symlink; "
            "refusing to write through it"
        )
    pub_path = root / pub_rel
    if pub_path.exists():
        if not pub_path.is_dir():
            raise PackError(f"cannot write {shown}: parent path is not a folder")
        if (pub_path.stat().st_mode & 0o222) == 0:
            raise PackError(f"cannot write {shown}: folder is read-only")
        if panel_spec.is_unreadable_dir(pub_path):
            raise PackError(
                f"cannot write {shown}: cannot read folder: permission denied"
            )
    if panel_spec.has_symlink_component(root, rel):
        raise PackError(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise PackError(f"cannot write {shown}: path is outside the repository")
    target = root / rel
    if target.exists():
        if not target.is_dir():
            raise PackError(f"cannot write {shown}: path is not a folder")
        if (target.stat().st_mode & 0o222) == 0:
            raise PackError(f"cannot write {shown}: folder is read-only")
        if panel_spec.is_unreadable_dir(target):
            raise PackError(
                f"cannot write {shown}: cannot read folder: permission denied"
            )
        try:
            children = sorted(target.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise PackError(
                f"cannot write {shown}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for child in children:
            child_rel = rel / child.name
            child_shown = child_rel.as_posix()
            if child.is_symlink() or panel_spec.has_symlink_component(
                root, child_rel
            ):
                raise PackError(
                    f"cannot write {child_shown}: path is a symlink; "
                    "refusing to write through it"
                )
            try:
                child_mode = child.stat().st_mode
            except OSError as exc:
                raise PackError(
                    f"cannot write {child_shown}: "
                    f"{exc.strerror or 'cannot stat'}"
                ) from None
            if child.is_dir():
                if (child_mode & 0o222) == 0:
                    raise PackError(
                        f"cannot write {child_shown}: folder is read-only"
                    )
            elif child.is_file():
                if (child_mode & 0o222) == 0:
                    raise PackError(
                        f"cannot write {child_shown}: file is read-only"
                    )
            else:
                raise PackError(
                    f"cannot write {child_shown}: not a regular file"
                )


def validate_source_guards(root, issue):
    rels = (
        Path("build") / "handoff" / issue,
        Path("build") / "unacceptable.epub",
        Path("build") / "reader.html",
    )
    for rel in rels:
        if panel_spec.has_symlink_component(root, rel):
            raise PackError(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )


def _source_file_bytes(root, rel):
    if panel_spec.has_symlink_component(root, rel):
        raise PackError(
            f"{rel.as_posix()}: path is a symlink; refusing to read outside "
            "the repo"
        )
    path = root / rel
    if not path.exists():
        raise PackError(f"{rel.as_posix()} is not found")
    if not path.is_file():
        raise PackError(f"{rel.as_posix()}: not a regular file")
    try:
        info = path.stat()
    except OSError as exc:
        raise PackError(
            f"{rel.as_posix()}: cannot read: {exc.strerror or 'cannot read'}"
        ) from None
    if (info.st_mode & 0o444) == 0:
        raise PackError(f"{rel.as_posix()}: cannot read: permission denied")
    return path, info.st_size


def _handoff_files(root, issue):
    rel = Path("build") / "handoff" / issue
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise PackError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise PackError(f"{shown}/: folder is missing")
    if not path.is_dir():
        raise PackError(f"{shown}: not a folder")
    if panel_spec.is_unreadable_dir(path):
        raise PackError(f"{shown}: cannot read folder: permission denied")
    try:
        children = sorted(path.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise PackError(
            f"{shown}: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    files = []
    for child in children:
        child_rel = rel / child.name
        if child.is_symlink() or panel_spec.has_symlink_component(
            root, child_rel
        ):
            raise PackError(
                f"{child_rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not child.is_file():
            raise PackError(
                f"{child_rel.as_posix()}: not a regular file"
            )
        try:
            info = child.stat()
        except OSError as exc:
            raise PackError(
                f"{child_rel.as_posix()}: cannot read: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        if (info.st_mode & 0o444) == 0:
            raise PackError(
                f"{child_rel.as_posix()}: cannot read: permission denied"
            )
        files.append((child.name, child, info.st_size))
    return files


def build_ship_note(issue, entries):
    """Return (note_bytes, total_bytes) with the note's own size included."""
    sizes = {name: size for name, _path, size in entries}
    sizes[NOTE_NAME] = 0
    text = b""
    for _round in range(64):
        lines = [f"Ship note: {issue}", "Files:"]
        for name in sorted(sizes):
            lines.append(f"- {name}: {sizes[name]} bytes")
        total = sum(sizes.values())
        lines.append(f"Total: {len(sizes)} files, {total} bytes")
        text = ("\n".join(lines) + "\n").encode("utf-8")
        if len(text) == sizes[NOTE_NAME]:
            return text, sum(sizes.values())
        sizes[NOTE_NAME] = len(text)
    raise PackError("cannot build ship-note.txt: size did not settle")


def collect_pack_entries(root, issue):
    entries = _handoff_files(root, issue)
    names = {name for name, _path, _size in entries}
    for name in RESERVED_NAMES:
        if name in names:
            raise PackError(
                f"cannot pack {target_rel_for(issue).as_posix()}: handoff "
                f"file name collides: {name}"
            )
    epub_rel = Path("build") / "unacceptable.epub"
    reader_rel = Path("build") / "reader.html"
    epub_path, epub_size = _source_file_bytes(root, epub_rel)
    reader_path, reader_size = _source_file_bytes(root, reader_rel)
    entries.append(("unacceptable.epub", epub_path, epub_size))
    entries.append(("reader.html", reader_path, reader_size))
    names.update(("unacceptable.epub", "reader.html"))
    if len(names) != len(entries):
        raise PackError(
            f"cannot pack {target_rel_for(issue).as_posix()}: duplicate file "
            "name"
        )
    for name, _path, _size in entries:
        if (
            not name
            or name in (".", "..")
            or "/" in name
            or "\\" in name
            or any(ord(char) < 32 for char in name)
        ):
            raise PackError(
                f"cannot pack {target_rel_for(issue).as_posix()}: unsafe "
                f"file name: {name!r}"
            )
    note_data, total_bytes = build_ship_note(issue, entries)
    entries.append((NOTE_NAME, None, len(note_data)))
    return entries, note_data, total_bytes


def _write_file_bytes(path, data):
    safe_write.write_bytes(
        path.parent, path, data, mode=0o644, preserve_mode=False
    )


def _copy_file(source, destination, limit=None, shown=""):
    try:
        source_size = os.path.getsize(source)
    except OSError:
        source_size = None
    if limit is not None and source_size is not None and source_size > limit:
        raise PackError(
            f"{shown}: file is too large: {source_size} bytes; cap is "
            f"{format_byte_cap(limit)}"
        )

    def copy_into(temp_path):
        written = 0
        with open(source, "rb") as reader, open(temp_path, "wb") as writer:
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if limit is not None and written > limit:
                    raise PackError(
                        f"{shown}: file is too large: more than "
                        f"{format_byte_cap(limit)}; cap is "
                        f"{format_byte_cap(limit)}"
                    )
                writer.write(chunk)
            writer.flush()

    safe_write.write_with(
        destination.parent,
        destination,
        copy_into,
        mode=0o644,
        preserve_mode=False,
    )


def pack_issue(root, issue, max_bytes=MAX_PACK_BYTES):
    """Write build/publish/<issue>/ through a temp folder and one swap."""
    validate_output_path(root, issue)
    try:
        publish_check.cleanup_stale_publish_temps(root, [issue])
    except publish_check.PublishError as exc:
        raise PackError(str(exc)) from None
    validate_source_guards(root, issue)
    entries, note_data, total_bytes = collect_pack_entries(root, issue)
    rel = target_rel_for(issue)
    shown = rel.as_posix()
    oversized = [
        (name, size)
        for name, source, size in entries
        if source is not None and size > max_bytes
    ]
    if oversized:
        name, size = oversized[0]
        raise PackError(
            f"{shown}/{name}: file is too large: {size} bytes; cap is "
            f"{format_byte_cap(max_bytes)}"
        )
    if total_bytes > max_bytes:
        raise PackError(
            f"{shown}: folder is too large: {total_bytes} bytes; cap is "
            f"{format_byte_cap(max_bytes)}"
        )
    parent = root / PACK_DIR_REL
    created_dirs = []
    temp_dir = None
    backup = None
    moved_old = False
    target = root / rel
    try:
        missing = []
        current = parent
        while current != root and not current.exists():
            missing.append(current)
            current = current.parent
        for directory in reversed(missing):
            try:
                directory.mkdir()
            except OSError as exc:
                reason = exc.strerror or str(exc) or "cannot write"
                raise PackError(f"cannot write {shown}: {reason}") from None
            created_dirs.append(directory)
        try:
            temp_dir = Path(
                tempfile.mkdtemp(
                    prefix=f".{issue}.", suffix=".tmp", dir=str(parent)
                )
            )
        except OSError as exc:
            reason = exc.strerror or str(exc) or "cannot write"
            raise PackError(f"cannot write {shown}: {reason}") from None
        for name, source, _size in entries:
            destination = temp_dir / name
            try:
                if source is None:
                    _write_file_bytes(destination, note_data)
                else:
                    _copy_file(
                        source,
                        destination,
                        limit=max_bytes,
                        shown=f"{shown}/{name}",
                    )
            except OSError as exc:
                reason = exc.strerror or str(exc) or "cannot write"
                raise PackError(
                    f"cannot write {shown}/{name}: {reason}"
                ) from None
        try:
            staged = sorted(
                (path.name, path.stat().st_size)
                for path in temp_dir.iterdir()
            )
        except OSError as exc:
            raise PackError(
                f"cannot write {shown}: {exc.strerror or 'cannot read temp'}"
            ) from None
        expected = sorted((name, size) for name, _source, size in entries)
        if staged != expected:
            for name, size in expected:
                actual = dict(staged).get(name, -1)
                if actual != size:
                    raise PackError(
                        f"cannot write {shown}/{name}: size changed while "
                        f"packing (expected {size} bytes, got {actual})"
                    )
            raise PackError(f"cannot write {shown}: packed file list differs")
        try:
            if target.exists():
                backup = parent / (
                    f".{issue}.old-{os.getpid()}-{next(_SWAP_SEQUENCE)}.tmp"
                )
                os.replace(target, backup)
                moved_old = True
            os.replace(temp_dir, target)
            temp_dir = None
            if backup is not None:
                backup_shown = (PACK_DIR_REL / backup.name).as_posix()
                if not _remove_tree(backup):
                    raise PackError(
                        f"cannot clean stale temp {backup_shown}: "
                        "cannot remove"
                    )
                backup = None
        except OSError as exc:
            if moved_old and backup is not None and backup.exists() and not target.exists():
                try:
                    os.replace(backup, target)
                    moved_old = False
                    backup = None
                except OSError:
                    pass
            reason = exc.strerror or str(exc) or "cannot write"
            raise PackError(f"cannot write {shown}: {reason}") from None
    finally:
        if temp_dir is not None:
            _remove_tree(temp_dir)
        if moved_old and backup is not None and backup.exists() and target.exists():
            _remove_tree(backup)
        if not target.exists():
            for directory in reversed(created_dirs):
                try:
                    directory.rmdir()
                except OSError:
                    pass
    return len(entries), total_bytes


def _remove_tree(path):
    import shutil

    target = Path(path)

    def force(func, name, _exc):
        try:
            os.chmod(name, 0o700)
            func(name)
        except OSError:
            pass

    try:
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.exists():
            shutil.rmtree(target, onerror=force)
    except OSError:
        pass
    return not (target.exists() or target.is_symlink())


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = publish_check.parse_args(argv)
        if args["help"]:
            print_usage()
            return 0
        root = Path(".")
        issues = publish_check.select_issues(root, args["issue"])
        if not issues:
            print("PUBLISH: nothing to ship (0 issues, 0 folders written)")
            return 0
        timeout = publish_check.configured_timeout()
        for issue in issues:
            publish_check.validate_input_guards(root, issue)
            validate_output_path(root, issue)
            validate_source_guards(root, issue)
            publish_check.validate_step_output_guards(root, issue)
        publish_check.cleanup_stale_publish_temps(root, issues)
        multi = len(issues) > 1
        evaluated = []
        any_failed = False
        for issue in issues:
            results, ok, reason = publish_check.check_issue(
                root, issue, timeout
            )
            evaluated.append((issue, results, ok, reason))
            if not ok:
                any_failed = True
        if any_failed:
            for issue, results, ok, reason in evaluated:
                publish_check.print_results(issue, results, multi)
                print(publish_check.final_line(issue, ok, reason))
            return 1
        packed = []
        for issue, results, _ok, _reason in evaluated:
            file_count, total_bytes = pack_issue(root, issue)
            packed.append((issue, results, file_count, total_bytes))
        for issue, results, file_count, total_bytes in packed:
            publish_check.print_results(issue, results, multi)
            print(
                f"PACK: build/publish/{issue} written "
                f"({file_count} files, {total_bytes} bytes)"
            )
            print(publish_check.final_line(issue, True))
        return 0
    except (PackError, publish_check.PublishError) as exc:
        print(f"Error: {publish_check.plain_text(exc)}")
        return 1
    except OSError as exc:
        print(
            "Error: "
            + publish_check.plain_text(
                exc.strerror or str(exc) or "publish pack failed"
            )
        )
        return 1
    except Exception as exc:
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
