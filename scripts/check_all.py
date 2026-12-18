#!/usr/bin/env python3
"""Run every check and all tests in a fixed order. Exit 1 if any fails."""
import json
import os
import subprocess
import sys
from pathlib import Path


def pick_actor():
    for key in ("CHECK_ALL_ACTOR", "ACTOR", "GITHUB_ACTOR"):
        value = os.environ.get(key)
        if value:
            return value
    try:
        data = json.loads(Path("roles.json").read_text(encoding="utf-8"))
        members = data.get("members", {})
        if isinstance(members, dict) and len(members) == 1:
            return next(iter(members))
        if isinstance(members, dict):
            for name, info in members.items():
                if isinstance(info, dict) and info.get("role") == "founder":
                    return name
    except (OSError, ValueError, AttributeError):
        pass
    return "unknown"


def build_checks():
    actor = pick_actor()
    roles_cmd = [
        sys.executable,
        "scripts/roles_check.py",
        "--actor",
        actor,
    ]
    if Path("changed-files.txt").is_file():
        roles_cmd.extend(["--files-from", "changed-files.txt"])
    return [
        ("repo integrity", [sys.executable, "scripts/ci_check.py"]),
        ("wiring", [sys.executable, "scripts/wiring_check.py"]),
        ("issue scripts", [sys.executable, "scripts/issue_script_check.py"]),
        ("canon references", [sys.executable, "scripts/canon_ref_check.py"]),
        ("canon sources", [sys.executable, "scripts/canon_sources_check.py"]),
        ("lettering", [sys.executable, "scripts/lettering_check.py"]),
        ("panel art", [sys.executable, "scripts/art_check.py"]),
        ("roles", roles_cmd),
        ("preview build", [sys.executable, "scripts/build_preview.py"]),
        ("book summary", [sys.executable, "scripts/book_summary.py"]),
        ("readiness", [sys.executable, "scripts/readiness.py"]),
        ("issue status", [sys.executable, "scripts/issue_status.py"]),
        ("backup roundtrip", [sys.executable, "scripts/backup_roundtrip_check.py"]),
        ("doc truth", [sys.executable, "scripts/doc_truth_check.py"]),
        ("tests", [sys.executable, "-m", "unittest", "discover", "-s", "tests"]),
    ]


def main():
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print("Usage: python scripts/check_all.py")
        return
    checks = build_checks()
    failures = []
    for name, command in checks:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0:
            print(f"PASS {name}")
            continue
        print(f"FAIL {name} (exit {result.returncode})")
        if result.stdout.strip():
            for line in result.stdout.rstrip().splitlines():
                print(f"  {line}")
        if result.stderr.strip():
            for line in result.stderr.rstrip().splitlines():
                print(f"  {line}")
        failures.append(name)

    if failures:
        print(f"FAILED: {len(failures)} check(s) failed: {', '.join(failures)}")
        sys.exit(1)
    print(f"OK: all {len(checks)} checks passed")


if __name__ == "__main__":
    main()
