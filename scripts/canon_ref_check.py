#!/usr/bin/env python3
"""Check that issue script canon references exist in KingVacua/VacuaInterval-Canon.

Canon uses one file per entry, with no index or ledger:
  characters/<entry>.md  with a line "Canon ID: CHR-NNN"
  factions/<entry>.md

A reference passes only when it exactly matches a character Canon ID or the
file name stem of a character or faction entry. Nothing is guessed or fuzzy
matched. The current canon archive is fetched fresh on each run; only
character and faction entry files are read. CANON_ARCHIVE_URL overrides the
archive URL for tests.
"""
import http.client
import io
import os
import re
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

CANON_REPO = "KingVacua/VacuaInterval-Canon"
DEFAULT_ARCHIVE_URL = f"https://github.com/{CANON_REPO}/archive/refs/heads/main.zip"
TIMEOUT = 20
REF_LINE_RE = re.compile(r"^Canon references[^:]*:\s*(.*)$")
CANON_ID_RE = re.compile(r"^Canon ID:\s*(CHR-\d{3})\s*$", re.M)
ID_FIELD_RE = re.compile(r"^\s*(?:[-*]\s*)?Canon ID\s*:(.*)$")
VALID_ID_RE = re.compile(r"^CHR-[0-9]{3}$")
TEMPLATE_ID = "CHR-000"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_ZIP_MEMBER_BYTES = 8 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 64 * 1024 * 1024
MAX_LINE_LENGTH = 2000


class SourceError(Exception):
    """A canon archive input that cannot be read or is not usable."""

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
    if len(raw) > panel_spec.MAX_ARG_CHARS:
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


def read_archive_bytes(url):
    problem = url_problem(url)
    if problem:
        raise SourceError("unreachable", problem)
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        raise SourceError("unreachable", "invalid URL") from None
    local = local_file_path(url)
    if local is not None:
        if has_symlink_component(local):
            raise SourceError(
                "archive",
                "path is a symlink; refusing to read outside the repo",
            )
        try:
            info = local.stat()
        except FileNotFoundError:
            raise SourceError("archive", "path does not exist")
        except OSError as exc:
            raise SourceError(
                "archive", exc.strerror or "cannot read file"
            )
        if not stat.S_ISREG(info.st_mode):
            raise SourceError("archive", "path is not a regular file")
        if info.st_size == 0:
            raise SourceError("archive", "archive is empty")
        if info.st_size > MAX_ARCHIVE_BYTES:
            raise SourceError(
                "archive",
                f"archive is too large ({info.st_size} bytes; "
                f"max {MAX_ARCHIVE_BYTES})",
            )
        if (info.st_mode & 0o444) == 0:
            raise SourceError("archive", "cannot read: permission denied")
        try:
            data = local.read_bytes()
        except OSError as exc:
            raise SourceError(
                "archive", exc.strerror or "cannot read file"
            )
        if len(data) > MAX_ARCHIVE_BYTES:
            raise SourceError(
                "archive",
                f"archive is too large ({len(data)} bytes; "
                f"max {MAX_ARCHIVE_BYTES})",
            )
        return data

    if parsed.scheme not in ("http", "https"):
        raise SourceError("unreachable", "unsupported URL scheme")
    try:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "VacuaInterval-GraphicNovel-canon-ref-check"
            },
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            header = response.headers.get("Content-Length")
            if header:
                try:
                    declared = int(header.strip())
                except ValueError:
                    declared = -1
                if declared > MAX_ARCHIVE_BYTES:
                    raise SourceError(
                        "archive",
                        f"archive is too large ({declared} bytes; "
                        f"max {MAX_ARCHIVE_BYTES})",
                    )
            data = response.read(MAX_ARCHIVE_BYTES + 1)
    except SourceError:
        raise
    except urllib.error.HTTPError as exc:
        raise SourceError("unreachable", f"HTTP {exc.code}")
    except urllib.error.URLError as exc:
        reason = one_line(getattr(exc, "reason", exc)) or "cannot reach source"
        raise SourceError("unreachable", reason)
    except http.client.IncompleteRead:
        raise SourceError("unreachable", "incomplete HTTP response")
    except http.client.HTTPException as exc:
        reason = one_line(exc) or "HTTP error"
        raise SourceError("unreachable", reason)
    except (OSError, TimeoutError, ValueError, UnicodeError) as exc:
        reason = one_line(exc) or "cannot reach source"
        raise SourceError("unreachable", reason)
    if len(data) == 0:
        raise SourceError("archive", "archive is empty")
    if len(data) > MAX_ARCHIVE_BYTES:
        raise SourceError(
            "archive",
            f"archive is too large (over {MAX_ARCHIVE_BYTES} bytes)",
        )
    return data


