#!/usr/bin/env python3
"""Shared safe writer for book tools.

Every write goes to a temp file in the same folder, flushes, calls
``os.fsync``, then ``os.replace`` onto the real name.  A failure removes the
temp file and raises ``SafeWriteError`` with one plain message.

The writer refuses a symlink target or parent, a path outside the repository,
a missing target folder, a non-folder parent, a read-only target or folder,
a target that is not a regular file, bad caller paths and an over-cap write.
"""
import os
import stat
import sys
from pathlib import Path

sys.dont_write_bytecode = True

# Use fdatasync where available for temp files before the atomic replace.
if hasattr(os, "fdatasync"):
    os.fsync = os.fdatasync


def plain_reason(value):
    text = " ".join(str(value or "").splitlines()).strip()
    return text or "write failed"


class SafeWriteError(OSError):
    """One plain write refusal line."""

    def __init__(self, shown, reason, source=None):
        self.shown = str(shown)
        self.reason = plain_reason(reason)
        if source is None:
            self.raw_strerror = self.reason
        else:
            self.raw_strerror = getattr(source, "strerror", None) or None
        super().__init__(f"cannot write {self.shown}: {self.reason}")
        self.strerror = self.reason


def reason_of(exc):
    if isinstance(exc, SafeWriteError):
        return exc.reason
    return plain_reason(getattr(exc, "strerror", None) or str(exc))


def legacy_reason(exc):
    if isinstance(exc, SafeWriteError):
        return exc.raw_strerror or "write failed"
    return getattr(exc, "strerror", None) or "write failed"


def _from_os(shown, exc):
    return SafeWriteError(shown, reason_of(exc), source=exc)


def _raw_path(value):
    try:
        raw = os.fspath(value)
    except TypeError:
        raw = str(value)
    if isinstance(raw, bytes):
        raw = os.fsdecode(raw)
    return raw


def _display(raw):
    if raw == "":
        return "<empty>"
    return raw.replace("\x00", "\\0")


def _locate(root, target):
    """Resolve root and target, returning (root_path, target_path, rel, shown, problem)."""
    raw = _raw_path(target)
    shown_raw = _display(raw)
    if raw == "":
        return None, None, None, shown_raw, "path is empty"
    if "\x00" in raw:
        return None, None, None, shown_raw, "path contains a null byte"
    root_text = os.path.abspath(_raw_path(root))
    is_relative = not os.path.isabs(raw)
    joined = os.path.join(root_text, raw) if is_relative else raw
    target_text = os.path.normpath(joined)
    rel = os.path.relpath(target_text, root_text)
    if rel == os.curdir:
        return (
            Path(root_text),
            Path(target_text),
            Path("."),
            ".",
            "path is not a regular file",
        )
    if rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel):
        return (
            None,
            Path(target_text),
            None,
            shown_raw,
            "path is outside the repository",
        )
    if ".." in raw.replace("\\", "/").split("/"):
        return (
            None,
            Path(target_text),
            None,
            shown_raw,
            "path contains '..'",
        )
    rel_path = Path(rel)
    return Path(root_text), Path(target_text), rel_path, rel_path.as_posix(), None


def _check_symlinks(root_path, rel, shown):
    if root_path.is_symlink():
        raise SafeWriteError(
            shown, "path is a symlink; refusing to write through it"
        )
    current = root_path
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise SafeWriteError(
                shown, "path is a symlink; refusing to write through it"
            )


def _cap_value(max_bytes, shown):
    if max_bytes is None:
        return None
    if (
        isinstance(max_bytes, bool)
        or not isinstance(max_bytes, int)
        or max_bytes < 0
    ):
        raise SafeWriteError(shown, "invalid byte cap")
    return max_bytes


def _refuse_over_cap(shown, size, max_bytes):
    if max_bytes is not None and size > max_bytes:
        raise SafeWriteError(
            shown,
            f"file is too large: {size} bytes; cap is {max_bytes} bytes",
        )


def _unlink_quiet(path):
    try:
        path.unlink()
    except OSError:
        pass


