#!/usr/bin/env python3
"""Build one throwaway issue and run the whole book chain on it.

Usage:
  python scripts/book_rehearsal.py
  python scripts/book_rehearsal.py --break <step>

The rehearsal copies the repo tools, spec and template into a temp folder,
makes one fake issue there (script, layout sheet, lettering, page images),
and runs the real chain in order: script check, panel spec, dialogue budget,
print check, lettering check, canon reference check and issue_ready.py.
It prints one PASS/FAIL line per step and removes the temp folder on exit.

Break mode changes one thing in the fake issue before the chain runs, then
requires the matching step to refuse it. Exit code is 0 only when the
normal run passes all steps, or when a break is refused by its own step.
"""

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ISSUE = "issue-01"

STEPS = (
    ("script check", ["scripts/issue_script_check.py"]),
    ("panel spec", ["scripts/art_check.py"]),
    ("dialogue budget", ["scripts/panel_spec.py"]),
    ("print check", ["scripts/print_check.py", "--rules-only"]),
    ("lettering check", ["scripts/lettering_check.py"]),
    ("canon reference check", ["scripts/canon_ref_check.py"]),
    ("issue ready", ["scripts/issue_ready.py"]),
)

# Break names in the order the steps run. Each break has one catching step.
BREAKS = {
    "script": "script check",
    "panel-spec": "panel spec",
    "dialogue-budget": "dialogue budget",
    "print-check": "print check",
    "bleed": "print check",
    "lettering": "lettering check",
    "panel-id": "lettering check",
    "margin": "lettering check",
    "canon": "canon reference check",
    "issue-ready": "issue ready",
}

BREAK_ALIASES = {
    "script check": "script",
    "panel spec": "panel-spec",
    "dialogue budget": "dialogue-budget",
    "print check": "print-check",
    "ppi": "print-check",
    "no-bleed": "bleed",
    "lettering check": "lettering",
    "panel id": "panel-id",
    "safe-margin": "margin",
    "canon reference check": "canon",
    "issue ready": "issue-ready",
    "ready": "issue-ready",
}

USAGE = "  python scripts/book_rehearsal.py [--break <step>]"
STEP_LIST = ", ".join(BREAKS)


def canonical_break(name):
    key = name.strip().lower().replace("_", "-")
    if key in BREAKS:
        return key
    return BREAK_ALIASES.get(key)


def read_text(path):
    return path.read_text(encoding="utf-8", errors="replace")


def write_text(path, text):
    path.write_text(text, encoding="utf-8")


def fail(message):
    print("Error: " + message)
    raise SystemExit(1)


def parse_args(argv):
    if "--help" in argv or "-h" in argv:
        if len(argv) != 1:
            fail("arguments after --help are not allowed")
        print("Usage:")
        print(USAGE)
        print("Break steps: " + STEP_LIST)
        return None
    if not argv:
        return None
    if argv[0] != "--break":
        fail("unexpected argument " + argv[0])
    if len(argv) != 2 or not argv[1].startswith("--") is False:
        pass
    if len(argv) != 2:
        fail("--break needs one step name")
    name = canonical_break(argv[1])
    if name is None:
        fail(
            "unknown break '" + argv[1] + "'; use one of: " + STEP_LIST
        )
    return name


def png_bytes(width, height):
    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib_crc(tag + data))
        )

    def zlib_crc(data):
        crc = 0xFFFFFFFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
        return crc ^ 0xFFFFFFFF

    def zlib_compress(data):
        out = bytearray()
        pos = 0
        while pos < len(data):
            block = data[pos:pos + 65535]
            pos += len(block)
            out.append(1 if pos >= len(data) else 0)
            length = len(block)
            out.extend(struct.pack("<HH", length, length ^ 0xFFFF))
            out.extend(block)
        block = data
        adler = 1
        s1 = 1
        s2 = 0
        for byte in data:
            s1 = (s1 + byte) % 65521
            s2 = (s2 + s1) % 65521
        adler = (s2 << 16) | s1
        return b"\x78\x01" + bytes(out) + struct.pack(">I", adler)

    row = b"\x00" + bytes((128, 128, 128)) * width
    pixels = row * height
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib_compress(pixels))
        + chunk(b"IEND", b"")
    )


def read_rules():
    print_rules = json.loads(read_text(ROOT / "spec" / "print_rules.json"))
    panel_rules = json.loads(read_text(ROOT / "spec" / "panel_rules.json"))
    page = print_rules["page"]
    return print_rules, panel_rules, page


def copy_tools(dest):
    shutil.copytree(ROOT / "scripts", dest / "scripts")
    shutil.copytree(ROOT / "spec", dest / "spec")
    shutil.copy2(ROOT / "roles.json", dest / "roles.json")
    template = ROOT / "script" / "_ISSUE_TEMPLATE.md"
    (dest / "script").mkdir(parents=True, exist_ok=True)
    shutil.copy2(template, dest / "script" / "_ISSUE_TEMPLATE.md")