def fail_unreachable(reason):
    print(f"Error: canon source cannot be reached: {one_line(reason)}")
    sys.exit(1)


def fetch_archive(url):
    try:
        return read_archive_bytes(url)
    except SourceError as exc:
        fail_unreachable(f"{shown_url(url)}: {one_line(exc.message)}")


def archive_entry_rel(filename):
    if _has_control(filename):
        raise SourceError("archive", "archive entry has control characters")
    if any(ord(char) > 126 for char in filename):
        raise SourceError(
            "archive", "archive entry has unsupported characters"
        )
    if "\\" in filename or filename.startswith("/"):
        raise SourceError("archive", "archive entry path is unsafe")
    if "/" not in filename:
        return None
    prefix, rel = filename.split("/", 1)
    if not prefix or prefix in (".", ".."):
        raise SourceError("archive", "archive entry path is unsafe")
    if not rel:
        return None
    trimmed = rel[:-1] if rel.endswith("/") else rel
    parts = trimmed.split("/")
    if not trimmed or any(part in ("", ".", "..") for part in parts):
        raise SourceError("archive", "archive entry path is unsafe")
    if rel.endswith("/"):
        return None
    return trimmed


def archive_entry(filename):
    rel = archive_entry_rel(filename)
    if rel is None:
        return None
    entry = PurePosixPath(rel)
    if len(entry.parts) != 2:
        return None
    return entry


def text_line_problems(rel, text):
    errors = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if any(
            (ord(char) < 32 and char != "\t") or ord(char) == 127
            for char in line
        ):
            errors.append(
                f"{rel}: line {line_no}: contains control characters"
            )
            break
        if len(line) > MAX_LINE_LENGTH:
            errors.append(
                f"{rel}: line {line_no}: line is too long "
                f"({len(line)} characters; max {MAX_LINE_LENGTH})"
            )
            break
    return errors


def canon_id_problems(rel, text):
    errors = []
    lines = text.splitlines()
    values = []
    for line_no, line in enumerate(lines, start=1):
        match = ID_FIELD_RE.match(line)
        if match:
            values.append((line_no, match.group(1).strip()))
    if not values:
        return None, [f"{rel}: Canon ID field is missing"]
    if len(values) > 1:
        return None, [f"{rel}: Canon ID field is duplicated"]
    line_no, value = values[0]
    if not value:
        return None, [f"{rel}: line {line_no}: Canon ID field is empty"]
    if any(
        (ord(char) < 32 and char != "\t") or ord(char) == 127
        for char in value
    ):
        return None, [
            f"{rel}: line {line_no}: Canon ID field contains control characters"
        ]
    if any(ord(char) > 126 for char in value):
        return None, [
            f"{rel}: line {line_no}: Canon ID field contains unsupported characters"
        ]
    if len(value) > 50:
        return None, [f"{rel}: line {line_no}: Canon ID field is too long"]
    if not VALID_ID_RE.fullmatch(value):
        return None, [
            f"{rel}: line {line_no}: Canon ID field is invalid: {value!r}"
        ]
    if value == TEMPLATE_ID:
        return None, [
            f"{rel}: line {line_no}: Canon ID field must not be {TEMPLATE_ID}"
        ]
    return value, errors


