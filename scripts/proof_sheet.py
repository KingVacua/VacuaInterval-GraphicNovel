#!/usr/bin/env python3
"""Build one contact sheet of every page proof for an issue.

Usage:
  python scripts/proof_sheet.py
  python scripts/proof_sheet.py --issue 01
  python scripts/proof_sheet.py --help

The default issue is 01. The tool reads script/<issue>/script.md and the repo
print and panel rules through scripts/page_proof.py, then writes one contact
sheet to build/proof/<issue>/sheet.svg. Pages sit in reading order, several to
a row, each with a plain label above it and the page proof picture inside it.
A summary block at the top gives the issue, page count, total panels, and one
result line for the whole issue.

The sheet does not copy the print or panel numbers. It imports
scripts/page_proof.py for the page model and page proof drawing. It writes no
story text, changes no script, canon or art, and makes no network calls.

A clean run prints 'ok (N pages, M panels, K pages not ready)' and exits 0.
While there is no script/issue-01/script.md, it writes the empty sheet and
prints 'ok (0 pages, 0 panels, 0 pages not ready)'. A bad issue, missing
script, page with no size, page count over the sheet limit, or build folder
it cannot write prints one plain Error line and exits 1.
"""
import os
import re
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import page_proof  # noqa: E402
import panel_spec  # noqa: E402

DEFAULT_ISSUE = "01"
OUTPUT_ROOT = Path("build") / "proof"
MAX_SHEET_PAGES = 32
PAGES_PER_ROW = 4
SHEET_MARGIN = 28.0
COLUMN_GAP = 24.0
ROW_GAP = 26.0
PAGE_WIDTH = 240.0
LABEL_FONT_SIZE = 13.0
LABEL_HEIGHT = 24.0
MIN_SHEET_WIDTH = 760.0
SUMMARY_HEIGHT = 126.0
EMPTY_SUMMARY_HEIGHT = 152.0
SUMMARY_GAP = 18.0
FRAME_RE = re.compile(r'<rect class="panel-frame"')


class SheetError(Exception):
    """One plain error line for a page proof sheet problem."""


def plain_text(value):
    return page_proof.plain_text(value)


def short_arg(raw, limit=80):
    return page_proof.short_arg(raw, limit)


def num(value):
    return page_proof.num(value)


def check_issue_inputs(root, raw_issue):
    """Return (issue, has_script). Refuse unknown issue or missing script."""
    issue = page_proof.normalize_issue(raw_issue)
    script_dir_rel = Path("script")
    if panel_spec.has_symlink_component(root, script_dir_rel):
        raise SheetError(
            "script/: path is a symlink; refusing to read outside the repo"
        )
    script_dir = root / script_dir_rel
    if not script_dir.exists():
        if issue == page_proof.DEFAULT_ISSUE:
            return issue, False
        raise SheetError(
            f"unknown issue '{short_arg(raw_issue)}': "
            f"{script_dir_rel.as_posix()}/{issue} is not found"
        )
    if not script_dir.is_dir():
        raise SheetError("script/: not a folder")
    if panel_spec.is_unreadable_dir(script_dir):
        raise SheetError("script/: cannot read folder: permission denied")
    folder_rel = script_dir_rel / issue
    if panel_spec.has_symlink_component(root, folder_rel):
        raise SheetError(
            f"{folder_rel.as_posix()}: path is a symlink; refusing to read "
            "outside the repo"
        )
    folder = root / folder_rel
    if not folder.exists():
        if issue == page_proof.DEFAULT_ISSUE:
            return issue, False
        raise SheetError(
            f"unknown issue '{short_arg(raw_issue)}': "
            f"{folder_rel.as_posix()} is not found"
        )
    if not folder.is_dir():
        raise SheetError(f"{folder_rel.as_posix()}: not a folder")
    if panel_spec.is_unreadable_dir(folder):
        raise SheetError(
            f"{folder_rel.as_posix()}: cannot read folder: permission denied"
        )
    script_rel = folder_rel / "script.md"
    if panel_spec.has_symlink_component(root, script_rel):
        raise SheetError(
            f"{script_rel.as_posix()}: path is a symlink; refusing to read "
            "outside the repo"
        )
    script_path = root / script_rel
    if not script_path.exists() or not script_path.is_file():
        raise SheetError(
            f"{script_rel.as_posix()}: no script for the issue"
        )
    return issue, True


