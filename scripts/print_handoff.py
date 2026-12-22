#!/usr/bin/env python3
"""Build one printer handoff folder per issue.

Usage:
  python scripts/print_handoff.py
  python scripts/print_handoff.py --issue issue-01
  python scripts/print_handoff.py --help

The build calls scripts/build_pdf.py for the built print PDF, then writes
build/handoff/<issue>/ with the PDF named <issue>.pdf, delivery-note.txt and
checklist.txt. The delivery note lists the issue, page count, trim size, bleed,
pixels per inch, paper side, spread rule, date and every file with its size in
bytes. A clean run prints one line such as
`ok (1 issues, 1 folders written)`. An empty repo prints
`ok (0 issues, 0 folders written)`. Files are written through temp files and
renamed into place only when complete; temp files are removed on failure.
"""
import datetime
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

import build_pdf  # noqa: E402
import panel_spec  # noqa: E402
import pdf_check  # noqa: E402
import print_check  # noqa: E402

HANDOFF_DIR = Path("build") / "handoff"
MAX_HANDOFF_BYTES = 300 * 1024 * 1024
PAPER_SIDE = "left pages even, right pages odd"
SPREAD_RULE = "saddle-stitch, page count must be a multiple of 4"
NOTE_NAME = "delivery-note.txt"
CHECKLIST_NAME = "checklist.txt"
BUILD_TIMEOUT = 180
MAX_ARG_CHARS = 4096


class HandoffError(Exception):
    """One plain refusal line."""


def clean_text(value):
    return print_check.clean_text(value)


def short_arg(raw, limit=80):
    return print_check.short_arg(raw, limit)


def format_byte_cap(value):
    return build_pdf.format_byte_cap(value)


