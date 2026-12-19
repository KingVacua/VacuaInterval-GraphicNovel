#!/usr/bin/env python3
"""Check book canon references against a live checkout of the Canon repo.

Reads every canon reference in the book's scripts and docs:
  - paths under characters/, factions/, timeline/ and style-guide/
  - Canon references lines (Canon IDs, file stems or paths)
  - Canon IDs (CHR-NNN) named in scripts or docs

For each reference checks that the canon file exists, that the Canon ID it
names is in that file, and that CANON-CHANGELOG.md has a line for it. When the
canon repo is not available, prints one plain line with the reason and exits 0
so a laptop without a clone is not blocked.

Usage:
  python scripts/canon_live_check.py --canon ../VacuaInterval-Canon
  python scripts/canon_live_check.py ../VacuaInterval-Canon
  CANON_REPO_PATH=../VacuaInterval-Canon python scripts/canon_live_check.py
"""
import argparse
import os
import re
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

CANON_REPO = "KingVacua/VacuaInterval-Canon"
ENTRY_DIRS = ("characters", "factions", "timeline", "style-guide")
ID_PREFIXES = {"characters": "CHR", "factions": "FCT", "timeline": "EVT"}
ENTRY_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_/-])(?:\./)?"
    r"((?:characters|factions|timeline|style-guide)/"
    r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.md)"
    r"(?![A-Za-z0-9_/-])"
)
CANON_ID_RE = re.compile(r"\bCHR-\d{3}\b")
ID_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?Canon ID:\s*(CHR-\d{3})\s*$", re.M
)
ID_FIELD_RE = re.compile(r"^\s*(?:[-*]\s*)?Canon ID\s*:(.*)$")
VALID_ID_RE = re.compile(r"^[A-Z]{3}-[0-9]{3}$")
REF_LINE_RE = re.compile(r"^Canon references[^:]*:\s*(.*)$")
ENTRY_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
TEMPLATE_ID = "CHR-000"
SCAN_SKIP_DIRS = {
    ".git",
    ".github",
    "build",
    "node_modules",
    "__pycache__",
    "tests",
}
ENV_KEYS = (
    "CANON_REPO_PATH",
    "CANON_CLONE",
    "CANON_PATH",
    "CANON_DIR",
    "CANON_LIVE_PATH",
)
DEFAULT_CANON_PATHS = (
    Path("../VacuaInterval-Canon"),
    Path("../canon"),
    Path("canon"),
)
MAX_LINE_LENGTH = 2000


