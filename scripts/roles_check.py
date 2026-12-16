#!/usr/bin/env python3
"""Check that changed files only touch areas allowed by roles.json.

Areas and permissions come from roles.json and the README workflow:
  script/       script.write     writer
  story-bible/  outline.write    writer
  panels/       panels.write     penciller, inker, colorist
  lettering/    lettering.write  letterer
  rest of repo  *                founder only
Any member whose role has "*" may change every area.
"""
import argparse
import json
import sys
from pathlib import Path

LABEL = "roles.json"
REQUIRED_ROLES = (
    "founder",
    "writer",
    "penciller",
    "inker",
    "colorist",
    "letterer",
    "guest",
)
AREA_PERMS = (
    ("script/", "script.write"),
    ("story-bible/", "outline.write"),
    ("panels/", "panels.write"),
    ("lettering/", "lettering.write"),
    ("rest of repo", "*"),
)


def load_roles(path):
    """Return (data, errors) for roles.json. Never guess a default permission."""
    errors = []
    if not path.is_file():
        return None, [f"{LABEL}: missing"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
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
        valid_roles[role] = info

    for person, info in members.items():
        if not isinstance(info, dict):
            errors.append(f"{LABEL}: member '{person}' is not an object")
            continue
        role = info.get("role")
        if role not in roles:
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
        fail(
            [
                f"invalid path '{raw}' for {label}: "
                "must be a single name inside the repository"
            ]
        )
    cwd = Path.cwd().resolve()
    resolved = (cwd / raw).resolve()
    if resolved != cwd and cwd not in resolved.parents:
        fail([f"invalid path '{raw}' for {label}: must stay inside the repository"])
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
        fail(
            [
                f"invalid changed file '{raw}': "
                "must be a relative path inside the repository"
            ]
        )
    return path


def area_for(path):
    for area, perm in AREA_PERMS:
        if area == "rest of repo":
            continue
        if path == area.rstrip("/") or path.startswith(area):
            return area, perm
    return "rest of repo", "*"


def allowed_people(roles, members, perm):
    people = []
    for person in sorted(members):
        info = members[person]
        if not isinstance(info, dict):
            continue
        role = info.get("role")
        perms = roles.get(role, {}).get("perms", [])
        if "*" in perms or perm in perms:
            people.append(f"{person} ({role})")
    return people


def fail(errors):
    print(f"{len(errors)} problem(s):")
    for error in errors:
        print(" -", error)
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor", required=True, help="person making the change")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--files-from", help="file with one changed path per line")
    parser.add_argument("files", nargs="*", help="changed files")
    args = parser.parse_args()

    root = single_path(args.root, "--root")
    actor = args.actor.strip()
    if (
        not actor
        or actor.startswith("-")
        or "/" in actor
        or "\\" in actor
        or ".." in actor
    ):
        fail([f"invalid actor '{args.actor}': must be a plain member name"])
    data, errors = load_roles(root / "roles.json")
    if data is None:
        fail(errors)

    roles = data["roles"]
    members = data["members"]
    changed = [checked_changed_file(path) for path in args.files]
    if args.files_from:
        listing = single_path(args.files_from, "--files-from")
        try:
            lines = listing.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            fail([f"cannot read changed files list: {exc}"])
        changed.extend(
            checked_changed_file(line) for line in lines if line.strip()
        )

    errors = []
    if actor not in members:
        errors.append(f"{LABEL}: member '{actor}' is not listed (missing role)")
    else:
        role_name = members[actor].get("role")
        perms = roles.get(role_name, {}).get("perms", [])
        for path in changed:
            area, perm = area_for(path)
            if "*" in perms or perm in perms:
                continue
            allowed = allowed_people(roles, members, perm)
            allowed_text = ", ".join(allowed) if allowed else "no member in roles.json"
            errors.append(
                f"{path}: area '{area}' needs '{perm}'; actor '{actor}' "
                f"(role '{role_name}') may not change it; allowed: {allowed_text}"
            )

    if errors:
        fail(errors)
    print(
        f"OK: role check passed for {actor} "
        f"({len(changed)} changed file(s))"
    )


if __name__ == "__main__":
    main()
