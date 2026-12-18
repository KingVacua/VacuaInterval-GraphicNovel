#!/usr/bin/env python3
"""Build a temp copy with a fake issue, back it up, restore it and compare.

Reports PASS or the first gap. It never writes into the real book folders.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO = SCRIPT_DIR.parent
CONTENT_FOLDERS = ("script", "panels", "lettering", "story-bible")
SKIP_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
}
SKIP_SUFFIXES = {".pyc", ".pyo"}

FAKE_SCRIPT = """# Issue 99: TEST FIXTURE ONLY - NOT STORY TEXT

Status: outline
"""
FAKE_LETTERING = """# Lettering: issue-99

## Page 1
### Panel 1
- Balloons: TEST FIXTURE ONLY fake line.
"""
FAKE_PANEL = b"\x89PNG\r\n\x1a\nTEST FIXTURE ONLY panel placeholder\n"


def list_book_files(root):
    files = {}
    for folder in CONTENT_FOLDERS:
        base = root / folder
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in SKIP_NAMES and not (current / name).is_symlink()
            )
            for name in sorted(filenames):
                path = current / name
                if path.is_symlink() or not path.is_file():
                    continue
                if name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIXES:
                    continue
                files[path.relative_to(root).as_posix()] = path
    roles = root / "roles.json"
    if roles.is_file():
        files["roles.json"] = roles
    return files


def copy_book(src, dst):
    roles = src / "roles.json"
    if not roles.is_file():
        raise RuntimeError("roles.json is missing")
    for rel, source in list_book_files(src).items():
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def add_fake_issue(root):
    script_dir = root / "script" / "issue-99"
    script_dir.mkdir(parents=True, exist_ok=True)
    (script_dir / "script.md").write_text(FAKE_SCRIPT, encoding="utf-8")
    panels_dir = root / "panels" / "issue-99"
    panels_dir.mkdir(parents=True, exist_ok=True)
    (panels_dir / "issue-99_p01_inks.png").write_bytes(FAKE_PANEL)
    (root / "lettering").mkdir(parents=True, exist_ok=True)
    (root / "lettering" / "issue-99.md").write_text(
        FAKE_LETTERING, encoding="utf-8"
    )


def same_bytes(first, second):
    if first.stat().st_size != second.stat().st_size:
        return False
    with first.open("rb") as left, second.open("rb") as right:
        while True:
            a = left.read(1024 * 1024)
            b = right.read(1024 * 1024)
            if a != b:
                return False
            if not a:
                return True


def first_output(result):
    text = (result.stdout + "\n" + result.stderr).strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines:
        return lines[0]
    return f"exit {result.returncode}"


def run_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        source = base / "book"
        source.mkdir()
        copy_book(REPO, source)
        add_fake_issue(source)
        expected = list_book_files(source)

        for suffix in ("zip", "tar.gz"):
            archive = base / f"backup.{suffix}"
            restored = base / f"restored-{suffix.replace('.', '-')}"
            if suffix == "tar.gz":
                restored.mkdir()
            backup = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "book_backup.py"),
                    "--out",
                    str(archive),
                ],
                cwd=source,
                capture_output=True,
                text=True,
                check=False,
            )
            if backup.returncode != 0:
                return f"backup {suffix} failed: {first_output(backup)}"
            restore = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "book_restore.py"),
                    "--from",
                    str(archive),
                    "--into",
                    str(restored),
                ],
                cwd=base,
                capture_output=True,
                text=True,
                check=False,
            )
            if restore.returncode != 0:
                return f"restore {suffix} failed: {first_output(restore)}"

            actual = list_book_files(restored)
            for rel in sorted(set(expected) | set(actual)):
                if rel not in actual:
                    return f"missing restored file: {rel}"
                if rel not in expected:
                    return f"extra restored file: {rel}"
                if not same_bytes(expected[rel], actual[rel]):
                    return f"changed file: {rel} ({suffix})"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        gap = run_roundtrip()
    except Exception as exc:
        gap = str(exc) or exc.__class__.__name__
    if gap:
        print(f"FAIL: {gap}")
        return 1
    print("PASS: backup round trip is identical")
    return 0


if __name__ == "__main__":
    sys.exit(main())