class LiveArgumentError(Exception):
    """Bad command line arguments."""


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain error line for bad arguments."""

    def error(self, message):
        raise LiveArgumentError(message)


class Reference:
    __slots__ = ("book", "kind", "value", "expected_id", "line")

    def __init__(self, book, kind, value, expected_id=None, line=0):
        self.book = book
        self.kind = kind
        self.value = value
        self.expected_id = expected_id
        self.line = line


def one_line(text):
    return (
        str(text)
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("\x00", " ")
        .strip()
    )


def span_distance(first, second):
    if first[1] <= second[0]:
        return second[0] - first[1]
    if second[1] <= first[0]:
        return first[0] - second[1]
    return 0


def is_placeholder_path(rel):
    path = PurePosixPath(rel)
    return path.name.startswith("_") or path.name.casefold() == "readme.md"


def normalize_read_error(root, rel, error):
    path = root / rel
    shown = path.as_posix()
    if error.startswith(shown):
        return rel + error[len(shown):]
    return error


def has_symlink_below(root, rel):
    current = Path(root)
    for part in PurePosixPath(rel).parts:
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
    return False


def read_inside(root, rel):
    text, error = panel_spec.safe_read_text(root, root / rel)
    if error:
        return None, normalize_read_error(root, rel, error)
    return text, None


def line_problems(rel, text):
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


def walk_book_markdown(root, errors):
    files = []

    def walk(rel_dir):
        folder = root / rel_dir if rel_dir else root
        shown = rel_dir or "."
        if panel_spec.is_unreadable_dir(folder):
            errors.append(f"{shown}: cannot read folder: permission denied")
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            errors.append(
                f"{shown}: cannot read folder: {exc.strerror or exc}"
            )
            return
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            if entry.is_symlink():
                errors.append(
                    f"{rel}: path is a symlink; refusing to read outside the repo"
                )
                continue
            if entry.is_dir():
                if entry.name in SCAN_SKIP_DIRS:
                    continue
                if entry.name.lower().endswith(".md"):
                    errors.append(f"{rel}: not a regular file")
                    continue
                walk(rel)
                continue
            if entry.is_file():
                if entry.name.lower().endswith(".md"):
                    files.append(rel)
                continue
            if entry.name.lower().endswith(".md"):
                errors.append(f"{rel}: not a regular file")

    walk("")
    return sorted(files)


def book_markdown_files(root):
    errors = []
    root = Path(root)
    return [root / rel for rel in walk_book_markdown(root, errors)]


def parse_canon_id(rel, text, folder):
    values = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        match = ID_FIELD_RE.match(line)
        if match:
            values.append((line_no, match.group(1).strip()))
    if not values:
        if folder == "characters":
            return None, [f"{rel}: Canon ID field is missing"]
        return None, []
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
    prefix = ID_PREFIXES.get(folder)
    if prefix and not value.startswith(prefix + "-"):
        return None, [
            f"{rel}: line {line_no}: Canon ID field must start with '{prefix}-'"
        ]
    if value in ("CHR-000", "FCT-000", "EVT-000"):
        return None, [
            f"{rel}: line {line_no}: Canon ID field must not be a template ID"
        ]
    if folder == "characters" and value != TEMPLATE_ID and not value.startswith(
        "CHR-"
    ):
        return None, [
            f"{rel}: line {line_no}: Canon ID field is not a character ID"
        ]
    return value, []


def parse_book_references(rel, text, errors):
    refs = []
    seen_ref_lines = 0
    is_script = PurePosixPath(rel).parts[0] in {"script", "issues"}
    for line_no, line in enumerate(text.splitlines(), start=1):
        if line.startswith("Canon references"):
            if not REF_LINE_RE.match(line):
                errors.append(
                    f"{rel}: line {line_no}: Canon references field is "
                    "malformed; add a colon after the heading"
                )
                continue
        ref_match = REF_LINE_RE.match(line)
        path_matches = list(ENTRY_PATH_RE.finditer(line))
        id_matches = list(CANON_ID_RE.finditer(line))
        if ref_match:
            seen_ref_lines += 1
            if seen_ref_lines > 1:
                errors.append(
                    f"{rel}: line {line_no}: Canon references field is duplicated"
                )
                continue
            value = ref_match.group(1).strip()
            if len(value) > 500:
                errors.append(
                    f"{rel}: line {line_no}: Canon references field is too long "
                    f"({len(value)} characters; max 500)"
                )
                continue
            if any(
                (ord(char) < 32 and char != "\t") or ord(char) == 127
                for char in value
            ):
                errors.append(
                    f"{rel}: line {line_no}: Canon references field contains "
                    "control characters"
                )
                continue
            if any(ord(char) > 126 for char in value):
                errors.append(
                    f"{rel}: line {line_no}: Canon references field contains "
                    "unsupported characters"
                )
                continue
            if value.lower() in ("null", "true", "false") or value.startswith(
                ("[", "{")
            ):
                errors.append(
                    f"{rel}: line {line_no}: Canon references field must be text"
                )
                continue

        path_infos = []
        for match in path_matches:
            canon_path = match.group(1)
            if canon_path.startswith("./"):
                canon_path = canon_path[2:]
            parts = PurePosixPath(canon_path).parts
            safe = (
                bool(parts)
                and not canon_path.startswith("/")
                and "\\" not in canon_path
                and all(part not in ("", ".", "..") for part in parts)
                and parts[0] in ENTRY_DIRS
            )
            if not safe:
                errors.append(
                    f"{rel}: line {line_no}: Canon references field has invalid "
                    f"canon path '{canon_path}'"
                )
                continue
            path_infos.append(
                {
                    "path": canon_path,
                    "span": match.span(),
                    "entry": not is_placeholder_path(canon_path),
                    "expected_id": None,
                }
            )

        assigned_id_spans = set()
        for id_match in id_matches:
            id_value = id_match.group(0)
            choices = []
            for info in path_infos:
                if not info["entry"]:
                    continue
                if (
                    info["expected_id"] is not None
                    and info["expected_id"] != id_value
                ):
                    continue
                choices.append(
                    (span_distance(id_match.span(), info["span"]), info)
                )
            if not choices:
                continue
            distance, info = min(choices, key=lambda item: item[0])
            if distance <= 80:
                info["expected_id"] = id_value
                assigned_id_spans.add(id_match.span())

        for info in path_infos:
            if not info["entry"]:
                continue
            refs.append(
                Reference(
                    rel,
                    "path",
                    info["path"],
                    info["expected_id"],
                    line_no,
                )
            )

        for id_match in id_matches:
            if id_match.span() in assigned_id_spans:
                continue
            if is_script or ref_match:
                refs.append(
                    Reference(
                        rel,
                        "id",
                        id_match.group(0),
                        None,
                        line_no,
                    )
                )

        if not ref_match:
            continue
        value_start = ref_match.start(1)
        value_chars = list(line[value_start:])
        removed = [match.span() for match in path_matches]
        removed.extend(assigned_id_spans)
        for start, end in removed:
            start -= value_start
            end -= value_start
            start = max(start, 0)
            end = min(end, len(value_chars))
            for index in range(start, end):
                value_chars[index] = " "
        cleaned = "".join(value_chars)
        for raw in re.split(r"[\s,;]+", cleaned):
            token = raw.strip("()[]{}<>\"'`.,:")
            if not token:
                continue
            if token.casefold() in {"none", "n/a", "na", "-", "--"}:
                continue
            if CANON_ID_RE.fullmatch(token):
                continue
            if token.startswith("CHR-") and not CANON_ID_RE.fullmatch(token):
                errors.append(
                    f"{rel}: line {line_no}: Canon references field has invalid "
                    f"Canon ID '{token}'"
                )
                continue
            if "/" in token or token.endswith(".md"):
                errors.append(
                    f"{rel}: line {line_no}: Canon references field has invalid "
                    f"reference '{token}'"
                )
                continue
            if not ENTRY_NAME_RE.fullmatch(token):
                errors.append(
                    f"{rel}: line {line_no}: Canon references field has invalid "
                    f"reference '{token}'"
                )
                continue
            refs.append(Reference(rel, "stem", token, None, line_no))
    return refs


def read_references(root, errors=None):
    local_errors = errors if errors is not None else []
    refs = []
    root = Path(root)
    markdown_files = walk_book_markdown(root, local_errors)
    for rel in markdown_files:
        text, error = read_inside(root, rel)
        if error:
            local_errors.append(error)
            continue
        local_errors.extend(line_problems(rel, text))
        refs.extend(parse_book_references(rel, text, local_errors))
    unique = []
    seen = set()
    for ref in refs:
        key = (ref.book, ref.kind, ref.value, ref.expected_id, ref.line)
        if key in seen:
            continue
        seen.add(key)
        unique.append(ref)
    return unique


def canon_available(path):
    path = Path(path)
    if not path.exists():
        return False, "path does not exist"
    if path.is_symlink():
        return False, "path is a symlink"
    if not path.is_dir():
        return False, "path is not a directory"
    markers = ("CANON-CHANGELOG.md",) + ENTRY_DIRS + (".git",)
    if not any((path / marker).exists() for marker in markers):
        return False, "directory does not contain a canon repo"
    return True, ""


def scan_canon_entries(canon, errors):
    entries = {}
    ids = {}

    def walk(folder_rel):
        folder_path = canon / folder_rel
        parts = PurePosixPath(folder_rel).parts
        name = parts[-1]
        if has_symlink_below(canon, folder_rel):
            errors.append(
                f"{folder_rel}: path is a symlink; refusing to read outside the repo"
            )
            return
        if not folder_path.exists():
            return
        if not folder_path.is_dir():
            errors.append(f"{folder_rel}: not a folder")
            return
        if panel_spec.is_unreadable_dir(folder_path):
            errors.append(f"{folder_rel}: cannot read folder: permission denied")
            return
        try:
            children = sorted(folder_path.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            errors.append(
                f"{folder_rel}: cannot read folder: {exc.strerror or exc}"
            )
            return
        for entry in children:
            rel = f"{folder_rel}/{entry.name}"
            if entry.is_symlink():
                errors.append(
                    f"{rel}: path is a symlink; refusing to read outside the repo"
                )
                continue
            if entry.is_dir():
                if entry.name in {".git", "__pycache__"}:
                    continue
                if entry.name.lower().endswith(".md"):
                    errors.append(f"{rel}: not a regular file")
                    continue
                walk(rel)
                continue
            if entry.name.lower().endswith(".md"):
                if (
                    entry.name.startswith("_")
                    or entry.name.casefold() == "readme.md"
                ):
                    continue
                if not entry.is_file():
                    errors.append(f"{rel}: not a regular file")
                    continue
                text, error = read_inside(canon, rel)
                if error:
                    errors.append(error)
                    continue
                errors.extend(line_problems(rel, text))
                folder = parts[0]
                file_id, id_errors = parse_canon_id(rel, text, folder)
                errors.extend(id_errors)
                entries[rel] = {"text": text, "id": file_id}
                if file_id:
                    ids.setdefault(file_id, []).append(rel)

    for folder in ENTRY_DIRS:
        walk(folder)
    for file_id, rels in sorted(ids.items()):
        if len(rels) > 1:
            errors.append(
                f"Canon ID '{file_id}' is duplicated in: {', '.join(rels)}"
            )
    return entries, ids


def canon_character_files(canon):
    files = []
    base = Path(canon) / "characters"
    if not base.is_dir() or base.is_symlink():
        return files
    for path in sorted(base.rglob("*.md")):
        if not path.is_file():
            continue
        if path.name.startswith("_") or path.name.casefold() == "readme.md":
            continue
        files.append(path)
    return files


def canon_ids_in_text(text):
    return [
        match
        for match in ID_LINE_RE.findall(text)
        if match != TEMPLATE_ID
    ]


def canon_id_of(text):
    ids = canon_ids_in_text(text)
    return ids[0] if ids else None


def changelog_has_line(changelog_text, candidates):
    if not changelog_text:
        return False
    unique = []
    for candidate in candidates:
        if candidate and candidate not in unique:
            unique.append(candidate)
    for line in changelog_text.splitlines():
        for candidate in unique:
            pattern = (
                r"(?<![A-Za-z0-9_-])"
                + re.escape(candidate)
                + r"(?![A-Za-z0-9_-])"
            )
            if re.search(pattern, line):
                return True
    return False


def read_changelog(canon, errors=None):
    canon = Path(canon)
    rel = "CANON-CHANGELOG.md"
    local_errors = errors if errors is not None else []
    path = canon / rel
    if has_symlink_below(canon, rel):
        local_errors.append(
            f"{rel}: path is a symlink; refusing to read outside the repo"
        )
        return ""
    if not path.exists():
        local_errors.append(f"{rel}: is not found")
        return ""
    if not path.is_file():
        local_errors.append(f"{rel}: not a regular file")
        return ""
    text, error = read_inside(canon, rel)
    if error:
        local_errors.append(error)
        return ""
    local_errors.extend(line_problems(rel, text))
    return text


def safe_canon_path(canon_path):
    parts = PurePosixPath(canon_path).parts
    return (
        bool(parts)
        and not canon_path.startswith("/")
        and "\\" not in canon_path
        and all(part not in ("", ".", "..") for part in parts)
        and parts[0] in ENTRY_DIRS
    )


def verify_path(
    book_file,
    canon_path,
    expected_id,
    canon,
    changelog_text,
    entries=None,
    folder=None,
):
    if not safe_canon_path(canon_path):
        return [
            f"{book_file}: canon path '{canon_path}' is not a safe canon path"
        ]
    canon = Path(canon)
    target = canon / canon_path
    if has_symlink_below(canon, canon_path):
        return [
            f"{book_file}: canon path '{canon_path}' is a symlink; "
            "refusing to read outside the repo"
        ]
    if not target.exists():
        return [
            f"{book_file}: canon path '{canon_path}' is missing from the canon "
            "repo (does not exist)"
        ]
    if not target.is_file():
        return [
            f"{book_file}: canon path '{canon_path}' is not a regular file"
        ]
    info = entries.get(canon_path) if entries is not None else None
    if info is None:
        text, error = read_inside(canon, canon_path)
        if error:
            return [f"{book_file}: canon path '{canon_path}': {error}"]
        file_id, id_errors = parse_canon_id(
            canon_path,
            text,
            PurePosixPath(canon_path).parts[0],
        )
        if id_errors:
            return [
                f"{book_file}: canon path '{canon_path}': {problem}"
                for problem in id_errors
            ]
    else:
        text = info["text"]
        file_id = info["id"]
    part = PurePosixPath(canon_path).parts[0]
    if part == "characters" or expected_id:
        if expected_id:
            if file_id is None:
                return [
                    f"{book_file}: canon path '{canon_path}' is missing Canon ID "
                    f"'{expected_id}'"
                ]
            if file_id != expected_id:
                return [
                    f"{book_file}: canon path '{canon_path}' is missing Canon ID "
                    f"'{expected_id}' (file has '{file_id}')"
                ]
        elif part == "characters" and file_id is None:
            return [
                f"{book_file}: canon path '{canon_path}' is missing Canon ID"
            ]
    candidates = [canon_path, PurePosixPath(canon_path).stem]
    if expected_id:
        candidates.append(expected_id)
    if file_id:
        candidates.append(file_id)
    if not changelog_has_line(changelog_text, candidates):
        return [
            f"{book_file}: canon path '{canon_path}' is missing a changelog "
            "line in CANON-CHANGELOG.md"
        ]
    return []


def verify_id_ref(ref, canon, changelog_text, entries=None, char_ids=None):
    if char_ids is not None:
        matches = list(char_ids.get(ref.value, []))
    else:
        matches = []
        for path in canon_character_files(canon):
            rel = path.relative_to(canon).as_posix()
            text, error = read_inside(canon, rel)
            if error:
                continue
            if ref.value in canon_ids_in_text(text):
                matches.append(rel)
    if not matches:
        return [
            f"{ref.book}: canon path 'characters/' is missing a file with "
            f"Canon ID '{ref.value}' (does not exist)"
        ]
    errors = []
    for canon_path in sorted(matches):
        errors.extend(
            verify_path(
                ref.book,
                canon_path,
                ref.value,
                canon,
                changelog_text,
                entries=entries,
            )
        )
    return errors


def verify_stem_ref(ref, canon, changelog_text, entries=None):
    filename = ref.value
    if not filename.casefold().endswith(".md"):
        filename += ".md"
    candidates = [f"{folder}/{filename}" for folder in ENTRY_DIRS]
    existing = []
    for path in candidates:
        target = Path(canon) / path
        if (
            target.exists()
            or target.is_symlink()
        ):
            existing.append(path)
    if not existing:
        tried = ", ".join(f"'{path}'" for path in candidates)
        return [
            f"{ref.book}: canon reference '{ref.value}' does not exist at "
            f"canon path {tried}"
        ]
    errors = []
    for canon_path in existing:
        errors.extend(
            verify_path(
                ref.book,
                canon_path,
                None,
                canon,
                changelog_text,
                entries=entries,
            )
        )
    return errors


def resolve_canon_path(args):
    if args.canon is not None:
        raw = args.canon.strip()
        return Path(raw), raw
    for key in ENV_KEYS:
        raw = os.environ.get(key, "").strip()
        if raw:
            return Path(raw), raw
    for candidate in DEFAULT_CANON_PATHS:
        if candidate.exists() or candidate.is_symlink():
            return candidate, candidate.as_posix()
    first = DEFAULT_CANON_PATHS[0]
    return first, first.as_posix()


def main():
    parser = PlainArgumentParser(description=__doc__, add_help=False)
    parser.add_argument(
        "--canon",
        "--canon-path",
        "--canon-repo",
        "--canon-root",
        "--canon-clone",
        dest="canon",
        help="path to a local clone of KingVacua/VacuaInterval-Canon",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="book repository root (default: current directory)",
    )
    parser.add_argument(
        "canon_pos",
        nargs="?",
        help="optional positional path to a local canon clone",
    )
    argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        parser.print_help()
        return 0
    try:
        args = parser.parse_args(argv)
    except LiveArgumentError as exc:
        print(f"Error: {exc}")
        return 1
    if args.canon is not None and not args.canon.strip():
        print("Error: --canon value must not be empty")
        return 1
    if not str(args.root).strip():
        print("Error: --root value must not be empty")
        return 1
    if args.canon is not None and args.canon_pos is not None:
        print("Error: give the canon path only once")
        return 1
    if args.canon is None and args.canon_pos is not None:
        args.canon = args.canon_pos

    root = Path(args.root)
    if root.is_symlink():
        print(
            f"Error: book root '{root.as_posix()}' is a symlink; "
            "refusing to read outside the repo"
        )
        return 1
    if not root.exists():
        print(f"Error: book root '{root.as_posix()}' is not found")
        return 1
    if not root.is_dir():
        print(f"Error: book root '{root.as_posix()}' is not a folder")
        return 1
    if panel_spec.is_unreadable_dir(root):
        print(
            f"Error: book root '{root.as_posix()}': cannot read folder: "
            "permission denied"
        )
        return 1
    root = root.resolve()

    canon, canon_display = resolve_canon_path(args)
    if canon.is_symlink():
        print(
            f"Error: canon path '{canon_display}' is a symlink; "
            "refusing to read outside the repo"
        )
        return 1
    if not canon.exists():
        print(
            "Canon live check skipped: canon repo not available at "
            f"{canon_display} (path does not exist)"
        )
        return 0
    if not canon.is_dir():
        print(f"Error: canon path '{canon_display}' is not a directory")
        return 1
    if panel_spec.is_unreadable_dir(canon):
        print(
            f"Error: canon path '{canon_display}': cannot read folder: "
            "permission denied"
        )
        return 1
    markers = ("CANON-CHANGELOG.md",) + ENTRY_DIRS + (".git",)
    if not any((canon / marker).exists() for marker in markers):
        print(
            f"Error: canon path '{canon_display}': directory does not contain "
            "a canon repo"
        )
        return 1
    canon = canon.resolve()

    errors = []
    refs = read_references(root, errors)
    changelog_text = read_changelog(canon, errors)
    entries, char_ids = scan_canon_entries(canon, errors)

    for ref in refs:
        if ref.kind == "path":
            errors.extend(
                verify_path(
                    ref.book,
                    ref.value,
                    ref.expected_id,
                    canon,
                    changelog_text,
                    entries=entries,
                )
            )
        elif ref.kind == "id":
            errors.extend(
                verify_id_ref(
                    ref,
                    canon,
                    changelog_text,
                    entries=entries,
                    char_ids=char_ids,
                )
            )
        else:
            errors.extend(
                verify_stem_ref(
                    ref,
                    canon,
                    changelog_text,
                    entries=entries,
                )
            )

    if errors:
        errors = sorted(errors)
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        return 1
    print("OK: live canon references passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
