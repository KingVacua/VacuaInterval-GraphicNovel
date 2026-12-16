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

CANON_REPO = "KingVacua/VacuaInterval-Canon"
ENTRY_DIRS = ("characters", "factions", "timeline", "style-guide")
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


class Reference:
    __slots__ = ("book", "kind", "value", "expected_id", "line")

    def __init__(self, book, kind, value, expected_id=None, line=0):
        self.book = book
        self.kind = kind
        self.value = value
        self.expected_id = expected_id
        self.line = line


def span_distance(first, second):
    if first[1] <= second[0]:
        return second[0] - first[1]
    if second[1] <= first[0]:
        return first[0] - second[1]
    return 0


def is_placeholder_path(rel):
    path = PurePosixPath(rel)
    return path.name.startswith("_") or path.name.casefold() == "readme.md"


def book_markdown_files(root):
    files = []
    for path in root.rglob("*.md"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in SCAN_SKIP_DIRS for part in rel.parts):
            continue
        files.append(path)
    return sorted(files, key=lambda item: item.relative_to(root).as_posix())


def read_references(root):
    refs = []
    for path in book_markdown_files(root):
        book_rel = path.relative_to(root).as_posix()
        first_part = PurePosixPath(book_rel).parts[0]
        is_script = first_part in {"script", "issues"}
        text = path.read_text(encoding="utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), 1):
            path_matches = list(ENTRY_PATH_RE.finditer(line))
            id_matches = list(CANON_ID_RE.finditer(line))
            ref_match = REF_LINE_RE.match(line)
            path_infos = []
            for match in path_matches:
                canon_path = match.group(1)
                if canon_path.startswith("./"):
                    canon_path = canon_path[2:]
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
                        book_rel,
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
                            book_rel,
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
                if "/" in token or token.endswith(".md"):
                    continue
                if not ENTRY_NAME_RE.fullmatch(token):
                    continue
                refs.append(Reference(book_rel, "stem", token, None, line_no))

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
    if not path.exists():
        return False, "path does not exist"
    if not path.is_dir():
        return False, "path is not a directory"
    markers = ("CANON-CHANGELOG.md",) + ENTRY_DIRS + (".git",)
    if not any((path / marker).exists() for marker in markers):
        return False, "directory does not contain a canon repo"
    return True, ""


def canon_character_files(canon):
    base = canon / "characters"
    if not base.is_dir():
        return []
    files = []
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


def read_changelog(canon):
    path = canon / "CANON-CHANGELOG.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def verify_path(book_file, canon_path, expected_id, canon, changelog_text):
    target = canon / canon_path
    if not target.is_file():
        return [
            f"{book_file}: canon path '{canon_path}' is missing from the canon "
            "repo (does not exist)"
        ]
    text = target.read_text(encoding="utf-8", errors="replace")
    folder = PurePosixPath(canon_path).parts[0]
    file_id = canon_id_of(text)
    if folder == "characters" or expected_id:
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
        elif folder == "characters" and file_id is None:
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


def verify_id_ref(ref, canon, changelog_text):
    matches = []
    for path in canon_character_files(canon):
        text = path.read_text(encoding="utf-8", errors="replace")
        if ref.value in canon_ids_in_text(text):
            matches.append(path.relative_to(canon).as_posix())
    if not matches:
        return [
            f"{ref.book}: canon path 'characters/' is missing a file with "
            f"Canon ID '{ref.value}' (does not exist)"
        ]
    errors = []
    for canon_path in matches:
        errors.extend(
            verify_path(
                ref.book,
                canon_path,
                ref.value,
                canon,
                changelog_text,
            )
        )
    return errors


def verify_stem_ref(ref, canon, changelog_text):
    filename = ref.value
    if not filename.casefold().endswith(".md"):
        filename += ".md"
    candidates = [f"{folder}/{filename}" for folder in ENTRY_DIRS]
    existing = [path for path in candidates if (canon / path).is_file()]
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
            )
        )
    return errors


def resolve_canon_path(args):
    if args.canon is not None and args.canon.strip():
        raw = args.canon.strip()
        return Path(raw), raw
    for key in ENV_KEYS:
        raw = os.environ.get(key, "").strip()
        if raw:
            return Path(raw), raw
    for candidate in DEFAULT_CANON_PATHS:
        if candidate.is_dir():
            return candidate, candidate.as_posix()
    first = DEFAULT_CANON_PATHS[0]
    return first, first.as_posix()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
    args = parser.parse_args()
    if args.canon is None and args.canon_pos is not None:
        args.canon = args.canon_pos

    root = Path(args.root)
    canon, canon_display = resolve_canon_path(args)
    available, reason = canon_available(canon)
    if not available:
        print(
            "Canon live check skipped: canon repo not available at "
            f"{canon_display} ({reason})"
        )
        return 0

    refs = read_references(root)
    changelog_text = read_changelog(canon)
    errors = []
    for ref in refs:
        if ref.kind == "path":
            errors.extend(
                verify_path(
                    ref.book,
                    ref.value,
                    ref.expected_id,
                    canon,
                    changelog_text,
                )
            )
        elif ref.kind == "id":
            errors.extend(verify_id_ref(ref, canon, changelog_text))
        else:
            errors.extend(verify_stem_ref(ref, canon, changelog_text))

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        return 1
    print("OK: live canon references passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
