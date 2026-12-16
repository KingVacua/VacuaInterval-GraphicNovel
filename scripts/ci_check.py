#!/usr/bin/env python3
"""GraphicNovel CI: integrity, naming, LFS and script structure. Exit 1 on failure."""
import json, re, subprocess, sys
from pathlib import Path

MAX_NON_LFS = 5 * 1024 * 1024
ART_EXT = {".png", ".psd", ".clip", ".kra", ".tif", ".tiff", ".jpg", ".jpeg", ".ai", ".pdf"}
PANEL_RE = re.compile(r"^issue-\d{2}_p\d{2,3}_(pencils|inks|colors|flats)\.[a-z]+$")
SECRET_RE = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36})")
MARKER_RE = re.compile(r"^(<<<<<<< |>>>>>>> )", re.M)

files = [Path(p) for p in subprocess.check_output(["git", "ls-files"], text=True).splitlines()]
errors, warnings = [], []

def is_lfs_pointer(p):
    try:
        return p.read_bytes()[:40].startswith(b"version https://git-lfs")
    except OSError:
        return False

def text_of(p):
    try:
        return p.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None

# roles.json
rp = Path("roles.json")
if not rp.exists():
    errors.append("roles.json is missing")
else:
    try:
        d = json.loads(rp.read_text())
        roles = d.get("roles", {})
        for who, m in d.get("members", {}).items():
            if m.get("role") not in roles:
                errors.append(f"roles.json: {who} has unknown role {m.get('role')!r}")
        for r, v in roles.items():
            if "*" in v.get("perms", []) and r not in ("founder", "editor"):
                errors.append(f"roles.json: only founder or editor may hold '*', found in {r}")
    except (ValueError, AttributeError) as e:
        errors.append(f"roles.json invalid: {e}")

for p in files:
    if p.name == "ci_check.py":
        continue
    ext = p.suffix.lower()

    # large files must be LFS pointers
    if p.exists() and p.stat().st_size > MAX_NON_LFS and not is_lfs_pointer(p):
        errors.append(f"{p}: over 5 MB and not tracked by Git LFS")
    if ext in ART_EXT and p.exists() and p.stat().st_size > 200_000 and not is_lfs_pointer(p):
        errors.append(f"{p}: art file over 200 KB should be in Git LFS")

    # panel naming
    if p.parts[0] == "panels" and p.name != "README.md" and ext in ART_EXT:
        if not PANEL_RE.match(p.name):
            errors.append(f"{p}: name must look like issue-01_p03_inks.png")
        elif len(p.parts) > 1 and p.parts[1].startswith("issue-") and not p.name.startswith(p.parts[1]):
            errors.append(f"{p}: file prefix must match folder {p.parts[1]}")

    t = text_of(p)
    if t is None:
        continue
    if MARKER_RE.search(t):
        errors.append(f"{p}: unresolved merge conflict markers")
    if SECRET_RE.search(t):
        errors.append(f"{p}: looks like a secret or private key")

# issue scripts
for p in files:
    if p.parts[0] == "script" and p.name == "script.md":
        t = p.read_text(encoding="utf-8")
        for need in ("Status:", "Canon references", "## Summary"):
            if need not in t:
                errors.append(f"{p}: missing required section '{need}'")
        if "- [ ] Characters match Canon files" in t and re.search(r"Status:\s*final", t):
            errors.append(f"{p}: marked final but continuity checks are unchecked")

if Path(".gitattributes").exists() is False:
    errors.append(".gitattributes missing (Git LFS rules)")

for w in warnings:
    print("WARN", w)
if errors:
    print(f"{len(errors)} problem(s):")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print(f"OK: {len(files)} tracked files passed all checks")
