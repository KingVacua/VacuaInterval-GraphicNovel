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
import io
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
REF_LINE_RE = re.compile(r"^Canon references[^:]*:\s*(.*)$")
CANON_ID_RE = re.compile(r"^Canon ID:\s*(CHR-\d{3})\s*$", re.M)
TEMPLATE_ID = "CHR-000"


def fail_unreachable(reason):
    print(f"Error: canon source cannot be reached: {reason}")
    sys.exit(1)


def fetch_archive(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "VacuaInterval-GraphicNovel-canon-ref-check"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        fail_unreachable(f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        fail_unreachable(str(reason))


def archive_entry(filename):
    if filename.endswith("/") or "/" not in filename:
        return None
    rel = filename.split("/", 1)[1]
    if not rel or rel.startswith("/") or "\\" in rel:
        return None
    entry = PurePosixPath(rel)
    if len(entry.parts) != 2:
        return None
    return entry


def read_canon_entries(archive_bytes, need_ids):
    known = set()
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            for info in archive.infolist():
                entry = archive_entry(info.filename)
                if entry is None:
                    continue
                if (
                    entry.suffix != ".md"
                    or entry.name.startswith("_")
                    or entry.name == "README.md"
                ):
                    continue
                if entry.parts[0] == "characters":
                    known.add(entry.stem)
                    if need_ids:
                        text = archive.read(info).decode("utf-8", errors="replace")
                        match = CANON_ID_RE.search(text)
                        if match and match.group(1) != TEMPLATE_ID:
                            known.add(match.group(1))
                elif entry.parts[0] == "factions":
                    known.add(entry.stem)
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError) as exc:
        fail_unreachable(f"invalid archive: {exc}")
    return known


def script_references(root):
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
                    refs.append((script_file, issue_dir.name, token))
    return refs


def main():
    root = Path(".")
    if not (root / "script").is_dir():
        print("Error: script/: folder is missing")
        sys.exit(1)
    refs = script_references(root)
    archive_url = os.environ.get("CANON_ARCHIVE_URL", "").strip()
    if not archive_url:
        archive_url = DEFAULT_ARCHIVE_URL

    archive_bytes = fetch_archive(archive_url)
    known = read_canon_entries(archive_bytes, bool(refs))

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
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        sys.exit(1)
    print("OK: canon references passed all checks")


if __name__ == "__main__":
    main()