def number_text(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = f"{value:.10f}".rstrip("0").rstrip(".")
        return text or "0"
    return str(value)


def pdf_name(issue):
    return f"{issue}.pdf"


def folder_rel(issue):
    return HANDOFF_DIR / issue


def handoff_file_names(issue):
    return (CHECKLIST_NAME, NOTE_NAME, pdf_name(issue))


def is_stale_temp_name(name, issues):
    if not any(name.startswith(f".{issue}.") for issue in issues):
        return False
    return (
        name.endswith(".tmp")
        or name.endswith(".tmp.old")
        or name.endswith(".tmp.discard")
    )


def cleanup_stale_temps(root, issues):
    """Remove temp entries left in build/handoff by an earlier run."""
    parent = root / HANDOFF_DIR
    if panel_spec.has_symlink_component(root, HANDOFF_DIR):
        return
    if not parent.exists() or not parent.is_dir():
        return
    try:
        entries = sorted(parent.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        reason = exc.strerror or str(exc) or "cannot read"
        raise HandoffError(
            f"cannot write {HANDOFF_DIR.as_posix()}: {reason}"
        ) from None
    for path in entries:
        if not is_stale_temp_name(path.name, issues):
            continue
        rel = HANDOFF_DIR / path.name
        try:
            if path.is_symlink() or not path.is_dir():
                path.unlink()
            else:
                shutil.rmtree(path)
        except OSError as exc:
            reason = exc.strerror or str(exc) or "cannot write"
            raise HandoffError(
                f"cannot write {rel.as_posix()}: {reason}"
            ) from None


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True, "issue": None}
    issue = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise HandoffError("--issue needs an issue name")
            index += 1
            value = argv[index]
        elif arg.startswith("--issue="):
            value = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            raise HandoffError(f"unknown option '{short_arg(arg)}'")
        else:
            raise HandoffError(f"unexpected argument '{short_arg(arg)}'")
        if issue is not None:
            raise HandoffError("give --issue only once")
        try:
            issue = build_pdf.normalize_issue(value)
        except build_pdf.PdfBuildError as exc:
            raise HandoffError(str(exc)) from None
        index += 1
    return {"help": False, "issue": issue}


def print_usage():
    print(
        "Usage: python scripts/print_handoff.py [--issue <name>]\n"
        "\n"
        "Build build/handoff/<issue>/ with the built print PDF,\n"
        "delivery-note.txt and checklist.txt. With no --issue, build every\n"
        "scripted issue that has a pages folder; an empty repo prints\n"
        "ok (0 issues, 0 folders written).\n"
        "  --issue <name>  build one named handoff; missing pages is refused\n"
    )


def check_output_ready(root, issues):
    """Refuse unwritable, symlinked or non-folder handoff output paths."""
    if not issues:
        return
    first = folder_rel(issues[0]).as_posix()
    build_rel = Path("build")
    if panel_spec.has_symlink_component(root, build_rel):
        raise HandoffError(
            f"cannot write {first}: build/: path is a symlink; refusing to "
            "write through it"
        )
    build_path = root / build_rel
    if build_path.exists() and not build_path.is_dir():
        raise HandoffError(
            f"cannot write {first}: parent path is not a folder"
        )
    if panel_spec.has_symlink_component(root, HANDOFF_DIR):
        raise HandoffError(
            f"cannot write {first}: build/handoff: path is a symlink; "
            "refusing to write through it"
        )
    handoff_path = root / HANDOFF_DIR
    if handoff_path.exists():
        if not handoff_path.is_dir():
            raise HandoffError(
                f"cannot write {first}: parent path is not a folder"
            )
        if (handoff_path.stat().st_mode & 0o222) == 0:
            raise HandoffError(
                f"cannot write {first}: folder is read-only"
            )
    elif build_path.exists() and (build_path.stat().st_mode & 0o222) == 0:
        raise HandoffError(f"cannot write {first}: folder is read-only")

    for issue in issues:
        rel = folder_rel(issue)
        if panel_spec.has_symlink_component(root, rel):
            raise HandoffError(
                f"cannot write {rel.as_posix()}: path is a symlink; refusing "
                "to write through it"
            )
        if not panel_spec.is_within(root, root / rel):
            raise HandoffError(
                f"cannot write {rel.as_posix()}: path is outside the "
                "repository"
            )
        target = root / rel
        if not target.exists():
            continue
        if not target.is_dir():
            raise HandoffError(
                f"cannot write {rel.as_posix()}: path is not a folder"
            )
        if (target.stat().st_mode & 0o222) == 0:
            raise HandoffError(
                f"cannot write {rel.as_posix()}: folder is read-only"
            )
        if panel_spec.is_unreadable_dir(target):
            raise HandoffError(
                f"cannot write {rel.as_posix()}: cannot read folder: "
                "permission denied"
            )
        try:
            entries = sorted(target.iterdir(), key=lambda path: path.name)
        except OSError as exc:
            raise HandoffError(
                f"cannot write {rel.as_posix()}: cannot read folder: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        for path in entries:
            child = rel / path.name
            if path.is_symlink() or panel_spec.has_symlink_component(
                root, child
            ):
                raise HandoffError(
                    f"cannot write {child.as_posix()}: path is a symlink; "
                    "refusing to write through it"
                )
            if not path.is_file():
                raise HandoffError(
                    f"cannot write {child.as_posix()}: path is not a regular "
                    "file"
                )
            if (path.stat().st_mode & 0o222) == 0:
                raise HandoffError(
                    f"cannot write {child.as_posix()}: file is read-only"
                )


def run_pdf_build(root, issue):
    """Call the existing PDF build and return its ok line."""
    script = SCRIPT_DIR / "build_pdf.py"
    if not script.is_file():
        raise HandoffError("scripts/build_pdf.py is missing")
    command = [sys.executable, str(script)]
    if issue is not None:
        command.extend(["--issue", issue])
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        result = subprocess.run(
            command,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=BUILD_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise HandoffError("PDF build timed out") from None
    except OSError as exc:
        raise HandoffError(
            "PDF build could not run: "
            f"{exc.strerror or 'cannot run'}"
        ) from None
    lines = [
        line.strip()
        for line in ((result.stdout or "") + "\n" + (result.stderr or "")).splitlines()
        if line.strip()
    ]
    if result.returncode != 0:
        errors = [line for line in lines if line.startswith("Error:")]
        if errors:
            message = errors[0]
            if message.startswith("Error: "):
                message = message[len("Error: "):]
            raise HandoffError(message)
        if lines:
            raise HandoffError(f"PDF build failed: {lines[-1]}")
        raise HandoffError("PDF build failed")
    ok_lines = [
        line
        for line in lines
        if line.startswith("ok (") and line.endswith("pages written)")
    ]
    if not ok_lines:
        raise HandoffError("PDF build failed")
    return ok_lines[-1]


def build_checklist(issue):
    lines = [
        f"Handoff checklist: {issue}",
        f"Built PDF {pdf_name(issue)}: present",
        f"Delivery note {NOTE_NAME}: present",
        f"Checklist {CHECKLIST_NAME}: present",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def note_header_lines(issue, page_count, print_rules):
    trim = print_rules["trim"]
    bleed = print_rules["bleed"]
    ppi = print_rules["required_ppi"]
    trim_in = (
        f"{number_text(trim['width']['in'])} x "
        f"{number_text(trim['height']['in'])} in"
    )
    trim_mm = (
        f"{number_text(trim['width']['mm'])} x "
        f"{number_text(trim['height']['mm'])} mm"
    )
    return [
        f"Issue: {issue}",
        f"Page count: {page_count}",
        f"Trim size: {trim_in} ({trim_mm})",
        f"Bleed: {number_text(bleed['in'])} in "
        f"({number_text(bleed['mm'])} mm)",
        f"Pixels per inch: {number_text(ppi)}",
        f"Paper side: {PAPER_SIDE}",
        f"Spread rule: {SPREAD_RULE}",
    ]


def build_delivery_note(issue, page_count, print_rules, date_text, sizes):
    """Build the note with its own final byte size on its own file line."""
    header = note_header_lines(issue, page_count, print_rules)
    header.append(f"Date: {date_text}")

    def render(note_size):
        all_sizes = dict(sizes)
        all_sizes[NOTE_NAME] = note_size
        lines = list(header)
        for name in sorted(all_sizes):
            lines.append(f"File: {name} size: {all_sizes[name]} bytes")
        return ("\n".join(lines) + "\n").encode("utf-8")

    size = 0
    for _attempt in range(32):
        data = render(size)
        if len(data) == size:
            return data
        size = len(data)
    raise HandoffError("delivery note size did not settle")


def parse_pdf_page_count(pdf_bytes, pdf_rel):
    try:
        objects = pdf_check.parse_pdf(pdf_bytes)
        page_ids = pdf_check.page_ids_from_objects(objects)
    except pdf_check.PdfCheckError as exc:
        raise HandoffError(f"{pdf_rel.as_posix()}: {exc}") from None
    except (ValueError, IndexError, re.error):
        raise HandoffError(
            f"{pdf_rel.as_posix()}: not a valid PDF: cannot read structure"
        ) from None
    if not page_ids:
        raise HandoffError(f"{pdf_rel.as_posix()}: page count is 0")
    return len(page_ids)


def write_handoffs_atomic(root, jobs):
    """Stage every handoff folder, then swap complete folders into place."""
    parent = root / HANDOFF_DIR
    created = []
    staged = []
    committed = []
    try:
        if not parent.exists():
            missing = []
            current = parent
            while current != root and not current.exists():
                missing.append(current)
                current = current.parent
            for directory in reversed(missing):
                try:
                    directory.mkdir()
                except OSError as exc:
                    reason = exc.strerror or str(exc) or "cannot write"
                    raise HandoffError(
                        f"cannot write {HANDOFF_DIR.as_posix()}: {reason}"
                    ) from None
                created.append(directory)
        if (
            panel_spec.has_symlink_component(root, HANDOFF_DIR)
            or not parent.is_dir()
        ):
            raise HandoffError(
                f"cannot write {HANDOFF_DIR.as_posix()}: path is not a folder"
            )
        for issue, files in jobs:
            rel = folder_rel(issue)
            try:
                tmp_dir = Path(
                    tempfile.mkdtemp(
                        prefix=f".{issue}.",
                        suffix=".tmp",
                        dir=str(parent),
                    )
                )
            except OSError as exc:
                reason = exc.strerror or str(exc) or "cannot write"
                raise HandoffError(
                    f"cannot write {rel.as_posix()}: {reason}"
                ) from None
            entry = {"issue": issue, "rel": rel, "tmp": tmp_dir}
            staged.append(entry)
            for name in sorted(files):
                file_rel = rel / name
                data = files[name]
                fd = None
                tmp_file = None
                try:
                    fd, tmp_name = tempfile.mkstemp(
                        prefix=f".{name}.",
                        suffix=".tmp",
                        dir=str(tmp_dir),
                    )
                    tmp_file = Path(tmp_name)
                    with os.fdopen(fd, "wb") as handle:
                        fd = None
                        handle.write(data)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.chmod(tmp_name, 0o644)
                    os.replace(tmp_name, tmp_dir / name)
                    tmp_file = None
                except OSError as exc:
                    if fd is not None:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                    if tmp_file is not None:
                        try:
                            tmp_file.unlink()
                        except OSError:
                            pass
                    reason = exc.strerror or str(exc) or "cannot write"
                    raise HandoffError(
                        f"cannot write {file_rel.as_posix()}: {reason}"
                    ) from None

        for entry in staged:
            rel = entry["rel"]
            tmp_dir = entry["tmp"]
            target = root / rel
            backup = None
            if target.exists():
                backup = parent / f"{tmp_dir.name}.old"
                try:
                    os.replace(target, backup)
                except OSError as exc:
                    reason = exc.strerror or str(exc) or "cannot write"
                    raise HandoffError(
                        f"cannot write {rel.as_posix()}: {reason}"
                    ) from None
            try:
                os.replace(tmp_dir, target)
            except OSError as exc:
                if backup is not None:
                    try:
                        os.replace(backup, target)
                    except OSError:
                        pass
                reason = exc.strerror or str(exc) or "cannot write"
                raise HandoffError(
                    f"cannot write {rel.as_posix()}: {reason}"
                ) from None
            entry["done"] = True
            committed.append((entry, backup))
        for _entry, backup in committed:
            if backup is not None:
                try:
                    shutil.rmtree(backup)
                except OSError:
                    pass
        committed.clear()
    except HandoffError:
        for entry, backup in reversed(committed):
            rel = entry["rel"]
            target = root / rel
            tmp_dir = entry["tmp"]
            try:
                if backup is not None:
                    if target.exists():
                        discard = parent / f"{tmp_dir.name}.discard"
                        os.replace(target, discard)
                        shutil.rmtree(discard, ignore_errors=True)
                    os.replace(backup, target)
                else:
                    shutil.rmtree(target, ignore_errors=True)
            except OSError:
                pass
        raise
    finally:
        for entry in staged:
            tmp_dir = entry["tmp"]
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
        for directory in reversed(created):
            try:
                directory.rmdir()
            except OSError:
                pass


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args["help"]:
            print_usage()
            return 0
        root = Path(".")
        try:
            print_rules = print_check.load_print_rules(root)
        except print_check.PrintError as exc:
            raise HandoffError(str(exc)) from None
        try:
            plans = build_pdf.selected_plans(root, args["issue"])
        except build_pdf.PdfBuildError as exc:
            raise HandoffError(str(exc)) from None
        if not plans:
            print("ok (0 issues, 0 folders written)")
            return 0
        issues = [plan["issue"] for plan in plans]
        check_output_ready(root, issues)
        cleanup_stale_temps(root, issues)
        run_pdf_build(root, args["issue"])
        date_text = datetime.date.today().isoformat()
        jobs = []
        for issue in issues:
            pdf_rel = build_pdf.output_rel_for(issue)
            try:
                pdf_rel = build_pdf.check_relative_path(
                    root, pdf_rel, noun="built PDF"
                )
            except build_pdf.PdfBuildError as exc:
                raise HandoffError(str(exc)) from None
            pdf_path = root / pdf_rel
            if not pdf_path.exists():
                raise HandoffError(f"{pdf_rel.as_posix()} is not found")
            if not pdf_path.is_file():
                raise HandoffError(
                    f"{pdf_rel.as_posix()}: not a regular file"
                )
            try:
                pdf_mode = pdf_path.stat().st_mode
            except OSError as exc:
                raise HandoffError(
                    f"{pdf_rel.as_posix()}: cannot read: "
                    f"{exc.strerror or 'cannot read'}"
                ) from None
            if (pdf_mode & 0o444) == 0:
                raise HandoffError(
                    f"{pdf_rel.as_posix()}: cannot read: permission denied"
                )
            try:
                pdf_bytes = pdf_path.read_bytes()
            except OSError as exc:
                raise HandoffError(
                    f"{pdf_rel.as_posix()}: cannot read: "
                    f"{exc.strerror or 'cannot read'}"
                ) from None
            page_count = parse_pdf_page_count(pdf_bytes, pdf_rel)
            checklist_bytes = build_checklist(issue)
            note_bytes = build_delivery_note(
                issue,
                page_count,
                print_rules,
                date_text,
                {
                    CHECKLIST_NAME: len(checklist_bytes),
                    pdf_name(issue): len(pdf_bytes),
                },
            )
            total = len(pdf_bytes) + len(checklist_bytes) + len(note_bytes)
            if total > MAX_HANDOFF_BYTES:
                rel = folder_rel(issue)
                raise HandoffError(
                    f"{rel.as_posix()}: folder is too large: {total} bytes; "
                    f"cap is {format_byte_cap(MAX_HANDOFF_BYTES)}"
                )
            jobs.append(
                (
                    issue,
                    {
                        pdf_name(issue): pdf_bytes,
                        NOTE_NAME: note_bytes,
                        CHECKLIST_NAME: checklist_bytes,
                    },
                )
            )
        write_handoffs_atomic(root, jobs)
        print(f"ok ({len(jobs)} issues, {len(jobs)} folders written)")
        return 0
    except HandoffError as exc:
        text = str(exc)
        for line in text.splitlines() or [""]:
            print(f"Error: {clean_text(line)}")
        return 1
    except (OSError, ValueError) as exc:
        print(
            "Error: "
            + clean_text(
                getattr(exc, "strerror", None)
                or str(exc)
                or "handoff build failed"
            )
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