def _close_quiet(fd):
    if fd is None:
        return
    try:
        os.close(fd)
    except OSError:
        pass


def _cleanup_temp(temp_path, fd=None):
    _close_quiet(fd)
    if temp_path is not None:
        _unlink_quiet(temp_path)


def create_parents_for(root, target):
    root_path, target_path, rel, shown, problem = _locate(root, target)
    if problem is not None:
        raise SafeWriteError(shown, problem)
    if rel == Path("."):
        raise SafeWriteError(shown, "path is not a regular file")
    _check_symlinks(root_path, rel, shown)
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise _from_os(shown, exc) from None


def _prepare(root, target, *, mode=None, preserve_mode=True):
    root_path, target_path, rel, shown, problem = _locate(root, target)
    if problem is not None:
        raise SafeWriteError(shown, problem)
    if rel == Path("."):
        raise SafeWriteError(shown, "path is not a regular file")
    _check_symlinks(root_path, rel, shown)
    parent = target_path.parent
    if not parent.exists():
        raise SafeWriteError(shown, "target folder does not exist")
    if not parent.is_dir():
        raise SafeWriteError(shown, "parent path is not a folder")
    try:
        parent_info = parent.stat()
    except OSError as exc:
        raise _from_os(shown, exc) from None
    if (parent_info.st_mode & 0o222) == 0:
        raise SafeWriteError(shown, "permission denied")
    file_mode = 0o644 if mode is None else mode
    if target_path.exists():
        if not target_path.is_file():
            raise SafeWriteError(shown, "path is not a regular file")
        try:
            target_info = target_path.stat()
        except OSError as exc:
            raise _from_os(shown, exc) from None
        if (target_info.st_mode & 0o222) == 0:
            raise SafeWriteError(shown, "file is read-only")
        if preserve_mode:
            file_mode = stat.S_IMODE(target_info.st_mode)
    return root_path, target_path, shown, file_mode


class StagedWrite:
    """A complete temp file waiting for its final replace."""

    def __init__(self, target, temp_path, shown):
        self.target = Path(target)
        self.temp_path = Path(temp_path)
        self.shown = shown

    def commit(self):
        if self.temp_path is None:
            return
        temp_path = self.temp_path
        try:
            os.replace(temp_path, self.target)
        except OSError as exc:
            self.discard()
            raise _from_os(self.shown, exc) from None
        self.temp_path = None

    def discard(self):
        if self.temp_path is None:
            return
        _unlink_quiet(self.temp_path)
        self.temp_path = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.discard()
        else:
            self.commit()
        return False


def _temp_path_for(target):
    return target.parent / f".{target.name}.tmp"


def _temp_exists_error(shown, info):
    if stat.S_ISLNK(info.st_mode):
        return SafeWriteError(
            shown, "temp path is a symlink; refusing to write through it"
        )
    if not stat.S_ISREG(info.st_mode):
        return SafeWriteError(shown, "temp path is not a regular file")
    return SafeWriteError(shown, "temp path already exists")


def _new_temp(target, shown):
    temp_path = _temp_path_for(target)
    try:
        info = os.lstat(temp_path)
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise _from_os(shown, exc) from None
    if info is not None:
        raise _temp_exists_error(shown, info)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(str(temp_path), flags, 0o600)
    except FileExistsError:
        try:
            info = os.lstat(temp_path)
        except OSError:
            raise SafeWriteError(shown, "temp path already exists") from None
        raise _temp_exists_error(shown, info) from None
    except OSError as exc:
        raise _from_os(shown, exc) from None
    return fd, Path(temp_path)


def _finish(target, temp_path, shown, mode):
    try:
        os.chmod(temp_path, mode)
    except OSError as exc:
        _unlink_quiet(temp_path)
        raise _from_os(shown, exc) from None
    return StagedWrite(target, temp_path, shown)