def render_page_inner(page, print_rules, panel_rules):
    """Return (inner SVG, viewBox, page ok) from the shared page proof."""
    svg = page_proof.render_page_svg(page, print_rules, panel_rules)
    start = svg.find("<svg")
    open_end = svg.find(">", start)
    close_start = svg.rfind("</svg>")
    if start < 0 or open_end < 0 or close_start < 0:
        raise SheetError(
            f"Page {page['number']} proof could not be drawn"
        )
    opening = svg[start : open_end + 1]
    view_match = re.search(r'viewBox="([^"]+)"', opening)
    if not view_match:
        raise SheetError(
            f"Page {page['number']} proof has no view box"
        )
    inner = svg[open_end + 1 : close_start].strip()
    frames = len(FRAME_RE.findall(inner))
    return inner, view_match.group(1), frames == len(page["panels"])


def build_sheet_svg(issue, proof_pages, print_rules, panel_rules):
    page_w_in = float(print_rules["page_size"]["width"]["in"])
    page_h_in = float(print_rules["page_size"]["height"]["in"])
    thumb_h = PAGE_WIDTH * page_h_in / page_w_in
    columns = min(PAGES_PER_ROW, max(1, len(proof_pages)))
    rows = (
        (len(proof_pages) + columns - 1) // columns
        if proof_pages
        else 0
    )
    grid_width = (
        columns * PAGE_WIDTH + max(0, columns - 1) * COLUMN_GAP
    )
    width = max(MIN_SHEET_WIDTH, SHEET_MARGIN * 2.0 + grid_width)
    summary_h = SUMMARY_HEIGHT if proof_pages else EMPTY_SUMMARY_HEIGHT
    grid_top = SHEET_MARGIN + summary_h + SUMMARY_GAP
    if rows:
        height = (
            grid_top
            + rows * (LABEL_HEIGHT + thumb_h)
            + max(0, rows - 1) * ROW_GAP
            + SHEET_MARGIN
        )
    else:
        height = SHEET_MARGIN * 2.0 + summary_h
    total_panels = sum(len(page["panels"]) for page in proof_pages)
    page_parts = []
    not_ready = 0
    for index, page in enumerate(proof_pages):
        number = page["number"]
        count = len(page["panels"])
        inner, view_box, page_ok = render_page_inner(
            page, print_rules, panel_rules
        )
        status = "print ok" if page_ok else "not ready"
        if not page_ok:
            not_ready += 1
        noun = "panel" if count == 1 else "panels"
        label = f"Page {number} \u2014 {count} {noun} \u2014 {status}"
        row = index // columns
        col = index % columns
        x = SHEET_MARGIN + col * (PAGE_WIDTH + COLUMN_GAP)
        y = grid_top + row * (LABEL_HEIGHT + thumb_h + ROW_GAP)
        parts = [
            (
                f'<g class="sheet-page" data-page="{number}" '
                f'data-panels="{count}" '
                f'data-status="{"ok" if page_ok else "not-ready"}">'
            ),
            (
                f'<text class="page-label" x="{num(x)}" '
                f'y="{num(y + 16)}" font-family="sans-serif" '
                f'font-size="{num(LABEL_FONT_SIZE)}">'
                f"{xml_escape(label)}</text>"
            ),
            (
                f'<svg class="page-proof" data-page="{number}" '
                f'x="{num(x)}" y="{num(y + LABEL_HEIGHT)}" '
                f'width="{num(PAGE_WIDTH)}" height="{num(thumb_h)}" '
                f'viewBox="{view_box}">'
            ),
            inner,
            "</svg>",
            "</g>",
        ]
        page_parts.extend(parts)
    result_line = (
        f"ok ({len(proof_pages)} pages, {total_panels} panels, "
        f"{not_ready} pages not ready)"
    )
    box_w = width - 2.0 * SHEET_MARGIN
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'class="proof-sheet" data-issue="{xml_escape(issue)}" '
            f'width="{num(width)}" height="{num(height)}" '
            f'viewBox="0 0 {num(width)} {num(height)}">'
        ),
        f"<title>Proof sheet {xml_escape(issue)}</title>",
        (
            f'<rect class="summary-box" x="{num(SHEET_MARGIN)}" '
            f'y="{num(SHEET_MARGIN)}" width="{num(box_w)}" '
            f'height="{num(summary_h)}" fill="#f4f4f4" '
            'stroke="#222222" stroke-width="1"/>'
        ),
        (
            f'<text class="summary-issue" x="{num(SHEET_MARGIN + 16.0)}" '
            f'y="{num(SHEET_MARGIN + 26.0)}" font-family="sans-serif" '
            f'font-size="15">Issue: {xml_escape(issue)}</text>'
        ),
        (
            f'<text class="summary-pages" x="{num(SHEET_MARGIN + 16.0)}" '
            f'y="{num(SHEET_MARGIN + 50.0)}" font-family="sans-serif" '
            f'font-size="15">Pages: {len(proof_pages)}</text>'
        ),
        (
            f'<text class="summary-panels" x="{num(SHEET_MARGIN + 16.0)}" '
            f'y="{num(SHEET_MARGIN + 74.0)}" font-family="sans-serif" '
            f'font-size="15">Panels: {total_panels}</text>'
        ),
        (
            f'<text class="summary-result" x="{num(SHEET_MARGIN + 16.0)}" '
            f'y="{num(SHEET_MARGIN + 101.0)}" font-family="sans-serif" '
            f'font-size="16" font-weight="bold">'
            f"{xml_escape(result_line)}</text>"
        ),
    ]
    if not proof_pages:
        parts.append(
            f'<text class="sheet-empty" x="{num(SHEET_MARGIN + 16.0)}" '
            f'y="{num(SHEET_MARGIN + 128.0)}" font-family="sans-serif" '
            'font-size="14">No pages yet.</text>'
        )
    parts.extend(page_parts)
    parts.append("</svg>")
    return "\n".join(parts) + "\n", {
        "pages": len(proof_pages),
        "panels": total_panels,
        "not_ready": not_ready,
        "result": result_line,
    }


