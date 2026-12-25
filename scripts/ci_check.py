#!/usr/bin/env python3
"""GraphicNovel CI: integrity, naming, LFS and script structure. Exit 1 on failure."""
import json
import re
import stat
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from panel_spec import (  # noqa: E402
    has_symlink_component,
    is_unreadable_dir,
    is_within,
    safe_read_text,
)

MAX_NON_LFS = 5 * 1024 * 1024
ART_EXT = {
    ".png",
    ".psd",
    ".clip",
    ".kra",
    ".tif",
    ".tiff",
    ".jpg",
    ".jpeg",
    ".ai",
    ".pdf",
}
TEXT_EXT = {
    ".md",
    ".txt",
    ".json",
    ".yml",
    ".yaml",
    ".py",
    ".sh",
    ".html",
    ".css",
    ".svg",
    "",
}
PANEL_RE = re.compile(
    r"^issue-\d{2}_p\d{2,3}_(pencils|inks|colors|flats)\.[a-z]+$"
)
SECRET_RE = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36})"
)
MARKER_RE = re.compile(r"^(<<<<<<< |>>>>>>> )", re.M)


def parse_argv(argv):
    if not argv:
        return True
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/ci_check.py")
        return False
    print("Error: unknown arguments: " + " ".join(argv))
    return None


def git_tracked_files():
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            capture_output=True,
            check=False,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("git ls-files timed out") from None
    except OSError as exc:
        raise ValueError(
            f"cannot run git: {exc.strerror or 'cannot run'}"
        ) from None
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        detail = detail.splitlines()[-1] if detail else f"exit {result.returncode}"
        raise ValueError(f"git ls-files failed: {detail}")
    try:
        text = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("git ls-files printed invalid UTF-8") from None
    return sorted(part for part in text.split("\0") if part)


def is_lfs_pointer(path):
    try:
        with path.open("rb") as handle:
            return handle.read(40).startswith(b"version https://git-lfs")
    except OSError:
        return False


