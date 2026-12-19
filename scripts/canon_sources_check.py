#!/usr/bin/env python3
"""Check that every path named on docs/CANON-SOURCES.md exists on main.

Fetches the public archives of KingVacua/VacuaInterval and
KingVacua/VacuaInterval-Canon fresh on each run; no secret is used. A missing
path fails with the exact path and the repo. An unreachable repo fails with
one plain line. VACUAINTERVAL_ARCHIVE_URL and CANON_ARCHIVE_URL override the
archive URLs for tests.
"""
import http.client
import io
import os
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

TIMEOUT = 20
MAX_ARG_CHARS = 4096
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_ZIP_MEMBER_BYTES = 8 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 64 * 1024 * 1024
REPOS = {
    "KingVacua/VacuaInterval": {
        "url_env": "VACUAINTERVAL_ARCHIVE_URL",
        "default_url": (
            "https://github.com/KingVacua/VacuaInterval/archive/refs/heads/main.zip"
        ),
        "paths": (
            "canon/BRAIN.md",
            "canon/BOOK-VACUA-TRUSTED-INJECTIONS.md",
            "projects/BOOK-VACUA/WORKING-BIBLE.md",
            "projects/BOOK-VACUA/LIVING-WORLD-AND-DIVINITY-ADDENDUM.md",
            "projects/BOOK-VACUA/THREE-PRESENCES-ADDENDUM.md",
            "projects/BOOK-VACUA/FITTER-AND-CHARACTER-ECOSYSTEM-ADDENDUM-20261118.md",
            "projects/BOOK-VACUA/BLACK-ARMY-AND-VHAEROK-ADDENDUM-20261121.md",
            "projects/BOOK-VACUA/HELENA-ARC-RECOVERY-20261031.md",
            "projects/BOOK-VACUA/HILT-LORE-RECOVERY.md",
            "projects/BOOK-VACUA/NEPHRA-RECOVERY-20261031.md",
            "projects/BOOK-VACUA/RHORIC-DEVELOPMENT-AND-ESCAPE-20261031.md",
            "projects/BOOK-VACUA/WORLD-INTEGRATION-20261031.md",
            "projects/BOOK-VACUA/WORKING-BIBLE-HILT-CONFLICT.md",
            "contexts/BOOK-VACUA/INDEX.md",
        ),
    },
    "KingVacua/VacuaInterval-Canon": {
        "url_env": "CANON_ARCHIVE_URL",
        "default_url": (
            "https://github.com/KingVacua/VacuaInterval-Canon/archive/refs/heads/main.zip"
        ),
        "paths": (
            "README.md",
            "BOUNDARIES.md",
            "characters/_TEMPLATE.md",
            "factions/README.md",
            "CANON-CHANGELOG.md",
            "roles.json",
        ),
    },
}