def write_sheet(root, rel, content):
    rel = Path(rel)
    if panel_spec.has_symlink_component(root, rel.parent):
        raise SheetError(
            f"{rel.parent.as_posix()}: path is a symlink; refusing to write "
            "through it"
        )
    out_path = root / rel
    if out_path.is_symlink():
        raise SheetError(
            f"{rel.as_posix()}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise SheetError(f"{rel.as_posix()}: path is outside the repository")
    current = root
    for part in rel.parent.parts:
        current = current / part
        if not current.exists():
            break
        shown = current.relative_to(root).as_posix()
        if current.is_symlink():
            raise SheetError(
                f"{shown}: path is a symlink; refusing to write through it"
            )
        if not current.is_dir():
            raise SheetError(f"{shown}: not a folder")
        try:
            info = current.stat()
        except OSError as exc:
            raise SheetError(
                f"{shown}: cannot write sheet: "
                f"{exc.strerror or 'cannot stat folder'}"
            ) from None
        if (info.st_mode & 0o222) == 0:
            raise SheetError(
                f"{shown}: cannot write sheet: permission denied"
            )
    out_dir = root / rel.parent
    out_path = root / rel
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SheetError(
            f"{rel.parent.as_posix()}: cannot create folder: "
            f"{exc.strerror or 'cannot create'}"
        ) from None
    if out_path.is_symlink():
        raise SheetError(
            f"{rel.as_posix()}: path is a symlink; refusing to write through it"
        )
    if out_path.exists():
        if not out_path.is_file():
            raise SheetError(f"{rel.as_posix()}: not a regular file")
        try:
            info = out_path.stat()
        except OSError as exc:
            raise SheetError(
                f"{rel.as_posix()}: cannot write sheet: "
                f"{exc.strerror or 'cannot stat'}"
            ) from None
        if (info.st_mode & 0o222) == 0:
            raise SheetError(
                f"{rel.as_posix()}: cannot write sheet: permission denied"
            )
    temp_name = None
    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=".sheet.svg.", suffix=".tmp", dir=str(out_dir)
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if panel_spec.has_symlink_component(root, rel) or out_path.is_symlink():
            raise SheetError(
                f"{rel.as_posix()}: path is a symlink; refusing to write "
                "through it"
            )
        if out_path.exists() and not out_path.is_file():
            raise SheetError(f"{rel.as_posix()}: not a regular file")
        os.replace(temp_name, out_path)
        temp_name = None
    except OSError as exc:
        raise SheetError(
            f"{rel.as_posix()}: cannot write sheet: "
            f"{exc.strerror or 'write failed'}"
        ) from None
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def build_sheet(root, raw_issue=DEFAULT_ISSUE):
    issue, _has_script = check_issue_inputs(root, raw_issue)
    source_key = page_proof.source_state(root, issue)
    shown, _plan_pages, proof_pages, print_rules, panel_rules = (
        page_proof.build_model(root, issue)
    )
    if len(proof_pages) > MAX_SHEET_PAGES:
        bad_page = proof_pages[MAX_SHEET_PAGES]["number"]
        raise SheetError(
            f"{shown}: Page {bad_page} is over the sheet page count "
            f"(max {MAX_SHEET_PAGES})."
        )
    svg, summary = build_sheet_svg(
        issue, proof_pages, print_rules, panel_rules
    )
    if page_proof.source_state(root, issue) != source_key:
        raise SheetError(
            f"{shown}: script changed while building the sheet; run it again"
        )
    output_rel = OUTPUT_ROOT / issue / "sheet.svg"
    write_sheet(root, output_rel, svg)
    summary.update(
        {"issue": issue, "output": output_rel.as_posix()}
    )
    return summary


def print_usage():
    print(
        "Usage: python scripts/proof_sheet.py [--issue <number>]\n"
        "\n"
        "Build one contact sheet at build/proof/<issue>/sheet.svg from\n"
        "script/<issue>/script.md and the print and panel rules. The default\n"
        "issue is 01. Pages sit in reading order, several to a row, with one\n"
        "plain label above each page and the page proof picture below it. A\n"
        "summary block at the top gives the issue, page count, total panels,\n"
        "and the result line.\n"
        "\n"
        "A clean run prints 'ok (N pages, M panels, K pages not ready)' and\n"
        "exits 0. With no script/issue-01/script.md it writes the empty sheet\n"
        "and prints 'ok (0 pages, 0 panels, 0 pages not ready)'. A bad issue,\n"
        "missing script, page with no size, page count over the sheet limit,\n"
        "or build folder it cannot write prints one Error line and exits 1.\n"
    )


def parse_args(argv):
    issue = DEFAULT_ISSUE
    if not argv:
        return {"help": False, "issue": issue}
    if any(arg in ("-h", "--help") for arg in argv):
        return {"help": True, "issue": issue}
    seen_issue = False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise SheetError("--issue needs an issue number")
            index += 1
            value = argv[index]
        elif arg.startswith("--issue="):
            value = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            raise SheetError(f"unknown option '{short_arg(arg)}'")
        else:
            raise SheetError(f"unexpected argument '{short_arg(arg)}'")
        if seen_issue:
            raise SheetError("give --issue only once")
        if not str(value).strip():
            raise SheetError("--issue needs an issue number")
        issue = value
        seen_issue = True
        index += 1
    return {"help": False, "issue": issue}


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args.get("help"):
            print_usage()
            return 0
        summary = build_sheet(Path("."), args["issue"])
    except (SheetError, page_proof.ProofError) as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except OSError as exc:
        print(
            "Error: cannot finish proof sheet: "
            f"{plain_text(exc.strerror or 'filesystem error')}"
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1
    print(
        f"ok ({summary['pages']} pages, {summary['panels']} panels, "
        f"{summary['not_ready']} pages not ready)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