def is_index_lfs_pointer(root, rel):
    """True when the staged blob is a Git LFS pointer, even if the worktree has the real file."""
    try:
        result = subprocess.run(
            ["git", "cat-file", "-p", f":{rel.as_posix()}"],
            cwd=root,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout.startswith(
        b"version https://git-lfs"
    )


def check_roles(input_errors, errors):
    root = Path.cwd()
    rel = Path("roles.json")
    if has_symlink_component(root, rel):
        input_errors.append(
            "roles.json: path is a symlink; refusing to read outside the repo"
        )
        return
    if not rel.exists():
        input_errors.append("roles.json is missing")
        return
    if not rel.is_file():
        input_errors.append("roles.json: not a regular file")
        return
    text, error = safe_read_text(root, rel)
    if error:
        input_errors.append(error)
        return
    try:
        data = json.loads(text)
    except ValueError as exc:
        input_errors.append(f"roles.json invalid: {exc}")
        return
    if not isinstance(data, dict):
        input_errors.append("roles.json invalid: top level must be an object")
        return
    roles = data.get("roles", {})
    members = data.get("members", {})
    if not isinstance(roles, dict):
        input_errors.append("roles.json invalid: 'roles' must be an object")
        return
    if not isinstance(members, dict):
        input_errors.append("roles.json invalid: 'members' must be an object")
        return
    for role, info in roles.items():
        if not isinstance(info, dict) or not isinstance(info.get("perms"), list):
            input_errors.append(
                f"roles.json invalid: role {role!r} needs a permission list"
            )
            return
        if any(not isinstance(perm, str) for perm in info["perms"]):
            input_errors.append(
                f"roles.json invalid: role {role!r} has a non-text permission"
            )
            return
    for who, member in members.items():
        if not isinstance(member, dict) or not isinstance(member.get("role"), str):
            input_errors.append(
                f"roles.json invalid: member {who!r} needs a text role"
            )
            return
        if member.get("role") not in roles:
            errors.append(
                f"roles.json: {who} has unknown role {member.get('role')!r}"
            )
    for role, info in roles.items():
        if "*" in info.get("perms", []) and role not in ("founder", "editor"):
            errors.append(
                "roles.json: only founder or editor may hold '*', "
                f"found in {role}"
            )


def read_tracked_text(root, rel, info, input_errors):
    ext = Path(rel).suffix.lower()
    if ext in ART_EXT:
        return None
    if ext not in TEXT_EXT and ext not in (".gitattributes", ".gitignore"):
        # Unknown small binary files are allowed; only known text forms must decode.
        try:
            return (root / rel).read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            return None
        except OSError:
            return None
    if (info.st_mode & 0o444) == 0:
        input_errors.append(f"{rel}: cannot read: permission denied")
        return None
    try:
        data = (root / rel).read_bytes()
    except OSError as exc:
        input_errors.append(
            f"{rel}: cannot read: {exc.strerror or 'cannot read'}"
        )
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        input_errors.append(f"{rel}: not valid UTF-8: {exc}")
        return None


def main():
    parsed = parse_argv(sys.argv[1:])
    if parsed is False:
        return 0
    if parsed is None:
        return 1
    root = Path.cwd()
    errors = []
    input_errors = []
    try:
        files = git_tracked_files()
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1

    check_roles(input_errors, errors)

    for raw in files:
        rel = Path(raw)
        shown = rel.as_posix()
        if shown in ("roles.json", ".gitattributes"):
            continue
        if any(
            (ord(char) < 32 and char not in "\t") or ord(char) == 127
            for char in shown
        ):
            input_errors.append(f"{shown}: path has control characters")
            continue
        if rel.is_absolute() or ".." in rel.parts or not is_within(root, rel):
            input_errors.append(f"{shown}: path is outside the repository")
            continue
        if has_symlink_component(root, rel):
            input_errors.append(
                f"{shown}: path is a symlink; refusing to read outside the repo"
            )
            continue
        bad_parent = None
        current = root
        for part in rel.parts[:-1]:
            current = current / part
            if is_unreadable_dir(current):
                bad_parent = current.relative_to(root).as_posix()
                break
        if bad_parent is not None:
            input_errors.append(
                f"{bad_parent}: cannot read folder: permission denied"
            )
            continue
        path = root / rel
        if not path.exists():
            input_errors.append(f"{shown}: tracked file is missing")
            continue
        try:
            info = path.stat()
        except OSError as exc:
            input_errors.append(
                f"{shown}: cannot read: {exc.strerror or 'cannot read'}"
            )
            continue
        if not stat.S_ISREG(info.st_mode):
            input_errors.append(f"{shown}: not a regular file")
            continue
        ext = rel.suffix.lower()
        lfs = is_lfs_pointer(path)
        if not lfs and (
            info.st_size > MAX_NON_LFS
            or (ext in ART_EXT and info.st_size > 200_000)
        ):
            lfs = is_index_lfs_pointer(root, rel)
        if info.st_size > MAX_NON_LFS and not lfs:
            input_errors.append(f"{shown}: over 5 MB and not tracked by Git LFS")
            continue
        if ext in ART_EXT and info.st_size > 200_000 and not lfs:
            input_errors.append(
                f"{shown}: art file over 200 KB should be in Git LFS"
            )
            continue

        if rel.parts[0] == "panels" and rel.name != "README.md" and ext in ART_EXT:
            if not PANEL_RE.match(rel.name):
                errors.append(f"{shown}: name must look like issue-01_p03_inks.png")
            elif rel.parts[1].startswith("issue-") and not rel.name.startswith(
                rel.parts[1]
            ):
                errors.append(
                    f"{shown}: file prefix must match folder {rel.parts[1]}"
                )

        t = read_tracked_text(root, rel, info, input_errors)
        if t is None:
            continue
        if MARKER_RE.search(t):
            errors.append(f"{shown}: unresolved merge conflict markers")
        if SECRET_RE.search(t):
            errors.append(f"{shown}: looks like a secret or private key")
        if rel.parts[0] == "script" and rel.name == "script.md":
            for need in ("Status:", "Canon references", "## Summary"):
                if need not in t:
                    errors.append(f"{shown}: missing required section '{need}'")
            if "- [ ] Characters match Canon files" in t and re.search(
                r"Status:\s*final", t
            ):
                errors.append(
                    f"{shown}: marked final but continuity checks are unchecked"
                )

    gitattributes = Path(".gitattributes")
    if has_symlink_component(root, gitattributes):
        input_errors.append(
            ".gitattributes: path is a symlink; refusing to read outside the repo"
        )
    elif not gitattributes.exists():
        input_errors.append(".gitattributes missing (Git LFS rules)")
    elif not gitattributes.is_file():
        input_errors.append(".gitattributes: not a regular file")
    else:
        _text, error = safe_read_text(root, gitattributes)
        if error:
            input_errors.append(error)

    input_errors = sorted(set(input_errors))
    errors = sorted(set(errors))
    for message in input_errors:
        print(f"Error: {message}")
    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
    if input_errors or errors:
        return 1
    print(f"OK: {len(files)} tracked files passed all checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