def read_canon_entries(archive_bytes, need_ids, errors=None):
    known = set()
    entry_errors = errors if errors is not None else None

    def record(message):
        if entry_errors is None:
            fail_unreachable(message)
        else:
            entry_errors.append(message)

    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise SourceError(
                    "archive",
                    f"invalid archive: too many entries ({len(infos)}; "
                    f"max {MAX_ZIP_ENTRIES})",
                )
            if not infos:
                raise SourceError("archive", "invalid archive: archive has no entries")
            sorted_infos = sorted(infos, key=lambda info: info.filename)
            seen_paths = set()
            seen_ids = {}
            total_size = 0
            for info in sorted_infos:
                rel = archive_entry_rel(info.filename)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    shown = (
                        rel
                        if rel is not None
                        else one_line(info.filename)
                    )
                    raise SourceError(
                        "archive",
                        f"invalid archive: entry '{shown}' is a symlink",
                    )
                if rel is None:
                    continue
                if info.is_dir():
                    continue
                if info.file_size < 0:
                    raise SourceError(
                        "archive",
                        f"invalid archive: entry '{rel}' has a bad size",
                    )
                if rel in seen_paths:
                    raise SourceError(
                        "archive", f"invalid archive: duplicate entry '{rel}'"
                    )
                seen_paths.add(rel)
                total_size += info.file_size
                if info.file_size > MAX_ZIP_MEMBER_BYTES:
                    raise SourceError(
                        "archive",
                        f"invalid archive: entry '{rel}' is too large "
                        f"({info.file_size} bytes)",
                    )
                if total_size > MAX_ZIP_TOTAL_BYTES:
                    raise SourceError(
                        "archive",
                        "invalid archive: archive contents are too large "
                        f"(over {MAX_ZIP_TOTAL_BYTES} bytes)",
                    )
                entry = PurePosixPath(rel)
                if len(entry.parts) != 2:
                    continue
                if (
                    entry.suffix != ".md"
                    or entry.name.startswith("_")
                    or entry.name.casefold() == "readme.md"
                ):
                    continue
                if entry.parts[0] not in ("characters", "factions"):
                    continue
                try:
                    raw = archive.read(info)
                except Exception as exc:
                    record(f"{rel}: cannot read archive entry: {one_line(exc)}")
                    continue
                if not raw:
                    record(f"{rel}: file is empty")
                    continue
                try:
                    data = raw.decode("utf-8")
                except UnicodeDecodeError:
                    record(f"{rel}: not valid UTF-8")
                    continue
                line_errors = text_line_problems(rel, data)
                if line_errors:
                    for problem in line_errors:
                        record(problem)
                if entry.parts[0] == "characters":
                    file_id, id_errors = canon_id_problems(rel, data)
                    for problem in id_errors:
                        record(problem)
                    known.add(entry.stem)
                    if file_id:
                        if file_id in seen_ids:
                            record(
                                f"{rel}: Canon ID {file_id} is duplicated by "
                                f"{seen_ids[file_id]}"
                            )
                        else:
                            seen_ids[file_id] = rel
                        if need_ids:
                            known.add(file_id)
                else:
                    known.add(entry.stem)
    except SourceError as exc:
        record(exc.message if exc.message.startswith("invalid archive:") else f"invalid archive: {exc.message}")
        return set()
    except Exception as exc:
        record(f"invalid archive: {one_line(exc)}")
        return set()
    return known


def collect_script_references(root, errors):
    refs = []
    script_dir = root / "script"
    try:
        script_children = sorted(
            script_dir.iterdir(), key=lambda item: item.name
        )
    except OSError as exc:
        errors.append(f"script/: cannot read folder: {exc.strerror or exc}")
        return refs
    for issue_dir in script_children:
        if issue_dir.name == ".gitkeep" or issue_dir.name.startswith("."):
            continue
        if _has_control(issue_dir.name):
            errors.append(
                f"script/{issue_dir.name!r}: issue folder name contains "
                "control characters"
            )
            continue
        if issue_dir.is_symlink():
            errors.append(
                f"{issue_dir.as_posix()}: path is a symlink; "
                "refusing to read outside the repo"
            )
            continue
        if not issue_dir.is_dir():
            continue
        if panel_spec.is_unreadable_dir(issue_dir):
            errors.append(
                f"{issue_dir.as_posix()}: cannot read folder: permission denied"
            )
            continue
        try:
            entries = [
                path
                for path in issue_dir.iterdir()
                if path.name != ".gitkeep"
            ]
        except OSError as exc:
            errors.append(
                f"{issue_dir.as_posix()}: cannot read folder: "
                f"{exc.strerror or exc}"
            )
            continue
        if not entries:
            continue
        script_file = issue_dir / "script.md"
        if panel_spec.has_symlink_component(root, script_file):
            errors.append(
                f"{script_file.as_posix()}: path is a symlink; "
                "refusing to read outside the repo"
            )
            continue
        if not script_file.exists():
            errors.append(f"{script_file.as_posix()}: is not found")
            continue
        if not script_file.is_file():
            errors.append(f"{script_file.as_posix()}: not a regular file")
            continue
        text, error = panel_spec.safe_read_text(root, script_file)
        if error:
            errors.append(error)
            continue
        for problem in panel_spec.validate_script_text(script_file, text):
            if "Canon references field is empty" in problem:
                continue
            errors.append(problem)
        for line_no, line in enumerate(text.splitlines(), start=1):
            if any(
                (ord(char) < 32 and char != "\t") or ord(char) == 127
                for char in line
            ):
                errors.append(
                    f"{script_file.as_posix()}: line {line_no}: "
                    "contains control characters"
                )
                break
            if len(line) > MAX_LINE_LENGTH:
                errors.append(
                    f"{script_file.as_posix()}: line {line_no}: line is too long "
                    f"({len(line)} characters; max {MAX_LINE_LENGTH})"
                )
                break
        seen_ref_lines = 0
        for line_no, line in enumerate(text.splitlines(), start=1):
            if not line.startswith("Canon references"):
                continue
            match = REF_LINE_RE.match(line)
            if not match:
                errors.append(
                    f"{script_file.as_posix()}: line {line_no}: "
                    "Canon references field is malformed; add a colon after the heading"
                )
                continue
            seen_ref_lines += 1
            if seen_ref_lines > 1:
                errors.append(
                    f"{script_file.as_posix()}: line {line_no}: "
                    "Canon references field is duplicated"
                )
                continue
            value = match.group(1).strip()
            if len(value) > 500:
                continue
            if any(
                (ord(char) < 32 and char != "\t") or ord(char) == 127
                for char in value
            ):
                continue
            if any(ord(char) > 126 for char in value):
                continue
            if value.lower() in ("null", "true", "false") or value.startswith(
                ("[", "{")
            ):
                continue
            if not value or value.lower() == "none":
                continue
            for token in re.split(r"[,\s]+", value):
                if not token:
                    continue
                if token.startswith("CHR-") and not VALID_ID_RE.fullmatch(
                    token
                ):
                    errors.append(
                        f"{script_file.as_posix()}: line {line_no}: "
                        f"Canon references field has invalid Canon ID '{token}'"
                    )
                    continue
                refs.append((script_file, issue_dir.name, token))
    return refs