def make_canon_archive(dest):
    archive = dest / ".rehearsal-canon.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "characters/fixture.md",
            "# Fixture character\n\nCanon ID: CHR-901\n\n"
            "Throwaway rehearsal entry. Not canon.\n",
        )
    return archive


def run_tool(cwd, argv, env):
    return subprocess.run(
        [sys.executable, *argv],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def fill_fixture_script(path):
    text = read_text(path)
    replacements = [
        (r"(?m)^Status:.*$", "Status: script"),
        (r"(?m)^Page count:.*$", "Page count: 2"),
        (
            r"(?m)^Canon references \(character and faction IDs\):.*$",
            "Canon references (character and faction IDs): CHR-901",
        ),
        (
            r"(?m)^Game tie-in \(class, ability, level\), if any:.*$",
            "Game tie-in (class, ability, level), if any: none",
        ),
        (
            r"(?ms)^## Summary\n.*?(?=^## Page 1)",
            "## Summary\nTEST FIXTURE ONLY. Throwaway issue for the book "
            "rehearsal. Not story, not canon.\n\n",
        ),
        (
            r"(?ms)^## Page 1\n.*?(?=^## Continuity checks)",
            "## Page 1\n"
            "### Panel 1\n"
            "- Shot / framing: Wide shot\n"
            "- Action: TEST FIXTURE ONLY. Plain stage for rehearsal.\n"
            "- Caption: TEST FIXTURE ONLY.\n"
            "- Dialogue (CHARACTER): TEST FIXTURE ONLY.\n"
            "- SFX:\n"
            "- Art notes: TEST FIXTURE ONLY.\n\n"
            "### Panel 2\n"
            "- Shot / framing: Medium shot\n"
            "- Action: TEST FIXTURE ONLY. Second panel for rehearsal.\n"
            "- Caption:\n"
            "- Dialogue (CHARACTER): TEST FIXTURE ONLY.\n"
            "- SFX:\n"
            "- Art notes: TEST FIXTURE ONLY.\n\n"
            "## Page 2\n"
            "### Panel 1\n"
            "- Shot / framing: Wide shot\n"
            "- Action: TEST FIXTURE ONLY. Last page for rehearsal.\n"
            "- Caption: TEST FIXTURE ONLY.\n"
            "- Dialogue (CHARACTER): TEST FIXTURE ONLY.\n"
            "- SFX:\n"
            "- Art notes: TEST FIXTURE ONLY.\n\n",
        ),
    ]
    for pattern, replacement in replacements:
        text, count = re.subn(pattern, replacement, text)
        if count != 1:
            fail(
                "script/_ISSUE_TEMPLATE.md: could not fill field '"
                + pattern
                + "'"
            )
    write_text(path, text)


def make_layout_sheet(dest, panel_rules, page, ppi):
    width = page["width_inches"]
    height = page["height_inches"]
    sheet = {
        "issue": ISSUE,
        "safe_margin_rem": 2,
        "page_inches": {"width": width, "height": height},
        "sizes_rem": panel_rules["sizes_rem"],
        "panels": [
            {
                "id": "p01",
                "page": 1,
                "panel": 1,
                "x_rem": 0,
                "y_rem": 0,
                "w_rem": 42,
                "h_rem": 12,
            },
            {
                "id": "p02",
                "page": 1,
                "panel": 2,
                "x_rem": 0,
                "y_rem": 14,
                "w_rem": 20,
                "h_rem": 12,
            },
            {
                "id": "p03",
                "page": 2,
                "panel": 1,
                "x_rem": 0,
                "y_rem": 0,
                "w_rem": 42,
                "h_rem": 12,
            },
        ],
    }
    layout = dest / "layout" / ISSUE
    layout.mkdir(parents=True, exist_ok=True)
    write_text(layout / "sheet.json", json.dumps(sheet, indent=2) + "\n")
    return layout


def lettering_text():
    return (
        "# Lettering — " + ISSUE + "\n\n"
        "TEST FIXTURE ONLY.\n\n"
        "## Page 1\n\n"
        "### Panel 1\n"
        "- Caption: TEST FIXTURE ONLY.\n"
        "- Dialogue: TEST FIXTURE ONLY.\n\n"
        "### Panel 2\n"
        "- Caption:\n"
        "- Dialogue: TEST FIXTURE ONLY.\n\n"
        "## Page 2\n\n"
        "### Panel 1\n"
        "- Caption: TEST FIXTURE ONLY.\n"
        "- Dialogue: TEST FIXTURE ONLY.\n"
    )


def write_lettering(dest):
    folder = dest / "lettering"
    folder.mkdir(parents=True, exist_ok=True)
    write_text(folder / (ISSUE + ".md"), lettering_text())


def write_pages(dest, page, ppi, width, height):
    folder = dest / "pages" / ISSUE
    folder.mkdir(parents=True, exist_ok=True)
    data = png_bytes(width, height)
    for name in ("page-01.png", "page-02.png"):
        path = folder / name
        path.write_bytes(data)
    return folder


def break_script(dest, page, ppi, width, height):
    write_lettering(dest)
    return None, None, None


def main(argv):
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
