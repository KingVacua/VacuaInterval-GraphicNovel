#!/usr/bin/env python3
"""Check that issue script canon references exist in KingVacua/VacuaInterval-Canon.

Canon uses one file per entry, with no index or ledger:
  characters/<entry>.md  with a line "Canon ID: CHR-NNN"
  factions/<entry>.md

A reference passes only when it exactly matches a character Canon ID or the
file name stem of a character or faction entry. Nothing is guessed or fuzzy
matched. CANON_API_BASE overrides the API base for tests.
"""
import base64
import binascii
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

CANON_REPO = "KingVacua/VacuaInterval-Canon"
DEFAULT_API_BASE = f"https://api.github.com/repos/{CANON_REPO}"
TIMEOUT = 15
REF_LINE_RE = re.compile(r"^Canon references[^:]*:\s*(.*)$")
CANON_ID_RE = re.compile(r"^Canon ID:\s*(CHR-\d{3})\s*$", re.M)
TEMPLATE_ID = "CHR-000"


def fail_unreachable(reason):
    print(f"Error: canon source cannot be reached: {reason}")
    sys.exit(1)


def api_get(url):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "VacuaInterval-GraphicNovel-canon-ref-check",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        fail_unreachable(f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        fail_unreachable(str(reason))
    except (ValueError, UnicodeDecodeError) as exc:
        fail_unreachable(f"invalid response: {exc}")


def load_tree(api_base):
    data = api_get(f"{api_base}/git/trees/main?recursive=1")
    if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
        fail_unreachable("tree response is not a file list")
    if data.get("truncated"):
        fail_unreachable("canon file list is truncated")
    paths = []
    for item in data["tree"]:
        if (
            isinstance(item, dict)
            and item.get("type") == "blob"
            and isinstance(item.get("path"), str)
        ):
            paths.append(item["path"])
    return paths


def entry_stem(path, folder):
    entry = PurePosixPath(path)
    if len(entry.parts) != 2 or entry.parts[0] != folder:
        return None
    if entry.suffix != ".md" or entry.name.startswith("_") or entry.name == "README.md":
        return None
    return entry.stem


def character_ids(api_base, character_paths):
    ids = set()
    for path in character_paths:
        url = f"{api_base}/contents/{urllib.parse.quote(path)}?ref=main"
        data = api_get(url)
        content = data.get("content") if isinstance(data, dict) else None
        if not isinstance(content, str):
            fail_unreachable(f"cannot read {path}")
        try:
            text = base64.b64decode(content).decode("utf-8", errors="replace")
        except (ValueError, binascii.Error) as exc:
            fail_unreachable(f"cannot read {path}: {exc}")
        match = CANON_ID_RE.search(text)
        if match and match.group(1) != TEMPLATE_ID:
            ids.add(match.group(1))
    return ids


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
    refs = script_references(root)
    api_base = os.environ.get("CANON_API_BASE", "").strip().rstrip("/")
    if not api_base:
        api_base = DEFAULT_API_BASE

    paths = load_tree(api_base)
    known = set()
    character_paths = []
    for path in paths:
        stem = entry_stem(path, "characters")
        if stem:
            known.add(stem)
            character_paths.append(path)
            continue
        stem = entry_stem(path, "factions")
        if stem:
            known.add(stem)

    if refs:
        known |= character_ids(api_base, character_paths)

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