def script_references(root, errors=None):
    local_errors = errors if errors is not None else []
    script_dir = Path(root) / "script"
    if not script_dir.is_dir() or script_dir.is_symlink():
        return []
    return collect_script_references(Path(root), local_errors)


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            print(f"Error: {problem}")
            return 1
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/canon_ref_check.py")
        return 0
    if argv:
        print(f"Error: unexpected argument '{shown_arg(argv[0])}'")
        return 1

    root = Path(".")
    script_dir = root / "script"
    if panel_spec.has_symlink_component(root, script_dir):
        print(
            "Error: script: folder is a symlink; "
            "refusing to read outside the repo"
        )
        return 1
    if not script_dir.exists():
        print("Error: script/: folder is missing")
        return 1
    if not script_dir.is_dir():
        print("Error: script/: not a folder")
        return 1
    if panel_spec.is_unreadable_dir(script_dir):
        print("Error: script/: cannot read folder: permission denied")
        return 1

    local_errors = []
    refs = collect_script_references(root, local_errors)
    url = os.environ.get("CANON_ARCHIVE_URL", "").strip()
    if not url:
        url = DEFAULT_ARCHIVE_URL

    try:
        archive_bytes = read_archive_bytes(url)
    except SourceError as exc:
        if local_errors:
            print(f"{len(local_errors)} problem(s):")
            for error in sorted(local_errors):
                print(" -", error)
        print(
            f"Error: canon source cannot be reached: {shown_url(url)}: "
            f"{one_line(exc.message)}"
        )
        return 1

    archive_errors = []
    known = read_canon_entries(archive_bytes, bool(refs), errors=archive_errors)
    fatal = [
        error
        for error in archive_errors
        if error.startswith("invalid archive:")
    ]
    entry_errors = [
        error
        for error in archive_errors
        if not error.startswith("invalid archive:")
    ]
    if fatal:
        if local_errors:
            print(f"{len(local_errors)} problem(s):")
            for error in sorted(local_errors):
                print(" -", error)
        print(
            f"Error: canon source cannot be reached: {shown_url(url)}: "
            f"{one_line(fatal[0])}"
        )
        return 1

    broken = sorted(list(local_errors) + list(entry_errors))
    for error in broken:
        print(f"Error: {error}")
    if broken and not refs:
        return 1

    errors = []
    seen = set()
    for script_file, issue, ref in refs:
        if ref in known or (issue, ref) in seen:
            continue
        seen.add((issue, ref))
        display_path = script_file.as_posix()
        errors.append(
            f"{display_path}: {issue}: canon reference '{ref}' does not exist "
            f"in {CANON_REPO}"
        )

    if errors:
        errors = sorted(errors)
        print(f"{len(errors)} problem(s):")
        print(" -", errors[0])
        for error in errors[1:]:
            print(" -", error)
        return 1
    if broken:
        return 1
    print("OK: canon references passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
