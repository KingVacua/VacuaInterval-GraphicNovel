#!/usr/bin/env python3
"""Check that changed files only touch areas allowed by roles.json.

Area map (permissions come from roles.json; founder and editor hold "*"):
  script/ or issues/ (issue scripts)       -> script.write; writer or editor
  story-bible/ (outlines)                  -> outline.write; writer or editor
  panels/ or art/ stage folders:
    pencils/ or *_pencils.*                -> panels.write; penciller or editor
    inks/ or *_inks.*                      -> panels.write; inker or editor
    colors/ or *_colors.*, flats/ or *_flats.* -> panels.write; colorist or editor
    other art files                        -> panels.write; penciller, inker, colorist or editor
  lettering/                               -> lettering.write; letterer or editor
  roles.json, .github/workflows/, repo root -> *; editor or founder only
  docs/ and tests/                         -> any listed member
  anything else (fallback)                 -> *; editor only (founder "*" also passes)
Any member whose role has "*" may change every area.
"""
import argparse
import json
import os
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
    safe_read_text,
)

LABEL = "roles.json"
REQUIRED_ROLES = (
    "founder",
    "writer",
    "penciller",
    "inker",
    "colorist",
    "letterer",
    "editor",
    "guest",
)
AREA_PERMS = (
    ("script/", "script.write"),
    ("story-bible/", "outline.write"),
    ("panels/", "panels.write"),
    ("lettering/", "lettering.write"),
    ("roles.json, .github/workflows/ and repo root", "*"),
)
STAGE_ROLES = {
    "pencils": ("pencils", "penciller"),
    "inks": ("inks", "inker"),
    "colors": ("colors", "colorist"),
    "flats": ("flats", "colorist"),
}
ART_ROOTS = ("panels", "art")


