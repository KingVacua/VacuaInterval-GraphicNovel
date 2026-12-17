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
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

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
TEMPLATE_ID = "CHR-000"


def part(count, singular):
    word = singular if count == 1 else singular + "s"
    return f"{count} {word}"


def read_book_roles(root):
    try:
        data = json.loads((root / "roles.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"roles.json: {exc}"
    if not isinstance(data, dict) or not isinstance(data.get("members"), dict):
        return None, "roles.json: missing object 'members'"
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
    members = data.get("members", {})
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


def fetch_canon_archive(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "VacuaInterval-GraphicNovel-readiness"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.read(), None
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        reason = str(getattr(exc, "reason", exc)).replace("\n", " ").strip()
        return None, reason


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


def read_canon(archive_bytes):
    counts = {"characters": 0, "factions": 0}
    known = set()
    roles_data = None
    roles_error = None
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            roles_info = None
            for info in archive.infolist():
                rel = archive_rel(info.filename)
                if rel == "roles.json":
                    roles_info = info
                    continue
                entry = entry_path(info.filename)
                if entry is None:
                    continue
                if (
                    entry.suffix != ".md"
                    or entry.name.startswith("_")
                    or entry.name.casefold() == "readme.md"
                ):
                    continue
                if entry.parts[0] == "characters":
                    counts["characters"] += 1
                    known.add(entry.stem)
                    text = archive.read(info).decode("utf-8", errors="replace")
                    match = CANON_ID_RE.search(text)
                    if match and match.group(1) != TEMPLATE_ID:
                        known.add(match.group(1))
                elif entry.parts[0] == "factions":
                    counts["factions"] += 1
                    known.add(entry.stem)
            if roles_info is not None:
                try:
                    roles_data = json.loads(
                        archive.read(roles_info).decode("utf-8", errors="replace")
                    )
                except ValueError as exc:
                    roles_error = f"roles.json: {exc}"
            else:
                roles_error = "roles.json: missing"
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError) as exc:
        return None, None, None, f"invalid archive: {exc}"
    return counts, known, (roles_data, roles_error), None


def collect_issues(root):
    issues = []
    script_dir = root / "script"
    if not script_dir.is_dir():
        return issues
    for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
        script_file = issue_dir / "script.md"
        if not script_file.is_file():
            continue
        pages = 0
        panels = []
        page = None
        text = script_file.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            page_match = PAGE_RE.match(line)
            if page_match:
                pages += 1
                page = int(page_match.group(1))
                continue
            panel_match = PANEL_RE.match(line)
            if panel_match and page is not None:
                panels.append((page, int(panel_match.group(1))))

        art_indices = set()
        panels_dir = root / "panels" / issue_dir.name
        if panels_dir.is_dir():
            for path in panels_dir.rglob("*"):
                if path.is_file():
                    match = IMAGE_RE.match(path.name)
                    if match:
                        art_indices.add(int(match.group(1)))
        with_art = sum(
            1 for index in range(1, len(panels) + 1) if index in art_indices
        )

        lettering_keys = set()
        lettering_file = root / "lettering" / f"{issue_dir.name}.md"
        if lettering_file.is_file():
            letter_text = lettering_file.read_text(
                encoding="utf-8", errors="replace"
            )
            page = None
            for line in letter_text.splitlines():
                page_match = PAGE_RE.match(line)
                if page_match:
                    page = int(page_match.group(1))
                    continue
                panel_match = PANEL_RE.match(line)
                if panel_match:
                    lettering_keys.add((page, int(panel_match.group(1))))
        with_lettering = sum(1 for key in panels if key in lettering_keys)

        status_match = STATUS_RE.search(text)
        status = status_match.group(1).strip() if status_match else "missing"
        issues.append(
            {
                "name": issue_dir.name,
                "pages": pages,
                "panels": len(panels),
                "with_art": with_art,
                "with_lettering": with_lettering,
                "status": status,
                "final": status.lower() == "final",
            }
        )
    return issues


def collect_references(root):
    refs = []
    script_dir = root / "script"
    if not script_dir.is_dir():
        return refs
    for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
        script_file = issue_dir / "script.md"
        if not script_file.is_file():
            continue
        text = script_file.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            match = REF_LINE_RE.match(line)
            if not match:
                continue
            value = match.group(1).strip()
            if not value or value.lower() == "none":
                continue
            for token in re.split(r"[,\s]+", value):
                if token:
                    refs.append((issue_dir.name, token))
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
            "No issue exists: run `python scripts/new_issue.py 1`, then fill "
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
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print("Usage: python scripts/readiness.py")
        return 0
    root = Path(".")
    try:
        book_roles, roles_error = read_book_roles(root)
        if book_roles is None:
            print(f"Error: cannot read own repo: {roles_error}")
            sys.exit(1)
        issues = collect_issues(root)
        refs = collect_references(root)
    except OSError as exc:
        print(f"Error: cannot read own repo: {exc}")
        sys.exit(1)

    archive_url = os.environ.get("CANON_ARCHIVE_URL", "").strip()
    if not archive_url:
        archive_url = DEFAULT_ARCHIVE_URL
    archive_bytes, fetch_error = fetch_canon_archive(archive_url)

    print("Readiness report for the first issue")
    canon_unreachable = fetch_error is not None
    canon_counts = None
    known = set()
    canon_roles = None
    canon_roles_error = None
    if fetch_error is not None:
        print(
            f"Canon source: cannot be reached ({CANON_REPO}: {fetch_error})."
        )
    else:
        canon_counts, known, roles_result, archive_error = read_canon(
            archive_bytes
        )
        if archive_error is not None:
            canon_unreachable = True
            print(
                f"Canon source: cannot be reached ({CANON_REPO}: {archive_error})."
            )
        else:
            canon_roles, canon_roles_error = roles_result
            if canon_roles_error is not None:
                print(f"Error: canon roles.json is not usable: {canon_roles_error}")
                sys.exit(1)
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


if __name__ == "__main__":
    main()
