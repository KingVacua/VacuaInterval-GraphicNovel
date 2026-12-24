#!/usr/bin/env python3
"""Print what still blocks a finished first issue.

Reads the local book repo and the canon repo fresh from GitHub (public archive,
no secret). Reports counts, roles, issues and the first three next actions.
Exit 0 when it can report; exit 1 when the book repo cannot be read, or when
the Canon roles.json is missing or not valid JSON.
CANON_ARCHIVE_URL overrides the canon archive URL for tests.
"""
import io
import json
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
ESSENTIAL_ROLES = ("writer", "penciller", "inker", "colorist", "letterer")
PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
IMAGE_RE = re.compile(
    r"^issue-\d{2}_p(\d{2,3})_(pencils|inks|colors|flats)\.[a-z]+$"
)
STATUS_RE = re.compile(r"^Status:\s*(.*)$", re.M)
REF_LINE_RE = re.compile(r"^Canon references[^:]*:\s*(.*)$")
CANON_ID_RE = re.compile(r"^Canon ID:\s*(CHR-\d{3})\s*$", re.M)
ID_FIELD_RE = re.compile(r"^\s*(?:[-*]\s*)?Canon ID\s*:(.*)$")
VALID_ID_RE = re.compile(r"^CHR-[0-9]{3}$")
ROLE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
MEMBER_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.\[\]-]*$")
TITLE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 ()/.,'-]*$")
PERM_RE = re.compile(r"^[*A-Za-z][A-Za-z0-9_.:-]*$")
REF_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
TEMPLATE_ID = "CHR-000"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_ZIP_MEMBER_BYTES = 8 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 64 * 1024 * 1024
MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_LINE_LENGTH = 2000


