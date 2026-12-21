#!/usr/bin/env python3
"""Check that art files are real files, not unresolved Git LFS pointers.

Usage:
  python scripts/lfs_check.py
  python scripts/lfs_check.py --help

The check walks panels/, pages/ and lettering/ and reads only the first 200
bytes of each file. A file that starts with the Git LFS pointer line is
refused with one plain Error line that tells the user to run git lfs pull.
It also checks that .gitattributes has an LFS rule for each picture type the
repo uses (png, jpg, jpeg and any other picture types it already lists). An
uncovered picture type, or an uncovered picture over the print file size cap,
prints one plain Warning line and still exits 0.

Empty or missing folders print 'ok (0 files checked, 0 pointers found, '
'0 types not covered)' and exit 0. Bad input, an unreadable file or a symlink
prints one plain Error line and exits 1. It writes no files and makes no
network calls.
"""
import fnmatch
import json
import math
import stat
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

READ_BYTES = 200
POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"
ATTR_REL = ".gitattributes"
PRINT_RULES_REL = "spec/print_rules.json"
SCAN_DIRS = ("panels", "pages", "lettering")
REQUIRED_PICTURE_TYPES = (".jpeg", ".jpg", ".png")
PICTURE_EXTENSIONS = {
    ".ai",
    ".avif",
    ".bmp",
    ".clip",
    ".gif",
    ".heic",
    ".jpeg",
    ".jpg",
    ".kra",
    ".pdf",
    ".png",
    ".psd",
    ".svg",
    ".tif",
    ".tiff",
    ".webp",
}


class LfsError(Exception):
    """One plain error line for bad input."""


class LfsPointerError(Exception):
    """One plain refusal line for an unresolved LFS pointer."""


def clean_text(value):
    return "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(value)
    )


def shown(path):
    return clean_text(Path(path).as_posix())


def plain_text(value):
    return " ".join(str(value).split())


