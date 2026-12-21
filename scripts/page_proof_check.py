#!/usr/bin/env python3
"""Check that the page proofs match the page plan and panels.

Usage:
  python scripts/page_proof_check.py
  python scripts/page_proof_check.py --help

The check runs scripts/page_proof.py into a temp folder for the real
repository, then counts the page SVG files and the panel frames in each file
against the page plan. It writes nothing in the repository, changes no story
text, canon or art, and makes no network calls.

A clean run prints one line:

  ok (N pages, M panels, 0 gaps)

and exits 0. A missing page proof, a missing panel frame or a proof the script
refuses prints one plain Error line and exits 1.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import page_proof  # noqa: E402

FRAME_RE = re.compile(r'<rect class="panel-frame"')
PROOF_TIMEOUT = 120


def plain_text(value):
    return page_proof.plain_text(value)


def copy_proof_inputs(root, work):
    """Copy only the validated proof inputs into the throwaway child root."""
    root = Path(root)
    spec_dst = work / "spec"
    spec_dst.mkdir(parents=True)
    for name in ("print_rules.json", "panel_rules.json"):
        shutil.copyfile(root / "spec" / name, spec_dst / name)
    script_src = root / "script" / page_proof.DEFAULT_ISSUE / "script.md"
    if script_src.is_file() and not script_src.is_symlink():
        script_folder = work / "script" / page_proof.DEFAULT_ISSUE
        script_folder.mkdir(parents=True)
        shutil.copyfile(script_src, script_folder / "script.md")


def run_proof_child(root, issue, output_dir):
    script = SCRIPT_DIR / "page_proof.py"
    if not script.is_file():
        return 1, "Error: scripts/page_proof.py is missing"
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    root_path = Path(root)
    output_path = Path(output_dir)
    try:
        shown_output = output_path.resolve().relative_to(
            root_path.resolve()
        ).as_posix()
    except (OSError, ValueError):
        shown_output = output_path.as_posix()
    try:
        result = subprocess.run(
            [
                sys.executable,
                str(script),
                "--issue",
                issue,
                "--output",
                shown_output,
            ],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=PROOF_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return 1, "Error: page proof timed out"
    except OSError as exc:
        return 1, (
            "Error: page proof could not run: "
            f"{plain_text(exc.strerror or 'cannot run')}"
        )
    lines = [
        line.strip()
        for line in ((result.stdout or "") + "\n" + (result.stderr or "")).splitlines()
        if line.strip()
    ]
    if result.returncode == 0:
        return 0, lines[-1] if lines else ""
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return 1, errors[0]
    if lines:
        return 1, f"Error: page proof failed: {lines[-1]}"
    return 1, "Error: page proof failed"


def check_proofs(root):
    """Return (pages, panels, gaps, error_lines)."""
    try:
        _shown, _plan, proof_pages, _print_rules, _panel_rules = (
            page_proof.build_model(root, page_proof.DEFAULT_ISSUE)
        )
    except page_proof.ProofError as exc:
        return 0, 0, 1, [f"Error: {plain_text(exc)}"]
    total_pages = len(proof_pages)
    total_panels = sum(len(page["panels"]) for page in proof_pages)
    errors = []
    with tempfile.TemporaryDirectory(prefix="page-proof-check-") as tmp:
        work = Path(tmp) / "repo"
        work.mkdir()
        try:
            copy_proof_inputs(root, work)
        except OSError as exc:
            return total_pages, total_panels, 1, [
                "Error: page proof check cannot copy inputs: "
                f"{plain_text(exc.strerror or 'copy failed')}"
            ]
        output_dir = work / "proofs" / page_proof.DEFAULT_ISSUE
        output_dir.mkdir(parents=True)
        code, message = run_proof_child(
            work, page_proof.DEFAULT_ISSUE, output_dir
        )
        if code != 0:
            return total_pages, total_panels, 1, [message]
        produced = {
            path.name: path
            for path in sorted(output_dir.glob("page-*.svg"))
            if path.is_file()
        }
        expected = {
            f"page-{page['number']:02d}.svg": page for page in proof_pages
        }
        for name in sorted(expected):
            page = expected[name]
            page_number = page["number"]
            path = produced.get(name)
            if path is None:
                errors.append(
                    f"Error: Page {page_number} proof file {name} is missing."
                )
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(
                    f"Error: Page {page_number} proof file {name} cannot be "
                    f"read: {plain_text(exc)}"
                )
                continue
            frames = len(FRAME_RE.findall(text))
            panels = len(page["panels"])
            if frames != panels:
                missing = panels - frames if frames < panels else 0
                detail = (
                    f" Panel {frames + 1} is missing."
                    if missing == 1
                    else ""
                )
                errors.append(
                    f"Error: Page {page_number} proof has {frames} frame(s) "
                    f"for {panels} panel(s).{detail}"
                )
        for name in sorted(set(produced) - set(expected)):
            errors.append(f"Error: Page proof file {name} has no page in the plan.")
    gaps = len(errors)
    return total_pages, total_panels, gaps, errors


def print_usage():
    print(
        "Usage: python scripts/page_proof_check.py\n"
        "\n"
        "Run scripts/page_proof.py into a temp folder for the real repository\n"
        "and compare the page SVG files and panel frame counts with the page\n"
        "plan. A clean run prints 'ok (N pages, M panels, 0 gaps)' and exits\n"
        "0. A missing proof or panel frame prints a plain Error line and\n"
        "exits 1. It writes no files in the repository.\n"
    )


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print_usage()
        return 0
    if argv:
        print(f"Error: unexpected argument '{page_proof.short_arg(argv[0])}'")
        return 1
    try:
        pages, panels, _gaps, errors = check_proofs(Path("."))
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1
    if errors:
        for line in errors:
            print(line)
        return 1
    print(f"ok ({pages} pages, {panels} panels, 0 gaps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