def no_duplicate_keys(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate key {key!r}")
        data[key] = value
    return data


def load_roles(path):
    """Return (data, errors) for roles.json. Never guess a default permission."""
    errors = []
    path = Path(path)
    root = Path.cwd()
    rel = path
    if rel.is_absolute():
        try:
            rel = rel.relative_to(root)
        except ValueError:
            return None, [f"{LABEL}: path is outside the repository"]
    if has_symlink_component(root, rel):
        return None, [
            f"{LABEL}: path is a symlink; refusing to read outside the repo"
        ]
    if not rel.exists():
        return None, [f"{LABEL}: missing"]
    if not rel.is_file():
        return None, [f"{LABEL}: not a regular file"]
    text, error = safe_read_text(root, rel)
    if error:
        return None, [error]
    try:
        data = json.loads(text, object_pairs_hook=no_duplicate_keys)
    except (ValueError, TypeError) as exc:
        return None, [f"{LABEL}: invalid JSON: {exc}"]
    if not isinstance(data, dict):
        return None, [f"{LABEL}: invalid: top level must be an object"]

    roles = data.get("roles")
    members = data.get("members")
    if not isinstance(roles, dict):
        errors.append(f"{LABEL}: missing 'roles'")
        roles = {}
    if not isinstance(members, dict):
        errors.append(f"{LABEL}: missing 'members'")
        members = {}

    for role in REQUIRED_ROLES:
        if role not in roles:
            errors.append(f"{LABEL}: missing role '{role}'")

    valid_roles = {}
    for role, info in roles.items():
        if not isinstance(info, dict) or not isinstance(info.get("perms"), list):
            errors.append(f"{LABEL}: role '{role}' is missing permission list 'perms'")
            continue
        if any(not isinstance(perm, str) for perm in info["perms"]):
            errors.append(
                f"{LABEL}: role '{role}' has a non-text permission"
            )
            continue
        valid_roles[role] = info

    for person, info in members.items():
        if not isinstance(info, dict):
            errors.append(f"{LABEL}: member '{person}' is not an object")
            continue
        role = info.get("role")
        if not isinstance(role, str) or role not in roles:
            errors.append(f"{LABEL}: member '{person}' has missing role '{role}'")

    for area, perm in AREA_PERMS:
        if not any(perm in info["perms"] for info in valid_roles.values()):
            errors.append(
                f"{LABEL}: missing area '{area}' (no role grants '{perm}')"
            )

    if errors:
        return None, errors
    return {"roles": valid_roles, "members": members}, []


def single_path(raw, label):
    if (
        not raw
        or raw.startswith("-")
        or "/" in raw
        or "\\" in raw
        or ".." in raw
    ):
        fail_input(
            f"invalid path '{raw}' for {label}: "
            "must be a single name inside the repository"
        )
    cwd = Path.cwd().resolve()
    if has_symlink_component(cwd, Path(raw)):
        fail_input(
            f"invalid path '{raw}' for {label}: path is a symlink; "
            "refusing to read outside the repository"
        )
    try:
        resolved = (cwd / raw).resolve(strict=False)
    except (OSError, RuntimeError):
        fail_input(f"invalid path '{raw}' for {label}: cannot resolve path")
    if resolved != cwd and cwd not in resolved.parents:
        fail_input(
            f"invalid path '{raw}' for {label}: must stay inside the repository"
        )
    return Path(raw)


def checked_changed_file(raw):
    path = raw.strip()
    if (
        not path
        or path.startswith("-")
        or path.startswith("/")
        or "\\" in path
        or ".." in path.split("/")
        or (len(path) > 1 and path[1] == ":")
    ):
        fail_input(
            f"invalid changed file '{raw}': "
            "must be a relative path inside the repository"
        )
    return path


def art_stage(path):
    parts = [part.lower() for part in path.split("/")]
    for part in parts[:-1]:
        if part in STAGE_ROLES:
            return part
    name = parts[-1]
    for stage in STAGE_ROLES:
        if f"_{stage}." in name or f"_{stage}_" in name or name.endswith(f"_{stage}"):
            return stage
    return None


def area_for(path):
    parts = path.split("/")
    first = parts[0]
    if first in ("docs", "tests") and len(parts) > 1:
        return {
            "area": f"{first}/",
            "perm": None,
            "roles": None,
            "any_listed": True,
            "fallback": False,
        }
    if path == "roles.json":
        return {
            "area": "roles.json",
            "perm": "*",
            "roles": {"editor"},
            "any_listed": False,
            "fallback": False,
        }
    if path == ".github/workflows" or path.startswith(".github/workflows/"):
        return {
            "area": ".github/workflows/",
            "perm": "*",
            "roles": {"editor"},
            "any_listed": False,
            "fallback": False,
        }
    if len(parts) == 1:
        return {
            "area": "repo root",
            "perm": "*",
            "roles": {"editor"},
            "any_listed": False,
            "fallback": False,
        }
    if first in ("script", "issues"):
        return {
            "area": f"{first}/",
            "perm": "script.write",
            "roles": {"writer", "editor"},
            "any_listed": False,
            "fallback": False,
        }
    if first == "story-bible":
        return {
            "area": "story-bible/",
            "perm": "outline.write",
            "roles": {"writer", "editor"},
            "any_listed": False,
            "fallback": False,
        }
    if first == "lettering":
        return {
            "area": "lettering/",
            "perm": "lettering.write",
            "roles": {"letterer", "editor"},
            "any_listed": False,
            "fallback": False,
        }
    if first in ART_ROOTS:
        stage = art_stage(path)
        if stage in STAGE_ROLES:
            stage_name, role = STAGE_ROLES[stage]
            return {
                "area": f"{first}/ ({stage_name})",
                "perm": "panels.write",
                "roles": {role, "editor"},
                "any_listed": False,
                "fallback": False,
            }
        return {
            "area": f"{first}/",
            "perm": "panels.write",
            "roles": {"penciller", "inker", "colorist", "editor"},
            "any_listed": False,
            "fallback": False,
        }
    return {
        "area": "not in the area map",
        "perm": "*",
        "roles": {"editor"},
        "any_listed": False,
        "fallback": True,
    }


def role_perms(roles, role_name):
    info = roles.get(role_name)
    if not isinstance(info, dict):
        return []
    perms = info.get("perms")
    return perms if isinstance(perms, list) else []


def allowed_for_area(area, roles, members):
    if area["any_listed"]:
        allowed_members = []
        used_roles = set()
        for person in sorted(members):
            info = members[person]
            if not isinstance(info, dict):
                continue
            role_name = info.get("role")
            allowed_members.append(f"{person} ({role_name})")
            if role_name in roles:
                used_roles.add(role_name)
        allowed_roles = sorted(used_roles) if used_roles else sorted(roles)
        return allowed_roles, allowed_members

    allowed_roles = []
    for role_name, info in sorted(roles.items()):
        if not isinstance(info, dict):
            continue
        perms = info.get("perms", [])
        if "*" in perms:
            allowed_roles.append(role_name)
        elif area["perm"] in perms and (
            area["roles"] is None or role_name in area["roles"]
        ):
            allowed_roles.append(role_name)

    allowed_members = []
    allowed_set = set(allowed_roles)
    for person in sorted(members):
        info = members[person]
        if not isinstance(info, dict):
            continue
        role_name = info.get("role")
        if role_name in allowed_set:
            allowed_members.append(f"{person} ({role_name})")
    return allowed_roles, allowed_members


def is_allowed(area, role_name, roles):
    if area["any_listed"]:
        return True
    perms = role_perms(roles, role_name)
    if "*" in perms:
        return True
    if area["perm"] not in perms:
        return False
    if area["roles"] is not None and role_name not in area["roles"]:
        return False
    return True


def fail(errors):
    print(f"{len(errors)} problem(s):")
    for error in errors:
        print(" -", error)
    sys.exit(1)


def fail_input(message):
    cleaned = " ".join(str(message).splitlines())
    print(f"Error: {cleaned}")
    sys.exit(1)


def git_changed_files(root):
    cwd = root if root.is_dir() else Path(".")
    base = os.environ.get("BASE_SHA", "").strip()
    commands = []
    if base:
        commands.append(["git", "diff", "--name-only", f"{base}...HEAD"])
    commands.extend(
        [
            ["git", "show", "--pretty=", "--name-only", "HEAD"],
            ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"],
        ]
    )
    failures = []
    no_head = []
    for command in commands:
        try:
            result = subprocess.run(
                command,
                cwd=cwd,
                capture_output=True,
                check=False,
            )
        except OSError as exc:
            failures.append(exc.strerror or "cannot run git")
            no_head.append(False)
            continue
        if result.returncode == 0:
            try:
                output = result.stdout.decode("utf-8")
            except UnicodeDecodeError:
                failures.append("git printed invalid UTF-8")
                no_head.append(False)
                continue
            return [line.strip() for line in output.splitlines() if line.strip()]
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        failure = detail.splitlines()[0] if detail else f"exit {result.returncode}"
        failures.append(failure)
        no_head.append(
            "HEAD" in failure
            and (
                "unknown revision" in failure
                or "ambiguous argument" in failure
                or "bad default revision" in failure
                or "does not have any commits yet" in failure
            )
        )
    if failures and all(no_head):
        return []
    reason = failures[0] if failures else "no changed files available"
    fail_input(f"cannot read changed files from git: {reason}")


class PlainArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        fail_input(message)


def main():
    parser = PlainArgumentParser(description=__doc__)
    parser.add_argument("--actor", help="person making the change")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--files-from", help="file with one changed path per line")
    parser.add_argument("files", nargs="*", help="changed files")
    argv = sys.argv[1:]
    if any(arg in ("-h", "--help") for arg in argv) and argv not in (
        ["-h"],
        ["--help"],
    ):
        fail_input("unknown arguments: " + " ".join(argv))
    args = parser.parse_args()

    root = single_path(args.root, "--root")
    if not root.exists():
        fail_input(f"invalid path '{args.root}' for --root: not found")
    if not root.is_dir():
        fail_input(f"invalid path '{args.root}' for --root: not a folder")
    if is_unreadable_dir(root):
        fail_input(f"{args.root}: cannot read folder: permission denied")
    actor_raw = (
        args.actor
        if args.actor is not None
        else os.environ.get("ACTOR", os.environ.get("GITHUB_ACTOR", ""))
    )
    actor = actor_raw.strip()
    if not actor:
        fail_input("missing actor: pass --actor or set ACTOR or GITHUB_ACTOR")
    if (
        actor.startswith("-")
        or "/" in actor
        or "\\" in actor
        or ".." in actor
    ):
        fail_input(f"invalid actor '{actor_raw}': must be a plain member name")
    data, errors = load_roles(root / "roles.json")
    if data is None:
        fail_input("; ".join(errors))

    roles = data["roles"]
    members = data["members"]
    changed = [checked_changed_file(path) for path in args.files]
    if args.files_from:
        listing = single_path(args.files_from, "--files-from")
        text, error = safe_read_text(Path.cwd(), listing)
        if error:
            fail_input(error)
        lines = text.splitlines()
        changed.extend(
            checked_changed_file(line) for line in lines if line.strip()
        )
    if not changed and not args.files_from:
        changed = [
            checked_changed_file(path)
            for path in git_changed_files(root)
        ]
    seen = set()
    changed = [path for path in changed if not (path in seen or seen.add(path))]

    errors = []
    if actor not in members:
        if not changed:
            errors.append(f"{LABEL}: member '{actor}' is not listed (missing role)")
        for path in changed:
            area = area_for(path)
            allowed_roles, allowed_members = allowed_for_area(area, roles, members)
            roles_text = (
                ", ".join(allowed_roles)
                if allowed_roles
                else "no role in roles.json"
            )
            members_text = (
                ", ".join(allowed_members)
                if allowed_members
                else "no member in roles.json"
            )
            perm_text = (
                "any listed role"
                if area["any_listed"]
                else f"'{area['perm']}'"
            )
            if area["fallback"]:
                prefix = (
                    "not in the area map; fallback allows editor only "
                    "(founder '*' also allowed); "
                )
            else:
                prefix = f"area '{area['area']}' needs {perm_text}; "
            errors.append(
                f"{path}: {prefix}{LABEL}: member '{actor}' is not listed "
                f"(missing role); actor '{actor}' is an unlisted person; "
                f"allowed roles: {roles_text}; allowed members: {members_text}"
            )
    else:
        role_name = members[actor].get("role")
        for path in changed:
            area = area_for(path)
            if is_allowed(area, role_name, roles):
                continue
            allowed_roles, allowed_members = allowed_for_area(area, roles, members)
            roles_text = (
                ", ".join(allowed_roles)
                if allowed_roles
                else "no role in roles.json"
            )
            members_text = (
                ", ".join(allowed_members)
                if allowed_members
                else "no member in roles.json"
            )
            perm_text = (
                "any listed role"
                if area["any_listed"]
                else f"'{area['perm']}'"
            )
            if area["fallback"]:
                prefix = (
                    "not in the area map; fallback allows editor only "
                    "(founder '*' also allowed); "
                )
            else:
                prefix = f"area '{area['area']}' needs {perm_text}; "
            errors.append(
                f"{path}: {prefix}actor '{actor}' (role '{role_name}') "
                f"may not change it; allowed roles: {roles_text}; "
                f"allowed members: {members_text}"
            )

    if errors:
        fail(errors)
    print(
        f"OK: role check passed for {actor} "
        f"({len(changed)} changed file(s))"
    )


if __name__ == "__main__":
    main()