class ArchiveInputError(Exception):
    """A canon archive input that cannot be read or is not usable."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


class DuplicateKeyError(ValueError):
    """A JSON object repeats a field name."""


def one_line(text):
    return (
        str(text)
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("\x00", " ")
        .strip()
    )


def _no_duplicate_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate field '{key}'")
        result[key] = value
    return result


def parse_json_text(text):
    return json.loads(text, object_pairs_hook=_no_duplicate_pairs)


def part(count, singular):
    word = singular if count == 1 else singular + "s"
    return f"{count} {word}"


def role_text_problem(value):
    if not isinstance(value, str):
        return "must be text"
    if not value.strip():
        return "is empty"
    if len(value) > 100:
        return "is too long"
    if panel_spec._has_control(value) or panel_spec._has_non_ascii(value):
        return "contains unsupported characters"
    if value.strip().lower() in ("null", "true", "false"):
        return "must be text"
    return None


def validate_roles_data(data):
    errors = []
    if not isinstance(data, dict):
        return ["roles.json: top level must be an object"]
    allowed_top = {"roles", "members"}
    for field in sorted(set(data) - allowed_top, key=str):
        errors.append(f"roles.json: unknown field '{field}'")
    for field in ("roles", "members"):
        if field not in data:
            errors.append(f"roles.json: {field} field is missing")

    roles = data.get("roles")
    if "roles" in data and not isinstance(roles, dict):
        errors.append("roles.json: roles field must be an object")
        roles = {}
    elif not isinstance(roles, dict):
        roles = {}

    members = data.get("members")
    if "members" in data and not isinstance(members, dict):
        errors.append("roles.json: members field must be an object")
        members = {}
    elif not isinstance(members, dict):
        members = {}

    for role in sorted(roles, key=str):
        info = roles[role]
        if not role:
            errors.append("roles.json: roles field has an empty name")
            continue
        if len(role) > 50:
            errors.append("roles.json: role name is too long")
            continue
        if panel_spec._has_control(role) or panel_spec._has_non_ascii(role):
            errors.append("roles.json: role name contains unsupported characters")
            continue
        if role.lower() in ("null", "true", "false") or not ROLE_NAME_RE.fullmatch(
            role
        ):
            errors.append(f"roles.json: role name '{role}' is invalid")
            continue
        if not isinstance(info, dict):
            errors.append(f"roles.json: role '{role}' field must be an object")
            continue
        allowed_role = {"title", "perms"}
        for field in sorted(set(info) - allowed_role, key=str):
            errors.append(f"roles.json: role '{role}': unknown field '{field}'")
        if "title" not in info:
            errors.append(f"roles.json: role '{role}': title field is missing")
        else:
            title = info["title"]
            problem = role_text_problem(title)
            if problem:
                errors.append(f"roles.json: role '{role}': title field {problem}")
            elif not TITLE_RE.fullmatch(title) or title.strip().isdigit():
                errors.append(
                    f"roles.json: role '{role}': title field must be text"
                )
        if "perms" not in info:
            errors.append(f"roles.json: role '{role}': perms field is missing")
        else:
            perms = info["perms"]
            if not isinstance(perms, list):
                errors.append(
                    f"roles.json: role '{role}': perms field must be a list"
                )
            elif not perms:
                errors.append(f"roles.json: role '{role}': perms field is empty")
            else:
                seen_perms = set()
                for index, perm in enumerate(perms):
                    if not isinstance(perm, str):
                        errors.append(
                            f"roles.json: role '{role}': perms field item "
                            f"{index} must be text"
                        )
                        continue
                    if not perm:
                        errors.append(
                            f"roles.json: role '{role}': perms field has an "
                            "empty value"
                        )
                        continue
                    if len(perm) > 100:
                        errors.append(
                            f"roles.json: role '{role}': perms field value is too long"
                        )
                        continue
                    if panel_spec._has_control(perm) or panel_spec._has_non_ascii(
                        perm
                    ):
                        errors.append(
                            f"roles.json: role '{role}': perms field value "
                            "contains unsupported characters"
                        )
                        continue
                    if (
                        perm.lower() in ("null", "true", "false")
                        or perm.strip().isdigit()
                        or not PERM_RE.fullmatch(perm)
                    ):
                        errors.append(
                            f"roles.json: role '{role}': perms field value "
                            f"'{perm}' is invalid"
                        )
                        continue
                    if perm in seen_perms:
                        errors.append(
                            f"roles.json: role '{role}': perms field has "
                            f"duplicate value '{perm}'"
                        )
                    seen_perms.add(perm)

    for person in sorted(members, key=str):
        info = members[person]
        if not person:
            errors.append("roles.json: members field has an empty name")
            continue
        if len(person) > 100:
            errors.append("roles.json: member name is too long")
            continue
        if panel_spec._has_control(person) or panel_spec._has_non_ascii(person):
            errors.append(
                "roles.json: member name contains unsupported characters"
            )
            continue
        if person.lower() in ("null", "true", "false") or not MEMBER_NAME_RE.fullmatch(
            person
        ):
            errors.append(f"roles.json: member name '{person}' is invalid")
            continue
        if not isinstance(info, dict):
            errors.append(f"roles.json: member '{person}' field must be an object")
            continue
        allowed_member = {"role"}
        for field in sorted(set(info) - allowed_member, key=str):
            errors.append(
                f"roles.json: member '{person}': unknown field '{field}'"
            )
        if "role" not in info:
            errors.append(f"roles.json: member '{person}': role field is missing")
        else:
            role = info["role"]
            if not isinstance(role, str):
                errors.append(
                    f"roles.json: member '{person}': role field must be text"
                )
            elif not role.strip():
                errors.append(
                    f"roles.json: member '{person}': role field is empty"
                )
            elif len(role) > 50:
                errors.append(
                    f"roles.json: member '{person}': role field is too long"
                )
            elif panel_spec._has_control(role) or panel_spec._has_non_ascii(role):
                errors.append(
                    f"roles.json: member '{person}': role field contains "
                    "unsupported characters"
                )
            elif role.lower() in ("null", "true", "false") or role.strip().isdigit():
                errors.append(
                    f"roles.json: member '{person}': role field must be text"
                )
            elif isinstance(roles, dict) and role not in roles:
                errors.append(
                    f"roles.json: member '{person}': role field names "
                    f"unknown role '{role}'"
                )
    return errors


def read_book_roles(root):
    root = Path(root)
    path = root / "roles.json"
    raw, error = panel_spec.safe_read_text(root, path)
    if error:
        return None, error
    try:
        data = parse_json_text(raw)
    except ValueError as exc:
        return None, f"roles.json: invalid JSON: {one_line(exc)}"
    errors = validate_roles_data(data)
    if errors:
        return None, "; ".join(errors)
    return data, None


def member_list(data):
    members = data.get("members", {}) if isinstance(data, dict) else {}
    if not isinstance(members, dict) or not members:
        return "none listed"
    parts = []
    for person in sorted(members):
        info = members[person]
        role = info.get("role") if isinstance(info, dict) else "unknown"
        parts.append(f"{person} ({role})")
    return ", ".join(parts)


def empty_book_roles(data):
    members = data.get("members", {}) if isinstance(data, dict) else {}
    used = set()
    for info in members.values():
        if isinstance(info, dict) and info.get("role"):
            used.add(info["role"])
    return [role for role in ESSENTIAL_ROLES if role not in used]


def empty_canon_roles(data):
    if not isinstance(data, dict):
        return []
    roles = data.get("roles", {})
    if not isinstance(roles, dict):
        roles = {}
    members = data.get("members", {})
    used = set()
    if isinstance(members, dict):
        for info in members.values():
            if isinstance(info, dict) and info.get("role"):
                used.add(info["role"])
    return sorted(role for role in roles if role not in used)


def local_file_path(url):
    parsed = urllib.parse.urlparse(url)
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
    local = local_file_path(url)
    if local is not None:
        if has_symlink_component(local):
            raise ArchiveInputError(
                "archive",
                "path is a symlink; refusing to read outside the repo",
            )
        try:
            info = local.stat()
        except FileNotFoundError:
            raise ArchiveInputError("archive", "path does not exist")
        except OSError as exc:
            raise ArchiveInputError(
                "archive", exc.strerror or "cannot read file"
            )
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveInputError("archive", "path is not a regular file")
        if info.st_size == 0:
            raise ArchiveInputError("archive", "archive is empty")
        if info.st_size > MAX_ARCHIVE_BYTES:
            raise ArchiveInputError(
                "archive",
                f"archive is too large ({info.st_size} bytes; "
                f"max {MAX_ARCHIVE_BYTES})",
            )
        if (info.st_mode & 0o444) == 0:
            raise ArchiveInputError("archive", "cannot read: permission denied")
        try:
            data = local.read_bytes()
        except OSError as exc:
            raise ArchiveInputError(
                "archive", exc.strerror or "cannot read file"
            )
        if len(data) > MAX_ARCHIVE_BYTES:
            raise ArchiveInputError(
                "archive",
                f"archive is too large ({len(data)} bytes; "
                f"max {MAX_ARCHIVE_BYTES})",
            )
        return data

    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise ArchiveInputError("unreachable", "unsupported URL scheme")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "VacuaInterval-GraphicNovel-readiness"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            header = response.headers.get("Content-Length")
            if header:
                try:
                    declared = int(header.strip())
                except ValueError:
                    declared = -1
                if declared > MAX_ARCHIVE_BYTES:
                    raise ArchiveInputError(
                        "archive",
                        f"archive is too large ({declared} bytes; "
                        f"max {MAX_ARCHIVE_BYTES})",
                    )
            data = response.read(MAX_ARCHIVE_BYTES + 1)
    except ArchiveInputError:
        raise
    except urllib.error.HTTPError as exc:
        raise ArchiveInputError("unreachable", f"HTTP {exc.code}")
    except urllib.error.URLError as exc:
        raise ArchiveInputError(
            "unreachable", one_line(getattr(exc, "reason", exc))
        )
    except (OSError, TimeoutError, ValueError) as exc:
        raise ArchiveInputError("unreachable", one_line(exc))
    if len(data) == 0:
        raise ArchiveInputError("archive", "archive is empty")
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ArchiveInputError(
            "archive",
            f"archive is too large (over {MAX_ARCHIVE_BYTES} bytes)",
        )
    return data


def fetch_canon_archive(url):
    try:
        return read_archive_bytes(url), None
    except ArchiveInputError as exc:
        if exc.kind == "unreachable":
            return None, exc.message
        return None, f"invalid archive: {url}: {exc.message}"


def archive_rel(filename):
    if filename.endswith("/"):
        return None
    if "/" not in filename:
        return filename
    return filename.split("/", 1)[1]


def entry_path(filename):
    rel = archive_rel(filename)
    if not rel or rel.startswith("/") or "\\" in rel:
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
            errors.append(f"{rel}: line {line_no}: contains control characters")
            break
        if len(line) > MAX_LINE_LENGTH:
            errors.append(
                f"{rel}: line {line_no}: line is too long "
                f"({len(line)} characters; max {MAX_LINE_LENGTH})"
            )
            break
    return errors


def canon_id_problems(rel, text):
    values = []
    for line_no, line in enumerate(text.splitlines(), start=1):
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
        return None, [f"{rel}: line {line_no}: Canon ID field is invalid: {value!r}"]
    if value == TEMPLATE_ID:
        return None, [
            f"{rel}: line {line_no}: Canon ID field must not be {TEMPLATE_ID}"
        ]
    return value, []


def read_canon(archive_bytes, problems=None):
    counts = {"characters": 0, "factions": 0}
    known = set()
    roles_data = None
    roles_error = None
    if len(archive_bytes) > MAX_ARCHIVE_BYTES:
        return (
            None,
            None,
            (None, "roles.json: archive is too large"),
            "invalid archive: archive is too large",
        )
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                return (
                    None,
                    None,
                    (None, None),
                    "invalid archive: too many entries "
                    f"({len(infos)}; max {MAX_ZIP_ENTRIES})",
                )
            if not infos:
                return (
                    None,
                    None,
                    (None, None),
                    "invalid archive: archive has no entries",
                )
            sorted_infos = sorted(infos, key=lambda info: info.filename)
            seen_paths = set()
            total_size = 0
            roles_infos = []
            parsed_entries = []
            for info in sorted_infos:
                filename = info.filename
                if any(
                    ord(char) < 32 or ord(char) == 127 for char in filename
                ):
                    return (
                        None,
                        None,
                        (None, None),
                        "invalid archive: entry has control characters",
                    )
                if any(ord(char) > 126 for char in filename):
                    return (
                        None,
                        None,
                        (None, None),
                        "invalid archive: entry has unsupported characters",
                    )
                if "\\" in filename or filename.startswith("/"):
                    return (
                        None,
                        None,
                        (None, None),
                        "invalid archive: unsafe entry path",
                    )
                bare = filename[:-1] if filename.endswith("/") else filename
                if "/" not in bare:
                    if filename.endswith("/"):
                        continue
                    rel = bare
                else:
                    rel = bare.split("/", 1)[1]
                if not rel:
                    return (
                        None,
                        None,
                        (None, None),
                        "invalid archive: unsafe entry path",
                    )
                parts = rel.split("/")
                if any(part in ("", ".", "..") for part in parts):
                    return (
                        None,
                        None,
                        (None, None),
                        "invalid archive: unsafe entry path",
                    )
                if filename.endswith("/"):
                    continue
                if rel in seen_paths:
                    return (
                        None,
                        None,
                        (None, None),
                        f"invalid archive: duplicate entry '{rel}'",
                    )
                seen_paths.add(rel)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    return (
                        None,
                        None,
                        (None, None),
                        f"invalid archive: entry '{rel}' is a symlink",
                    )
                if info.file_size < 0:
                    return (
                        None,
                        None,
                        (None, None),
                        f"invalid archive: entry '{rel}' has a bad size",
                    )
                if info.file_size > MAX_ZIP_MEMBER_BYTES:
                    return (
                        None,
                        None,
                        (None, None),
                        f"invalid archive: entry '{rel}' is too large "
                        f"({info.file_size} bytes)",
                    )
                total_size += info.file_size
                if total_size > MAX_ZIP_TOTAL_BYTES:
                    return (
                        None,
                        None,
                        (None, None),
                        "invalid archive: archive contents are too large "
                        f"(over {MAX_ZIP_TOTAL_BYTES} bytes)",
                    )
                if rel == "roles.json":
                    roles_infos.append(info)
                    continue
                entry = entry_path(filename)
                if entry is None:
                    continue
                if (
                    entry.suffix != ".md"
                    or entry.name.startswith("_")
                    or entry.name.casefold() == "readme.md"
                ):
                    continue
                if entry.parts[0] not in ("characters", "factions"):
                    continue
                parsed_entries.append((info, entry))

            if len(roles_infos) > 1:
                roles_error = "roles.json: duplicate archive entry"
            elif not roles_infos:
                roles_error = "roles.json: missing"
            else:
                roles_info = roles_infos[0]
                try:
                    raw = archive.read(roles_info)
                except Exception as exc:
                    roles_error = (
                        f"roles.json: cannot read archive entry: {one_line(exc)}"
                    )
                    raw = None
                if raw is not None:
                    if not raw:
                        roles_error = "roles.json: file is empty"
                    else:
                        try:
                            text = raw.decode("utf-8")
                        except UnicodeDecodeError:
                            roles_error = "roles.json: not valid UTF-8"
                            text = None
                        if text is not None:
                            try:
                                roles_data = parse_json_text(text)
                            except ValueError as exc:
                                roles_error = (
                                    f"roles.json: invalid JSON: {one_line(exc)}"
                                )
                            else:
                                role_errors = validate_roles_data(roles_data)
                                if role_errors:
                                    roles_error = "; ".join(role_errors)
                                    roles_data = None

            for info, entry in parsed_entries:
                rel = entry.as_posix()
                folder = entry.parts[0]
                try:
                    raw = archive.read(info)
                except Exception as exc:
                    if problems is not None:
                        problems.append(
                            f"{rel}: cannot read archive entry: {one_line(exc)}"
                        )
                    continue
                if not raw:
                    if problems is not None:
                        problems.append(f"{rel}: file is empty")
                    continue
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    if problems is not None:
                        problems.append(f"{rel}: not valid UTF-8")
                    continue
                for problem in text_line_problems(rel, text):
                    if problems is not None:
                        problems.append(problem)
                if folder == "characters":
                    counts["characters"] += 1
                    known.add(entry.stem)
                    file_id, id_errors = canon_id_problems(rel, text)
                    for problem in id_errors:
                        if problems is not None:
                            problems.append(problem)
                    if file_id:
                        known.add(file_id)
                elif folder == "factions":
                    counts["factions"] += 1
                    known.add(entry.stem)
    except Exception as exc:
        return (
            None,
            None,
            (None, None),
            f"invalid archive: {one_line(exc)}",
        )
    return counts, known, (roles_data, roles_error), None


def folder_sort_key(name):
    match = re.fullmatch(r"(?:issue-)?(\d+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def script_line_problems(script_file, text):
    errors = []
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
    return errors


def collect_refs_from_script(script_file, issue, text, errors):
    refs = []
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
            if token.startswith("CHR-") and not VALID_ID_RE.fullmatch(token):
                errors.append(
                    f"{script_file.as_posix()}: line {line_no}: "
                    f"Canon references field has invalid Canon ID '{token}'"
                )
                continue
            if not VALID_ID_RE.fullmatch(token) and not REF_TOKEN_RE.fullmatch(
                token
            ):
                errors.append(
                    f"{script_file.as_posix()}: line {line_no}: "
                    f"Canon references field has invalid reference '{token}'"
                )
                continue
            refs.append((issue, token))
    return refs


def panel_art_indices(root, panels_root, panels_ok, issue, errors):
    indices = set()
    if not panels_ok:
        return indices
    panels_dir = panels_root / issue
    if panels_dir.is_symlink():
        errors.append(
            f"{panels_dir.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
        return indices
    if not panels_dir.exists():
        return indices
    if not panels_dir.is_dir():
        errors.append(f"{panels_dir.as_posix()}: not a folder")
        return indices

    def walk(folder):
        if panel_spec.is_unreadable_dir(folder):
            errors.append(
                f"{folder.as_posix()}: cannot read folder: permission denied"
            )
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            errors.append(
                f"{folder.as_posix()}: cannot read folder: "
                f"{exc.strerror or exc}"
            )
            return
        for path in entries:
            if path.is_symlink():
                errors.append(
                    f"{path.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo"
                )
                continue
            if path.is_dir():
                if IMAGE_RE.match(path.name):
                    errors.append(
                        f"{path.as_posix()}: not a regular file"
                    )
                    continue
                if path.name.startswith("."):
                    continue
                walk(path)
                continue
            if not path.exists():
                errors.append(f"{path.as_posix()}: is not found")
                continue
            if not path.is_file():
                errors.append(f"{path.as_posix()}: not a regular file")
                continue
            if path.name.casefold() == "readme.md" or path.name.startswith("."):
                continue
            match = IMAGE_RE.match(path.name)
            if not match:
                continue
            try:
                info = path.stat()
            except OSError as exc:
                errors.append(
                    f"{path.as_posix()}: cannot read: {exc.strerror or exc}"
                )
                continue
            if info.st_size == 0:
                errors.append(f"{path.as_posix()}: file is empty")
                continue
            if info.st_size > MAX_IMAGE_BYTES:
                errors.append(
                    f"{path.as_posix()}: file is too large "
                    f"({info.st_size} bytes)"
                )
                continue
            if (info.st_mode & 0o444) == 0:
                errors.append(f"{path.as_posix()}: cannot read: permission denied")
                continue
            indices.add(int(match.group(1)))

    walk(panels_dir)
    return indices


def lettering_keys(root, lettering_root, lettering_ok, issue, errors):
    keys = set()
    if not lettering_ok:
        return keys
    lettering_file = lettering_root / f"{issue}.md"
    if panel_spec.has_symlink_component(root, lettering_file):
        errors.append(
            f"{lettering_file.as_posix()}: path is a symlink; "
            "refusing to read outside the repo"
        )
        return keys
    if not lettering_file.exists():
        return keys
    if not lettering_file.is_file():
        errors.append(f"{lettering_file.as_posix()}: not a regular file")
        return keys
    text, error = panel_spec.safe_read_text(root, lettering_file)
    if error:
        errors.append(error)
        return keys
    for line_no, line in enumerate(text.splitlines(), start=1):
        if any(
            (ord(char) < 32 and char != "\t") or ord(char) == 127
            for char in line
        ):
            errors.append(
                f"{lettering_file.as_posix()}: line {line_no}: "
                "contains control characters"
            )
            break
        if len(line) > MAX_LINE_LENGTH:
            errors.append(
                f"{lettering_file.as_posix()}: line {line_no}: line is too long "
                f"({len(line)} characters; max {MAX_LINE_LENGTH})"
            )
            break
    page = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            keys.add((page, int(panel_match.group(1))))
    return keys


def collect_book(root, errors):
    root = Path(root)
    issues = []
    refs = []

    script_dir = root / "script"
    records = []
    if panel_spec.has_symlink_component(root, script_dir):
        errors.append(
            "script: folder is a symlink; refusing to read outside the repo"
        )
    elif not script_dir.exists():
        errors.append("script/: folder is missing")
    elif not script_dir.is_dir():
        errors.append("script/: not a folder")
    elif panel_spec.is_unreadable_dir(script_dir):
        errors.append("script/: cannot read folder: permission denied")
    else:
        try:
            script_children = sorted(
                script_dir.iterdir(), key=lambda item: item.name
            )
        except OSError as exc:
            errors.append(
                f"script/: cannot read folder: {exc.strerror or exc}"
            )
            script_children = []
        for issue_dir in script_children:
            if issue_dir.name == ".gitkeep" or issue_dir.name.startswith("."):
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
                    f"{issue_dir.as_posix()}: cannot read folder: "
                    "permission denied"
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
                records.append({"name": issue_dir.name, "valid": False})
                continue
            if not script_file.exists():
                errors.append(f"{script_file.as_posix()}: is not found")
                records.append({"name": issue_dir.name, "valid": False})
                continue
            if not script_file.is_file():
                errors.append(f"{script_file.as_posix()}: not a regular file")
                records.append({"name": issue_dir.name, "valid": False})
                continue
            text, error = panel_spec.safe_read_text(root, script_file)
            if error:
                errors.append(error)
                records.append({"name": issue_dir.name, "valid": False})
                continue
            for problem in panel_spec.validate_script_text(script_file, text):
                if "Canon references field is empty" in problem:
                    continue
                errors.append(problem)
            errors.extend(script_line_problems(script_file, text))
            refs.extend(
                collect_refs_from_script(
                    script_file, issue_dir.name, text, errors
                )
            )
            pages = 0
            panels = []
            page = None
            for line in text.splitlines():
                page_match = PAGE_RE.match(line)
                if page_match:
                    pages += 1
                    page = int(page_match.group(1))
                    continue
                panel_match = PANEL_RE.match(line)
                if panel_match and page is not None:
                    panels.append((page, int(panel_match.group(1))))
            status_match = STATUS_RE.search(text)
            status = status_match.group(1).strip() if status_match else "missing"
            records.append(
                {
                    "name": issue_dir.name,
                    "valid": True,
                    "pages": pages,
                    "panels": panels,
                    "status": status,
                }
            )

    panels_root = root / "panels"
    panels_ok = True
    if panel_spec.has_symlink_component(root, panels_root):
        errors.append(
            "panels: folder is a symlink; refusing to read outside the repo"
        )
        panels_ok = False
    elif not panels_root.exists():
        errors.append("panels/: folder is missing")
        panels_ok = False
    elif not panels_root.is_dir():
        errors.append("panels/: not a folder")
        panels_ok = False
    elif panel_spec.is_unreadable_dir(panels_root):
        errors.append("panels/: cannot read folder: permission denied")
        panels_ok = False

    lettering_root = root / "lettering"
    lettering_ok = True
    if panel_spec.has_symlink_component(root, lettering_root):
        errors.append(
            "lettering: folder is a symlink; refusing to read outside the repo"
        )
        lettering_ok = False
    elif not lettering_root.exists():
        errors.append("lettering/: folder is missing")
        lettering_ok = False
    elif not lettering_root.is_dir():
        errors.append("lettering/: not a folder")
        lettering_ok = False
    elif panel_spec.is_unreadable_dir(lettering_root):
        errors.append("lettering/: cannot read folder: permission denied")
        lettering_ok = False

    for record in records:
        name = record["name"]
        if not record["valid"]:
            panel_art_indices(root, panels_root, panels_ok, name, errors)
            lettering_keys(root, lettering_root, lettering_ok, name, errors)
            continue
        panels = record["panels"]
        art_indices = panel_art_indices(
            root, panels_root, panels_ok, name, errors
        )
        with_art = sum(
            1 for index in range(1, len(panels) + 1) if index in art_indices
        )
        keys = lettering_keys(
            root, lettering_root, lettering_ok, name, errors
        )
        with_lettering = sum(1 for key in panels if key in keys)
        status = record["status"]
        issues.append(
            {
                "name": name,
                "pages": record["pages"],
                "panels": len(panels),
                "with_art": with_art,
                "with_lettering": with_lettering,
                "status": status,
                "final": status.lower() == "final",
            }
        )
    return issues, refs


def collect_issues(root, errors=None):
    local_errors = errors if errors is not None else []
    issues, _refs = collect_book(root, local_errors)
    return issues


def collect_references(root, errors=None):
    local_errors = errors if errors is not None else []
    _issues, refs = collect_book(root, local_errors)
    return refs


def unresolved_refs(refs, known):
    missing = []
    seen = set()
    for issue, ref in refs:
        if ref in known or (issue, ref) in seen:
            continue
        seen.add((issue, ref))
        missing.append((issue, ref))
    return missing


def build_blockers(
    canon_unreachable,
    canon_counts,
    missing_refs,
    empty_roles,
    issues,
):
    blockers = []
    if canon_unreachable:
        blockers.append(
            "Canon source cannot be reached: restore access to "
            f"{CANON_REPO} and run `python scripts/readiness.py` again."
        )
    else:
        if canon_counts and canon_counts["characters"] == 0 and canon_counts["factions"] == 0:
            blockers.append(
                "Canon has no characters or factions: add a character file in "
                "`characters/` with a `Canon ID: CHR-NNN` line and a matching "
                "file name, or a faction file in `factions/`, record it in "
                "`CANON-CHANGELOG.md`, and open a pull request in "
                f"{CANON_REPO}."
            )
        if missing_refs:
            details = ", ".join(
                f"{ref} (issue {issue})" for issue, ref in missing_refs
            )
            blockers.append(
                f"Canon references do not resolve ({details}): use an exact "
                "existing Canon ID or entry file name in `script/issue-NN/script.md`."
            )
    if empty_roles:
        blockers.append(
            f"Roles are still empty in the book ({', '.join(empty_roles)}): "
            "add people with those roles under `members` in `roles.json`."
        )
    if not issues:
        blockers.append(
            "No issue exists: run `python scripts/new_issue.py issue-01`, then fill "
            "`script/issue-01/script.md` with `## Page N` and `### Panel N` entries."
        )
    else:
        for issue in issues:
            name = issue["name"]
            if issue["pages"] == 0 or issue["panels"] == 0:
                blockers.append(
                    f"{name} has no scripted pages or panels: fill "
                    f"`script/{name}/script.md` with `## Page N` and "
                    "`### Panel N` entries."
                )
            elif issue["with_art"] < issue["panels"]:
                missing = issue["panels"] - issue["with_art"]
                blockers.append(
                    f"{name} has {missing} of {issue['panels']} panels without "
                    f"art: add panel images named `issue-NN_pNN_<stage>.<ext>` "
                    f"in `panels/{name}/`; a final issue also needs a `colors` "
                    "image for every panel."
                )
            elif issue["with_lettering"] < issue["panels"]:
                missing = issue["panels"] - issue["with_lettering"]
                blockers.append(
                    f"{name} has {missing} of {issue['panels']} panels without "
                    f"lettering: add `## Page N` and `### Panel N` entries in "
                    f"`lettering/{name}.md`."
                )
            elif not issue["final"]:
                blockers.append(
                    f"{name} is not final: finish review and set "
                    f"`Status: final` in `script/{name}/script.md`."
                )
    return blockers[:3]


def main():
    argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/readiness.py")
        return 0
    if argv:
        print(f"Error: unexpected argument '{argv[0]}'")
        return 1

    root = Path(".")
    book_roles, roles_error = read_book_roles(root)
    if book_roles is None:
        print(f"Error: cannot read own repo: {roles_error}")
        return 1

    local_errors = []
    issues, refs = collect_book(root, local_errors)

    archive_url = os.environ.get("CANON_ARCHIVE_URL", "").strip()
    if not archive_url:
        archive_url = DEFAULT_ARCHIVE_URL
    archive_bytes, fetch_error = fetch_canon_archive(archive_url)

    print("Readiness report for the first issue")
    canon_unreachable = False
    canon_counts = None
    known = set()
    canon_roles = None
    canon_roles_error = None
    archive_problems = []
    if fetch_error is not None:
        if fetch_error.startswith("invalid archive:"):
            for error in sorted(local_errors):
                print(f"Error: {error}")
            print(
                f"Error: canon archive is not usable ({CANON_REPO}): "
                f"{fetch_error}"
            )
            return 1
        canon_unreachable = True
        print(
            f"Canon source: cannot be reached ({CANON_REPO}: {fetch_error})."
        )
    else:
        canon_counts, known, roles_result, archive_error = read_canon(
            archive_bytes, problems=archive_problems
        )
        if archive_error is not None:
            for error in sorted(local_errors):
                print(f"Error: {error}")
            print(
                f"Error: canon archive is not usable ({CANON_REPO}: "
                f"{archive_url}): {archive_error}"
            )
            return 1
        canon_roles, canon_roles_error = roles_result
        if canon_roles_error is not None:
            for error in sorted(local_errors):
                print(f"Error: {error}")
            print(f"Error: canon roles.json is not usable: {canon_roles_error}")
            return 1
        if archive_problems:
            for problem in sorted(local_errors + archive_problems):
                print(f"Error: {problem}")
            return 1
        print(f"Canon source: reachable ({CANON_REPO}).")
        print(
            "Canon entries: "
            f"{part(canon_counts['characters'], 'character')}, "
            f"{part(canon_counts['factions'], 'faction')} exist."
        )

    missing_refs = []
    if not canon_unreachable:
        missing_refs = unresolved_refs(refs, known)
        if not refs:
            print("Canon references: none in issue scripts.")
        elif not missing_refs:
            print(
                f"Canon references: {part(len(refs), 'reference')}, all resolve in canon."
            )
        else:
            details = ", ".join(
                f"{ref} (issue {issue})" for issue, ref in missing_refs
            )
            print(f"Canon references: do not resolve: {details}.")

    print(f"Roles in book roles.json: {member_list(book_roles)}.")
    empty_roles = empty_book_roles(book_roles)
    print(
        "Roles still empty in book: "
        + (", ".join(empty_roles) if empty_roles else "none")
        + "."
    )

    if not canon_unreachable:
        print(f"Roles in canon roles.json: {member_list(canon_roles)}.")
        canon_empty = empty_canon_roles(canon_roles)
        print(
            "Roles still empty in canon: "
            + (", ".join(canon_empty) if canon_empty else "none")
            + "."
        )

    print(
        f"Issues: {part(len(issues), 'issue')} "
        + ("exists." if len(issues) == 1 else "exist.")
    )
    for issue in issues:
        status_text = (
            "Status final"
            if issue["final"]
            else f"Status not final ({issue['status']})"
        )
        print(
            f"Issue {issue['name']}: {part(issue['pages'], 'page')}, "
            f"{part(issue['panels'], 'panel')}, "
            f"{part(issue['with_art'], 'panel')} with art, "
            f"{part(issue['with_lettering'], 'panel')} with lettering, "
            f"{status_text}."
        )

    blockers = build_blockers(
        canon_unreachable,
        canon_counts,
        missing_refs,
        empty_roles,
        issues,
    )
    if blockers:
        print("Next steps:")
        for index, blocker in enumerate(blockers, start=1):
            print(f"{index}. {blocker}")
    else:
        print("Next steps: none.")

    if local_errors:
        for error in sorted(local_errors):
            print(f"Error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