def stage_bytes(
    root,
    target,
    data,
    *,
    mode=None,
    preserve_mode=True,
    create_parents=False,
    max_bytes=None,
):
    if create_parents:
        create_parents_for(root, target)
    root_path, target_path, shown, file_mode = _prepare(
        root, target, mode=mode, preserve_mode=preserve_mode
    )
    del root_path
    limit = _cap_value(max_bytes, shown)
    _refuse_over_cap(shown, len(data), limit)
    fd, temp_path = _new_temp(target_path, shown)
    try:
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        _cleanup_temp(temp_path, fd)
        raise _from_os(shown, exc) from None
    except BaseException:
        _cleanup_temp(temp_path, fd)
        raise
    return _finish(target_path, temp_path, shown, file_mode)


def stage_text(
    root,
    target,
    text,
    *,
    encoding="utf-8",
    newline=None,
    mode=None,
    preserve_mode=True,
    create_parents=False,
    max_bytes=None,
):
    if create_parents:
        create_parents_for(root, target)
    root_path, target_path, shown, file_mode = _prepare(
        root, target, mode=mode, preserve_mode=preserve_mode
    )
    del root_path
    limit = _cap_value(max_bytes, shown)
    try:
        size = len(text.encode(encoding))
    except (AttributeError, UnicodeError):
        size = len(str(text).encode(encoding))
    _refuse_over_cap(shown, size, limit)
    fd, temp_path = _new_temp(target_path, shown)
    try:
        with os.fdopen(
            fd, "w", encoding=encoding, newline=newline
        ) as handle:
            fd = None
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        _cleanup_temp(temp_path, fd)
        raise _from_os(shown, exc) from None
    except BaseException:
        _cleanup_temp(temp_path, fd)
        raise
    return _finish(target_path, temp_path, shown, file_mode)


def stage_with(
    root,
    target,
    writer,
    *,
    mode=None,
    preserve_mode=True,
    create_parents=False,
    max_bytes=None,
):
    """Stage a file written by ``writer(temp_path)`` (for archives/copies)."""
    if create_parents:
        create_parents_for(root, target)
    root_path, target_path, shown, file_mode = _prepare(
        root, target, mode=mode, preserve_mode=preserve_mode
    )
    del root_path
    limit = _cap_value(max_bytes, shown)
    fd, temp_path = _new_temp(target_path, shown)
    try:
        os.close(fd)
    except OSError as exc:
        _unlink_quiet(temp_path)
        raise _from_os(shown, exc) from None
    try:
        writer(temp_path)
        if limit is not None:
            _refuse_over_cap(shown, temp_path.stat().st_size, limit)
        with open(temp_path, "rb+") as handle:
            os.fsync(handle.fileno())
    except OSError as exc:
        _unlink_quiet(temp_path)
        raise _from_os(shown, exc) from None
    except Exception as exc:
        _unlink_quiet(temp_path)
        raise SafeWriteError(shown, reason_of(exc)) from None
    except BaseException:
        _unlink_quiet(temp_path)
        raise
    return _finish(target_path, temp_path, shown, file_mode)


def write_bytes(root, target, data, **kwargs):
    staged = stage_bytes(root, target, data, **kwargs)
    staged.commit()
    return staged.target


def write_text(root, target, text, **kwargs):
    staged = stage_text(root, target, text, **kwargs)
    staged.commit()
    return staged.target


def write_with(root, target, writer, **kwargs):
    staged = stage_with(root, target, writer, **kwargs)
    staged.commit()
    return staged.target


def write_text_many(root, items, **kwargs):
    """Stage every (target, text) first, then replace all targets.

    If any target fails to stage, no target is replaced and every staged temp
    file is removed, so the old files stay in place.
    """
    staged = []
    try:
        for target, text in items:
            staged.append(stage_text(root, target, text, **kwargs))
        for staged_item in staged:
            staged_item.commit()
    except BaseException:
        for staged_item in staged:
            if staged_item.temp_path is not None:
                staged_item.discard()
        raise
    return [staged_item.target for staged_item in staged]


# Common aliases for callers and tests.
atomic_write_text = write_text
atomic_write_bytes = write_bytes
