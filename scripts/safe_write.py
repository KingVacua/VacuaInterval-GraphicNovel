#!/usr/bin/env python3
"""Shared safe writer for book tools.

Every write goes to a temp file in the same folder, flushes, calls
``os.fsync``, then ``os.replace`` onto the real name.  A failure removes the
temp file and raises ``SafeWriteError`` with one plain message.

The writer refuses a symlink target or parent, a path outside the repository,
a missing target folder, a non-folder parent, a read-only target or folder,
and a target that is not a regular file.
"""
import os
import stat
import sys
import tempfile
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
        self.shown = shown
        self.reason = plain_reason(reason)
        if source is None:
            self.raw_strerror = self.reason
        else:
            self.raw_strerror = getattr(source, "strerror", None) or None
        super().__init__(f"cannot write {shown}: {self.reason}")
        self.strerror = self.reason


def reason_of(exc):
    if isinstance(exc, SafeWriteError):
        return exc.reason
    return plain_reason(exc.strerror or str(exc))


def legacy_reason(exc):
    if isinstance(exc, SafeWriteError):
        return exc.raw_strerror or "write failed"
    return exc.strerror or "write failed"


def _from_os(shown, exc):
    return SafeWriteError(shown, reason_of(exc), source=exc)


def create_parents_for(root, target):
    root_path, target_path, rel, problem = _outside(root, target)
    if rel is None:
        shown = Path(os.fspath(target)).as_posix()
        raise SafeWriteError(shown, problem)
    if rel == Path("."):
        raise SafeWriteError(rel.as_posix(), "path is not a regular file")
    current = root_path
    for part in rel.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise SafeWriteError(
                rel.as_posix(),
                "path is a symlink; refusing to write through it",
            )
    target_path.parent.mkdir(parents=True, exist_ok=True)


def _outside(root, target):
    root_text = os.path.abspath(os.fspath(root))
    target_text = os.fspath(target)
    if not os.path.isabs(target_text):
        target_text = os.path.join(root_text, target_text)
    target_text = os.path.normpath(target_text)
    rel = os.path.relpath(target_text, root_text)
    if rel == os.curdir:
        return None, Path(target_text), Path("."), "path is not a regular file"
    if rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel):
        return None, Path(target_text), None, "path is outside the repository"
    return Path(root_text), Path(target_text), Path(rel), None


def _prepare(root, target, *, mode=None, preserve_mode=True):
    root_path, target_path, rel, problem = _outside(root, target)
    if rel is None:
        shown = Path(os.fspath(target)).as_posix()
        raise SafeWriteError(shown, problem)
    shown = rel.as_posix()
    if rel == Path("."):
        raise SafeWriteError(shown, "path is not a regular file")
    current = root_path
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise SafeWriteError(
                shown, "path is a symlink; refusing to write through it"
            )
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
        try:
            self.temp_path.unlink()
        except OSError:
            pass
        self.temp_path = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.discard()
        else:
            self.commit()
        return False


def _new_temp(target, shown):
    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
        )
    except OSError as exc:
        raise _from_os(shown, exc) from None
    return fd, Path(temp_name)


def _finish(target, temp_path, shown, mode, fd=None, close_first=False):
    try:
        if close_first and fd is not None:
            os.close(fd)
        os.chmod(temp_path, mode)
    except OSError as exc:
        try:
            temp_path.unlink()
        except OSError:
            pass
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
):
    if create_parents:
        create_parents_for(root, target)
    root_path, target_path, shown, file_mode = _prepare(
        root, target, mode=mode, preserve_mode=preserve_mode
    )
    del root_path
    fd, temp_path = _new_temp(target_path, shown)
    try:
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise _from_os(shown, exc) from None
    except BaseException:
        try:
            temp_path.unlink()
        except OSError:
            pass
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
):
    if create_parents:
        create_parents_for(root, target)
    root_path, target_path, shown, file_mode = _prepare(
        root, target, mode=mode, preserve_mode=preserve_mode
    )
    del root_path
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
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise _from_os(shown, exc) from None
    except BaseException:
        try:
            temp_path.unlink()
        except OSError:
            pass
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
):
    """Stage a file written by ``writer(temp_path)`` (for archives/copies)."""
    if create_parents:
        create_parents_for(root, target)
    root_path, target_path, shown, file_mode = _prepare(
        root, target, mode=mode, preserve_mode=preserve_mode
    )
    del root_path
    fd, temp_path = _new_temp(target_path, shown)
    os.close(fd)
    try:
        writer(temp_path)
        with open(temp_path, "rb+") as handle:
            os.fsync(handle.fileno())
    except OSError as exc:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise _from_os(shown, exc) from None
    except BaseException:
        try:
            temp_path.unlink()
        except OSError:
            pass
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


# Common aliases for callers and tests.
atomic_write_text = write_text
atomic_write_bytes = write_bytes