def fmt_number(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return f"{value:g}" if isinstance(value, float) else str(value)


def short_arg(raw, limit=80):
    text = clean_text(raw)
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def first_bytes(path):
    """Return at most the first 200 bytes of one file."""
    with Path(path).open("rb") as handle:
        return handle.read(READ_BYTES)


def is_pointer(data):
    return bytes(data).startswith(POINTER_PREFIX)


def pointer_message(path):
    return (
        f"{clean_text(Path(path).as_posix())} is an LFS pointer, "
        "not a picture. Run git lfs pull."
    )


def load_lfs_patterns(root):
    rel = Path(ATTR_REL)
    if panel_spec.has_symlink_component(root, rel):
        raise LfsError(
            f"{ATTR_REL}: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, root / rel):
        raise LfsError(f"{ATTR_REL}: path is outside the repository")
    path = root / rel
    if not path.exists():
        raise LfsError(f"{ATTR_REL} is missing")
    if not path.is_file():
        raise LfsError(f"{ATTR_REL}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise LfsError(error)
    patterns = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        if "filter=lfs" not in parts[1:]:
            continue
        patterns.append(parts[0])
    return patterns


def covered_extensions(patterns):
    extensions = set()
    for pattern in patterns:
        low = pattern.lower()
        if not low.startswith("*.") or low.count("*") != 1:
            continue
        if "/" in low or "\\" in low:
            continue
        ext = low[1:]
        if ext.startswith(".") and "." not in ext[1:]:
            extensions.add(ext)
    return extensions


def is_covered(rel, patterns):
    name = rel.name.lower()
    full = rel.as_posix().lower()
    for pattern in patterns:
        low = pattern.lower()
        if fnmatch.fnmatch(name, low) or fnmatch.fnmatch(full, low):
            return True
    return False


def load_size_cap(root):
    rel = Path(PRINT_RULES_REL)
    if panel_spec.has_symlink_component(root, rel):
        raise LfsError(
            f"{PRINT_RULES_REL}: path is a symlink; refusing to read "
            "outside the repo"
        )
    if not panel_spec.is_within(root, root / rel):
        raise LfsError(f"{PRINT_RULES_REL}: path is outside the repository")
    path = root / rel
    if not path.exists():
        raise LfsError(f"{PRINT_RULES_REL} is missing")
    if not path.is_file():
        raise LfsError(f"{PRINT_RULES_REL}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise LfsError(error)
    try:
        data = json.loads(text)
    except (ValueError, UnicodeDecodeError) as exc:
        reason = " ".join(str(exc).splitlines())
        raise LfsError(f"{PRINT_RULES_REL}: invalid JSON: {reason}") from None
    if not isinstance(data, dict):
        raise LfsError(f"{PRINT_RULES_REL}: top level must be a JSON object")
    size_cap = data.get("size_cap")
    file_mb = size_cap.get("file_mb") if isinstance(size_cap, dict) else None
    if (
        isinstance(file_mb, bool)
        or not isinstance(file_mb, (int, float))
        or not math.isfinite(float(file_mb))
        or float(file_mb) <= 0
    ):
        raise LfsError(
            f"{PRINT_RULES_REL}: size_cap file_mb must be a positive number"
        )
    return float(file_mb)


def check_repo(root):
    patterns = load_lfs_patterns(root)
    cap_mb = None
    covered = covered_extensions(patterns)
    files_checked = 0
    pointer_lines = []
    errors = []
    file_warnings = []
    uncovered = set()

    def walk(folder, rel_folder):
        nonlocal files_checked, cap_mb
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            errors.append(
                f"{shown(rel_folder)}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            )
            return
        for entry in entries:
            if entry.name.startswith(".") or entry.name.lower() == "readme.md":
                continue
            rel = rel_folder / entry.name
            rel_text = shown(rel)
            if entry.is_symlink():
                errors.append(
                    f"{rel_text}: path is a symlink; refusing to read "
                    "outside the repo"
                )
                continue
            if entry.is_dir():
                if panel_spec.is_unreadable_dir(entry):
                    errors.append(
                        f"{rel_text}: cannot read folder: permission denied"
                    )
                    continue
                walk(entry, rel)
                continue
            try:
                info = entry.stat()
            except OSError as exc:
                errors.append(
                    f"{rel_text}: cannot read: "
                    f"{exc.strerror or 'cannot read'}"
                )
                continue
            if not stat.S_ISREG(info.st_mode):
                errors.append(f"{rel_text}: not a regular file")
                continue
            if (info.st_mode & 0o444) == 0:
                errors.append(f"{rel_text}: cannot read: permission denied")
                continue
            try:
                data = first_bytes(entry)
            except OSError as exc:
                errors.append(
                    f"{rel_text}: cannot read: "
                    f"{exc.strerror or 'cannot read'}"
                )
                continue
            files_checked += 1
            if is_pointer(data):
                pointer_lines.append(pointer_message(rel))
                continue
            suffix = entry.suffix.lower()
            if suffix not in PICTURE_EXTENSIONS:
                continue
            if suffix not in covered and not is_covered(rel, patterns):
                uncovered.add(suffix)
                if cap_mb is None:
                    cap_mb = load_size_cap(root)
                cap_bytes = cap_mb * 1024 * 1024
                if info.st_size > cap_bytes:
                    size_mb = info.st_size / (1024 * 1024)
                    file_warnings.append(
                        f"{rel_text} has no LFS rule and is "
                        f"{size_mb:.1f} MB, over the {fmt_number(cap_mb)} MB cap."
                    )

    for dirname in SCAN_DIRS:
        rel = Path(dirname)
        if panel_spec.has_symlink_component(root, rel):
            errors.append(
                f"{dirname}: path is a symlink; refusing to read outside "
                "the repo"
            )
            continue
        if not panel_spec.is_within(root, root / rel):
            errors.append(f"{dirname}: path is outside the repository")
            continue
        path = root / rel
        if not path.exists():
            continue
        if not path.is_dir():
            errors.append(f"{dirname}: not a folder")
            continue
        if panel_spec.is_unreadable_dir(path):
            errors.append(f"{dirname}: cannot read folder: permission denied")
            continue
        walk(path, rel)

    for ext in REQUIRED_PICTURE_TYPES:
        if ext not in covered:
            uncovered.add(ext)

    warnings = [
        f"picture type {ext} is not covered by {ATTR_REL}."
        for ext in sorted(uncovered)
    ]
    warnings.extend(sorted(file_warnings))
    return {
        "files": files_checked,
        "pointers": pointer_lines,
        "errors": errors,
        "warnings": warnings,
        "uncovered": len(uncovered),
    }


def print_usage():
    print(
        "Usage: python scripts/lfs_check.py\n"
        "\n"
        "Walk panels/, pages/ and lettering/ and read only the first 200\n"
        "bytes of each file. Refuse an unresolved Git LFS pointer with one\n"
        "plain Error line and exit 1. Warn, and still exit 0, for a picture\n"
        "type with no Git LFS rule in .gitattributes and for an uncovered\n"
        "picture over the print file size cap. Print one summary line with\n"
        "files checked, pointers found and types not covered.\n"
    )


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print_usage()
        return 0
    if argv:
        print(f"Error: unexpected argument '{short_arg(argv[0])}'")
        return 1
    try:
        result = check_repo(Path("."))
    except LfsError as exc:
        print(f"Error: {clean_text(plain_text(exc))}")
        return 1
    except OSError as exc:
        print(
            "Error: cannot finish LFS check: "
            f"{clean_text(exc.strerror or 'filesystem error')}"
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1
    if result["errors"]:
        for line in result["errors"]:
            print(f"Error: {clean_text(line)}")
        return 1
    if result["pointers"]:
        for line in result["pointers"]:
            print(f"Error: {clean_text(line)}")
        return 1
    for line in result["warnings"]:
        print(f"Warning: {clean_text(line)}")
    print(
        f"ok ({result['files']} files checked, "
        f"{len(result['pointers'])} pointers found, "
        f"{result['uncovered']} types not covered)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
