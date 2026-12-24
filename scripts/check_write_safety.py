#!/usr/bin/env python3
"""Read-only report: which scripts use the shared safe writer."""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HELPER_RE = re.compile(
    r"(?m)^\s*(?:import\s+safe_write\b|from\s+safe_write\s+import\b)"
)
OPEN_WRITE_RE = re.compile(
    r"(?<!\.)\bopen\s*\([^)\n]*,\s*(?:mode\s*=\s*)?[\"'][rbtu]*[wax+][rbtu+]*[\"']"
)
WRITER_RE = re.compile(
    r"\b(?:os\.replace|os\.rename|tempfile\.NamedTemporaryFile|"
    r"tempfile\.mkstemp|os\.fsync|os\.fdatasync)\b"
)
SKIP = {"safe_write.py", "check_write_safety.py", "check_all.py"}


def usage():
    print("Usage: python scripts/check_write_safety.py")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv in (["-h"], ["--help"]):
        usage()
        return 0
    if argv:
        print("Error: unknown arguments: " + " ".join(argv))
        return 1
    root = Path(".")
    scripts_dir = root / "scripts"
    if not scripts_dir.is_dir() or scripts_dir.is_symlink():
        print("Error: scripts folder is missing or not a folder")
        return 1
    helper_scripts = []
    own_scripts = []
    try:
        paths = sorted(scripts_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        print(f"Error: cannot read scripts folder: {exc.strerror or exc}")
        return 1
    for path in paths:
        if (
            path.name in SKIP
            or path.suffix != ".py"
            or path.is_symlink()
            or not path.is_file()
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"Error: cannot read {path.name}: {exc}")
            return 1
        uses_helper = bool(HELPER_RE.search(text))
        writes = bool(WRITER_RE.search(text) or OPEN_WRITE_RE.search(text))
        if uses_helper:
            helper_scripts.append(path.name)
            print(f"{path.name}: uses shared safe_write helper")
        elif writes:
            own_scripts.append(path.name)
            print(f"{path.name}: writes its own way")
    if own_scripts:
        print(
            "WRITE SAFETY: scripts still write their own way: "
            + ", ".join(own_scripts)
        )
        return 1
    print("WRITE SAFETY: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