class ArchiveError(Exception):
    """An archive input that cannot be read or is not a valid canon source."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


def _has_control(value):
    return any(
        ord(char) < 32
        or ord(char) == 127
        or 0x80 <= ord(char) <= 0x9F
        or 0xD800 <= ord(char) <= 0xDFFF
        for char in value
    )


def one_line(text):
    chars = []
    for char in str(text):
        code = ord(char)
        if (
            code < 32
            or code == 127
            or 0x80 <= code <= 0x9F
            or 0xD800 <= code <= 0xDFFF
        ):
            chars.append(" ")
        else:
            chars.append(char)
    return "".join(chars).strip()


def argument_problem(raw):
    if len(raw) > MAX_ARG_CHARS:
        return "argument is too long"
    if any(0xD800 <= ord(char) <= 0xDFFF for char in raw):
        return "argument contains invalid UTF-8"
    if any(
        ord(char) < 32 or ord(char) == 127 or 0x80 <= ord(char) <= 0x9F
        for char in raw
    ):
        return "argument contains control characters"
    return None


def short_arg(raw):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > 80:
        text = text[:80] + "..."
    return text


def shown_arg(raw):
    raw = str(raw)
    text = short_arg(raw)
    if text.startswith("-"):
        if "=" in text:
            flag, value = text.split("=", 1)
            if "/" in value or "\\" in value:
                return flag + "=<path>"
        return text
    if "/" in raw or "\\" in raw:
        name = Path(text).name
        return short_arg(name) if name else "<path>"
    return text


def shown_url(url):
    if _has_control(str(url)):
        return "<url>"
    text = str(url)
    if len(text) > 500:
        text = text[:500] + "..."
    return one_line(text)


def url_problem(url):
    if len(url) > 4096:
        return "URL is too long"
    if _has_control(url):
        return "URL contains control characters"
    return None


def local_file_path(url):
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return None
    if parsed.scheme != "file":
        return None
    raw = urllib.request.url2pathname(parsed.path)
    return Path(raw)


def has_symlink_component(path):
    current = Path(path)
    while True:
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
        if current == current.parent:
            return False
        current = current.parent


def _deadline_timeout(deadline):
    if deadline is None:
        return TIMEOUT
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ArchiveError("unreachable", "fetch timed out")
    return min(TIMEOUT, max(0.01, remaining))


def read_archive_bytes(url, deadline=None):
    problem = url_problem(url)
    if problem:
        raise ArchiveError("unreachable", problem)
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        raise ArchiveError("unreachable", "invalid URL") from None
    local = local_file_path(url)
    if local is not None:
        if has_symlink_component(local):
            raise ArchiveError(
                "archive",
                "path is a symlink; refusing to read outside the repo",
            )
        try:
            info = local.stat()
        except FileNotFoundError:
            raise ArchiveError("archive", "path does not exist")
        except OSError as exc:
            raise ArchiveError(
                "archive", exc.strerror or "cannot read file"
            )
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError("archive", "path is not a regular file")
        if info.st_size == 0:
            raise ArchiveError("archive", "archive is empty")
        if info.st_size > MAX_ARCHIVE_BYTES:
            raise ArchiveError(
                "archive",
                f"archive is too large ({info.st_size} bytes; "
                f"max {MAX_ARCHIVE_BYTES})",
            )
        if (info.st_mode & 0o444) == 0:
            raise ArchiveError("archive", "cannot read: permission denied")
        try:
            data = local.read_bytes()
        except OSError as exc:
            raise ArchiveError(
                "archive", exc.strerror or "cannot read file"
            )
        if len(data) > MAX_ARCHIVE_BYTES:
            raise ArchiveError(
                "archive",
                f"archive is too large ({len(data)} bytes; "
                f"max {MAX_ARCHIVE_BYTES})",
            )
        return data

    if parsed.scheme not in ("http", "https"):
        raise ArchiveError("unreachable", "unsupported URL scheme")
    try:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "VacuaInterval-GraphicNovel-canon-sources-check"
            },
        )
        with urllib.request.urlopen(
            request, timeout=_deadline_timeout(deadline)
        ) as response:
            header = response.headers.get("Content-Length")
            if header:
                try:
                    declared = int(header.strip())
                except ValueError:
                    declared = -1
                if declared > MAX_ARCHIVE_BYTES:
                    raise ArchiveError(
                        "archive",
                        f"archive is too large ({declared} bytes; "
                        f"max {MAX_ARCHIVE_BYTES})",
                    )
            parts = []
            total = 0
            read_chunk = getattr(response, "read1", None) or response.read
            while True:
                if deadline is not None and time.monotonic() >= deadline:
                    raise ArchiveError("unreachable", "fetch timed out")
                chunk = read_chunk(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ARCHIVE_BYTES:
                    raise ArchiveError(
                        "archive",
                        f"archive is too large (over {MAX_ARCHIVE_BYTES} bytes)",
                    )
                parts.append(chunk)
                if deadline is not None and time.monotonic() >= deadline:
                    raise ArchiveError("unreachable", "fetch timed out")
            data = b"".join(parts)
    except ArchiveError:
        raise
    except urllib.error.HTTPError as exc:
        raise ArchiveError("unreachable", f"HTTP {exc.code}")
    except urllib.error.URLError as exc:
        reason = one_line(getattr(exc, "reason", exc)) or "cannot reach source"
        raise ArchiveError("unreachable", reason)
    except http.client.IncompleteRead:
        raise ArchiveError("unreachable", "incomplete HTTP response")
    except http.client.HTTPException as exc:
        reason = one_line(exc) or "HTTP error"
        raise ArchiveError("unreachable", reason)
    except TimeoutError:
        raise ArchiveError("unreachable", "fetch timed out")
    except (OSError, ValueError, UnicodeError) as exc:
        reason = one_line(exc) or "cannot reach source"
        raise ArchiveError("unreachable", reason)
    if len(data) == 0:
        raise ArchiveError("archive", "archive is empty")
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ArchiveError(
            "archive",
            f"archive is too large (over {MAX_ARCHIVE_BYTES} bytes)",
        )
    return data


def fetch_archive(repo, url):
    try:
        return read_archive_bytes(url)
    except ArchiveError as exc:
        shown = shown_url(url)
        if exc.kind == "unreachable":
            message = f"Error: repo cannot be reached: {repo}: {shown}: {one_line(exc.message)}"
        else:
            message = f"Error: repo archive is not usable: {repo}: {shown}: {one_line(exc.message)}"
        print(message)
        sys.exit(1)


def safe_entry_rel(filename):
    if _has_control(filename):
        raise ArchiveError("archive", "archive entry has control characters")
    if any(ord(char) > 126 for char in filename):
        raise ArchiveError(
            "archive", "archive entry has unsupported characters"
        )
    if "\\" in filename or filename.startswith("/"):
        raise ArchiveError("archive", "archive entry path is unsafe")
    if "/" not in filename:
        return None
    prefix, rel = filename.split("/", 1)
    if not prefix or prefix in (".", ".."):
        raise ArchiveError("archive", "archive entry path is unsafe")
    if not rel:
        return None
    trimmed = rel[:-1] if rel.endswith("/") else rel
    parts = trimmed.split("/")
    if not trimmed or any(part in ("", ".", "..") for part in parts):
        raise ArchiveError("archive", "archive entry path is unsafe")
    if rel.endswith("/"):
        return None
    return rel


def archive_paths(repo, url, archive_bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ArchiveError(
                    "archive",
                    f"archive has too many entries ({len(infos)}; "
                    f"max {MAX_ZIP_ENTRIES})",
                )
            if not infos:
                raise ArchiveError("archive", "archive has no entries")
            sorted_infos = sorted(infos, key=lambda info: info.filename)
            present = {}
            total_size = 0
            for info in sorted_infos:
                rel = safe_entry_rel(info.filename)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    shown = (
                        rel
                        if rel is not None
                        else one_line(info.filename)
                    )
                    raise ArchiveError(
                        "archive",
                        f"archive entry {shown!r} is a symlink",
                    )
                if rel is None:
                    continue
                if info.is_dir():
                    continue
                size = info.file_size
                if size < 0:
                    raise ArchiveError(
                        "archive",
                        f"archive entry {info.filename!r} has a bad size",
                    )
                if rel in present:
                    raise ArchiveError(
                        "archive", f"duplicate archive entry '{rel}'"
                    )
                if size > MAX_ZIP_MEMBER_BYTES:
                    raise ArchiveError(
                        "archive",
                        f"archive entry '{rel}' is too large ({size} bytes)",
                    )
                total_size += size
                if total_size > MAX_ZIP_TOTAL_BYTES:
                    raise ArchiveError(
                        "archive",
                        "archive contents are too large "
                        f"(over {MAX_ZIP_TOTAL_BYTES} bytes)",
                    )
                present[rel] = size
            return present
    except ArchiveError:
        raise
    except Exception as exc:
        raise ArchiveError("archive", f"invalid archive: {one_line(exc)}")


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            print(f"Error: {problem}")
            return 1
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/canon_sources_check.py")
        return 0
    if argv:
        print(f"Error: unexpected argument '{shown_arg(argv[0])}'")
        return 1

    fatal_errors = []
    missing_errors = []
    for repo in sorted(REPOS):
        config = REPOS[repo]
        url = os.environ.get(config["url_env"], "").strip()
        if not url:
            url = config["default_url"]
        try:
            archive_bytes = read_archive_bytes(url)
            present = archive_paths(repo, url, archive_bytes)
        except ArchiveError as exc:
            shown = shown_url(url)
            if exc.kind == "unreachable":
                fatal_errors.append(
                    f"Error: repo cannot be reached: {repo}: {shown}: "
                    f"{one_line(exc.message)}"
                )
            else:
                fatal_errors.append(
                    f"Error: repo archive is not usable: {repo}: {shown}: "
                    f"{one_line(exc.message)}"
                )
            continue
        for path in sorted(config["paths"]):
            if path not in present:
                missing_errors.append(f"{repo}: {path} is missing")
            elif present[path] == 0:
                fatal_errors.append(
                    f"Error: repo source file is empty: {repo}: {path}"
                )

    if fatal_errors:
        for line in sorted(fatal_errors):
            print(line)
        for error in sorted(missing_errors):
            print(f"Error: {error}")
        return 1
    if missing_errors:
        print(f"{len(missing_errors)} problem(s):")
        for error in sorted(missing_errors):
            print(" -", error)
        return 1
    print("OK: canon source paths passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
