#!/usr/bin/env python3
"""Check that every path named on docs/CANON-SOURCES.md exists on main.

Fetches the public archives of KingVacua/VacuaInterval and
KingVacua/VacuaInterval-Canon fresh on each run; no secret is used. A missing
path fails with the exact path and the repo. An unreachable repo fails with
one plain line. VACUAINTERVAL_ARCHIVE_URL and CANON_ARCHIVE_URL override the
archive URLs for tests.
"""
import io
import os
import sys
import urllib.error
import urllib.request
import zipfile

TIMEOUT = 20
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


def fail_unreachable(repo, reason):
    reason = str(reason).replace("\n", " ").strip()
    print(f"Error: repo cannot be reached: {repo}: {reason}")
    sys.exit(1)


def fetch_archive(repo, url):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "VacuaInterval-GraphicNovel-canon-sources-check"
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        fail_unreachable(repo, f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        fail_unreachable(repo, getattr(exc, "reason", exc))


def archive_paths(repo, archive_bytes):
    paths = set()
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            for info in archive.infolist():
                if info.is_dir() or info.filename.endswith("/"):
                    continue
                if "/" not in info.filename:
                    continue
                rel = info.filename.split("/", 1)[1]
                if rel:
                    paths.add(rel)
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError) as exc:
        fail_unreachable(repo, f"invalid archive: {exc}")
    return paths


def main():
    errors = []
    for repo, config in REPOS.items():
        url = os.environ.get(config["url_env"], "").strip()
        if not url:
            url = config["default_url"]
        archive_bytes = fetch_archive(repo, url)
        present = archive_paths(repo, archive_bytes)
        for path in config["paths"]:
            if path not in present:
                errors.append(f"{repo}: {path} is missing")

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        sys.exit(1)
    print("OK: canon source paths passed all checks")


if __name__ == "__main__":
    main()
