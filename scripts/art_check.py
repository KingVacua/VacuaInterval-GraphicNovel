#!/usr/bin/env python3
"""Check that every scripted panel has valid art and every art file belongs to one.

Naming follows panels/README.md and scripts/ci_check.py:
issue-NN_pPP_<stage>.<ext> (for example issue-01_p03_inks.png).
PP is the panel number in reading order across the issue (1-based:
Page 1 Panel 1 = p01, Page 1 Panel 2 = p02, Page 2 Panel 1 = p03).
Stage is pencils, inks, colors or flats. Any one image per panel is enough.
When a script says "Status: final", every panel also needs a colors image.

Every matching image must be a valid PNG or JPEG, at least the minimum size,
and the exact pixel size that scripts/panel_spec.py prints for its panel.
"""
import re
import struct
import sys
import zlib
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

ART_EXT = {
    ".png",
    ".psd",
    ".clip",
    ".kra",
    ".tif",
    ".tiff",
    ".jpg",
    ".jpeg",
    ".ai",
    ".pdf",
}
IMAGE_EXT = {".png", ".jpg", ".jpeg"}
PANEL_FILE_RE = re.compile(
    r"^issue-(\d{2})_p(\d{2,3})_(pencils|inks|colors|flats)\.[a-z]+$"
)
PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
STATUS_FINAL_RE = re.compile(r"^Status:\s*final\b", re.M | re.I)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SOF_MARKERS = {
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
}


def script_panels(path):
    panels = []
    page = None
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            panels.append((page, int(panel_match.group(1))))
    return panels


def art_files(panels_dir):
    if not panels_dir.is_dir():
        return []
    found = []
    for path in sorted(panels_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.name.lower() == "readme.md" or path.name.startswith("."):
            continue
        if path.suffix.lower() in ART_EXT:
            found.append(path)
    return found


def png_size(data):
    if len(data) < 33 or data[:8] != PNG_SIGNATURE:
        return None
    if data[12:16] != b"IHDR" or struct.unpack(">I", data[8:12])[0] != 13:
        return None
    width, height = struct.unpack(">II", data[16:24])
    if width < 1 or height < 1:
        return None
    pos = 8
    seen_idat = False
    seen_iend = False
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(data):
            return None
        stored_crc = struct.unpack(">I", data[pos + 8 + length : end])[0]
        if zlib.crc32(data[pos + 4 : pos + 8 + length]) & 0xFFFFFFFF != stored_crc:
            return None
        if chunk_type == b"IDAT":
            seen_idat = True
        if chunk_type == b"IEND":
            seen_iend = True
            break
        pos = end
    if not seen_idat or not seen_iend:
        return None
    return width, height


def jpeg_size(data):
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    pos = 2
    width = None
    height = None
    seen_eoi = False
    while pos < len(data):
        if data[pos] != 0xFF:
            return None
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            return None
        marker = data[pos]
        pos += 1
        if marker == 0xD9:
            seen_eoi = True
            break
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if pos + 2 > len(data):
            return None
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > len(data):
            return None
        if marker in JPEG_SOF_MARKERS:
            if seg_len < 7:
                return None
            height, width = struct.unpack(">HH", data[pos + 3 : pos + 7])
        if marker == 0xDA:
            seen_eoi = data.find(b"\xff\xd9", pos + seg_len) != -1
            break
        pos += seg_len
    if width is None or height is None or width < 1 or height < 1:
        return None
    if not seen_eoi:
        return None
    return width, height


def image_size(path):
    try:
        data = path.read_bytes()
    except OSError:
        return None
    suffix = path.suffix.lower()
    if suffix == ".png":
        return png_size(data)
    if suffix in (".jpg", ".jpeg"):
        return jpeg_size(data)
    return None


def main():
    root = Path(".")
    script_dir = root / "script"
    panels_root = root / "panels"
    errors = []

    script_issues = {}
    if script_dir.is_dir():
        for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
            entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
            if not entries:
                continue
            script_file = issue_dir / "script.md"
            if not script_file.is_file():
                continue
            script_issues[issue_dir.name] = script_file

    panel_issue_dirs = {}
    if panels_root.is_dir():
        for issue_dir in sorted(p for p in panels_root.iterdir() if p.is_dir()):
            panel_issue_dirs[issue_dir.name] = issue_dir

    for issue in sorted(set(script_issues) | set(panel_issue_dirs)):
        script_file = script_issues.get(issue)
        panels = script_panels(script_file) if script_file else []
        final = False
        if script_file:
            text = script_file.read_text(encoding="utf-8", errors="replace")
            final = STATUS_FINAL_RE.search(text) is not None
        panel_map = {index: pair for index, pair in enumerate(panels, start=1)}
        specs = {}
        if script_file:
            specs = {
                entry["index"]: entry
                for entry in panel_spec.issue_panels(script_file)
            }
        images = art_files(panel_issue_dirs.get(issue, panels_root / issue))
        image_panels = set()
        panel_stages = {}

        for path in images:
            match = PANEL_FILE_RE.match(path.name)
            if not match or f"issue-{match.group(1)}" != issue:
                errors.append(
                    f"{path}: {issue}: image name must look like "
                    f"{issue}_p01_inks.png"
                )
                continue
            index = int(match.group(2))
            if index not in panel_map:
                errors.append(
                    f"{path}: {issue}: extra panel image for panel p{index:02d}; "
                    f"no scripted page/panel matches it "
                    f"(script has {len(panels)} panel(s))"
                )
                continue
            image_panels.add(index)
            panel_stages.setdefault(index, set()).add(match.group(3))
            page, panel = panel_map[index]
            label = f"{issue} page {page} panel {panel}"
            if path.suffix.lower() not in IMAGE_EXT:
                errors.append(
                    f"{path}: {label}: image must be a valid PNG or JPEG "
                    f"file, not '{path.suffix}'"
                )
                continue
            size = image_size(path)
            if size is None:
                errors.append(
                    f"{path}: {label}: image is not a valid PNG or JPEG"
                )
                continue
            width, height = size
            spec = specs.get(index)
            if spec is not None:
                need_width = spec["width"]
                need_height = spec["height"]
                if width != need_width or height != need_height:
                    errors.append(
                        f"{path}: {label}: image is {width} x {height} pixels, "
                        f"needs {need_width} x {need_height} pixels "
                        f"(panel p{index:02d})"
                    )
            if (
                width < panel_spec.MIN_WIDTH_PX
                or height < panel_spec.MIN_HEIGHT_PX
            ):
                errors.append(
                    f"{path}: {label}: image is {width} x {height} pixels, "
                    f"below minimum {panel_spec.MIN_WIDTH_PX} x "
                    f"{panel_spec.MIN_HEIGHT_PX} pixels"
                )

        for index in sorted(panel_map):
            page, panel = panel_map[index]
            if index not in image_panels:
                errors.append(
                    f"panels/{issue}: {issue} page {page} panel {panel}: "
                    f"missing panel image for panel p{index:02d} "
                    f"(expected like {issue}_p{index:02d}_inks.png)"
                )
            if final and "colors" not in panel_stages.get(index, set()):
                errors.append(
                    f"panels/{issue}: {issue} page {page} panel {panel}: "
                    f"missing colors image for final issue (panel p{index:02d})"
                )

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        sys.exit(1)
    print("OK: panel art passed all checks")


if __name__ == "__main__":
    main()
