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
import json
import re
import stat
import struct
import sys
import zlib
from pathlib import Path

sys.dont_write_bytecode = True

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
    ".avif",
    ".bmp",
    ".gif",
    ".heic",
    ".svg",
    ".webp",
}
IMAGE_EXT = {".png", ".jpg", ".jpeg"}
PANEL_FILE_RE = re.compile(
    r"^issue-([0-9]{2})_p([0-9]{2,3})_(pencils|inks|colors|flats)\.[a-z]+$"
)
PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
STATUS_FINAL_RE = re.compile(r"^Status:\s*final\b", re.M | re.I)
STATUS_DRAFT_RE = re.compile(r"^Status:\s*(?:script|outline)\b", re.M | re.I)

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
MAX_IMAGE_BYTES = 64 * 1024 * 1024


def script_panels_text(text):
    panels = []
    page = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            panels.append((page, int(panel_match.group(1))))
    return panels


def script_panels(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return script_panels_text(text)


def unreviewed_panels(root, issue):
    """Panel ids whose art review record is still result unset."""
    rel = Path("docs") / "art-review" / f"{issue}.json"
    if panel_spec.has_symlink_component(root, rel):
        return set()
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        return set()
    try:
        data = json.loads(text)
    except ValueError:
        return set()
    records = data.get("records") if isinstance(data, dict) else None
    if not isinstance(records, list):
        return set()
    ids = set()
    for record in records:
        if (
            isinstance(record, dict)
            and record.get("result") == "unset"
            and isinstance(record.get("panel"), str)
        ):
            ids.add(record["panel"])
    return ids


def collect_art_files(panels_dir, root):
    """Return (images, errors), refusing symlinks and unreadable folders."""
    images = []
    errors = []

    def walk(folder):
        if panel_spec.is_unreadable_dir(folder):
            errors.append(
                f"{folder.as_posix()}: cannot read folder: permission denied"
            )
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            errors.append(
                f"{folder.as_posix()}: cannot read folder: "
                f"{exc.strerror or exc}"
            )
            return
        for path in entries:
            if path.is_symlink():
                errors.append(
                    f"{path.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo"
                )
                continue
            if path.is_dir():
                if path.name.startswith("."):
                    continue
                walk(path)
                continue
            if not path.is_file():
                if path.suffix.lower() in ART_EXT:
                    errors.append(
                        f"{path.as_posix()}: not a regular file"
                    )
                continue
            if path.name.lower() == "readme.md" or path.name.startswith("."):
                continue
            if path.suffix.lower() in ART_EXT:
                images.append(path)

    walk(panels_dir)
    return images, errors


def art_files(panels_dir):
    panels_dir = Path(panels_dir)
    if (
        not panels_dir.is_dir()
        or panels_dir.is_symlink()
        or panel_spec.has_symlink_component(Path("."), panels_dir)
    ):
        return []
    images, _ = collect_art_files(panels_dir, Path("."))
    return images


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


def png_header_size(data):
    if len(data) < 24 or data[:8] != PNG_SIGNATURE:
        return None
    if data[12:16] != b"IHDR" or struct.unpack(">I", data[8:12])[0] != 13:
        return None
    return struct.unpack(">II", data[16:24])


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


def jpeg_header_size(data):
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return None
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            return None
        marker = data[pos]
        pos += 1
        if marker in (0x01, 0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            continue
        if pos + 2 > len(data):
            return None
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > len(data):
            return None
        if marker in JPEG_SOF_MARKERS and seg_len >= 7:
            height, width = struct.unpack(">HH", data[pos + 3 : pos + 7])
            return width, height
        if marker == 0xDA:
            return None
        pos += seg_len
    return None


def inspect_image(root, path):
    """Return ((width, height), None) or (None, one plain reason)."""
    if panel_spec.has_symlink_component(root, path):
        return None, "path is a symlink; refusing to read outside the repo"
    if not panel_spec.is_within(root, path):
        return None, "path is outside the repo"
    try:
        info = path.stat()
    except FileNotFoundError:
        return None, "is not found"
    except OSError as exc:
        return None, f"cannot read: {exc.strerror or exc}"
    if not stat.S_ISREG(info.st_mode):
        return None, "not a regular file"
    if info.st_size == 0:
        return None, "file is empty"
    if info.st_size > MAX_IMAGE_BYTES:
        return None, f"file is too large ({info.st_size} bytes)"
    if (info.st_mode & 0o444) == 0:
        return None, "cannot read: permission denied"
    try:
        data = path.read_bytes()
    except OSError as exc:
        return None, f"cannot read: {exc.strerror or exc}"
    suffix = path.suffix.lower()
    if suffix == ".png":
        size = png_size(data)
        if size is None:
            dims = png_header_size(data)
            if dims is not None and (dims[0] < 1 or dims[1] < 1):
                return (
                    None,
                    "PNG width/height fields must be 1 or more "
                    f"(got {dims[0]} x {dims[1]})",
                )
            return None, "image is not a valid PNG or JPEG"
        return size, None
    if suffix in (".jpg", ".jpeg"):
        size = jpeg_size(data)
        if size is None:
            dims = jpeg_header_size(data)
            if dims is not None and (dims[0] < 1 or dims[1] < 1):
                return (
                    None,
                    "JPEG width/height fields must be 1 or more "
                    f"(got {dims[0]} x {dims[1]})",
                )
            return None, "image is not a valid PNG or JPEG"
        return size, None
    return None, "image is not a valid PNG or JPEG"


def image_size(path):
    path = Path(path)
    if path.is_symlink():
        return None
    size, _ = inspect_image(Path("."), path)
    return size


def main():
    argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/art_check.py")
        return
    if argv:
        print(f"Error: unexpected argument '{argv[0]}'")
        sys.exit(1)

    root = Path(".")
    script_dir = root / "script"
    panels_root = root / "panels"
    errors = []
    missing = []

    script_states = {}
    if panel_spec.has_symlink_component(root, script_dir):
        errors.append(
            "script: folder is a symlink; refusing to read outside the repo"
        )
    elif not script_dir.is_dir():
        errors.append("script/: folder is missing")
    elif panel_spec.is_unreadable_dir(script_dir):
        errors.append("script/: cannot read folder: permission denied")
    else:
        try:
            script_children = sorted(script_dir.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            errors.append(
                f"script/: cannot read folder: {exc.strerror or exc}"
            )
            script_children = []
        for issue_dir in script_children:
            if issue_dir.name == ".gitkeep" or issue_dir.name.startswith("."):
                continue
            if issue_dir.is_symlink():
                script_states[issue_dir.name] = (
                    "error",
                    f"{issue_dir.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo",
                )
                continue
            if not issue_dir.is_dir():
                continue
            if panel_spec.is_unreadable_dir(issue_dir):
                script_states[issue_dir.name] = (
                    "error",
                    f"{issue_dir.as_posix()}: cannot read folder: "
                    "permission denied",
                )
                continue
            try:
                entries = [
                    p for p in issue_dir.iterdir() if p.name != ".gitkeep"
                ]
            except OSError as exc:
                script_states[issue_dir.name] = (
                    "error",
                    f"{issue_dir.as_posix()}: cannot read folder: "
                    f"{exc.strerror or exc}",
                )
                continue
            if not entries:
                continue
            script_file = issue_dir / "script.md"
            if panel_spec.has_symlink_component(root, script_file):
                script_states[issue_dir.name] = (
                    "error",
                    f"{script_file.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo",
                )
                continue
            if not script_file.exists():
                script_states[issue_dir.name] = (
                    "error",
                    f"{script_file.as_posix()}: is not found",
                )
                continue
            if not script_file.is_file():
                script_states[issue_dir.name] = (
                    "error",
                    f"{script_file.as_posix()}: not a regular file",
                )
                continue
            text, error = panel_spec.safe_read_text(root, script_file)
            if error:
                script_states[issue_dir.name] = ("error", error)
            else:
                script_states[issue_dir.name] = ("ok", script_file, text)

    panel_dirs = {}
    if panel_spec.has_symlink_component(root, panels_root):
        errors.append(
            "panels: folder is a symlink; refusing to read outside the repo"
        )
    elif not panels_root.is_dir():
        errors.append("panels/: folder is missing")
    elif panel_spec.is_unreadable_dir(panels_root):
        errors.append("panels/: cannot read folder: permission denied")
    else:
        try:
            panel_children = sorted(panels_root.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            errors.append(
                f"panels/: cannot read folder: {exc.strerror or exc}"
            )
            panel_children = []
        for issue_dir in panel_children:
            if issue_dir.name == ".gitkeep" or issue_dir.name.startswith("."):
                continue
            if issue_dir.is_symlink():
                errors.append(
                    f"{issue_dir.as_posix()}: path is a symlink; "
                    "refusing to read outside the repo"
                )
                continue
            if issue_dir.is_dir():
                panel_dirs[issue_dir.name] = issue_dir

    for issue in sorted(set(script_states) | set(panel_dirs)):
        state = script_states.get(issue)
        issue_dir = panel_dirs.get(issue)
        images = []
        scan_errors = []
        if issue_dir is not None:
            images, scan_errors = collect_art_files(issue_dir, root)
        if state is not None and state[0] == "error":
            errors.append(state[1])
            errors.extend(scan_errors)
            continue
        if state is None:
            if not images and not scan_errors:
                if issue_dir is not None:
                    try:
                        has_entries = any(
                            p.name != ".gitkeep" for p in issue_dir.iterdir()
                        )
                    except OSError:
                        has_entries = True
                    if not has_entries:
                        continue
                else:
                    continue
            errors.append(f"script/{issue}/script.md: is not found")
            text = None
            panels = []
            final = False
            draft = False
            specs = {}
        else:
            script_file, text = state[1], state[2]
            errors.extend(panel_spec.validate_script_text(script_file, text))
            panels = script_panels_text(text)
            final = STATUS_FINAL_RE.search(text) is not None
            draft = (
                STATUS_DRAFT_RE.search(text) is not None
                and not images
                and bool(panels)
            )
            try:
                specs = {
                    entry["index"]: entry
                    for entry in panel_spec.issue_panels_text(text)
                }
            except ValueError as exc:
                errors.append(f"{script_file.as_posix()}: {exc}")
                specs = {}

        errors.extend(scan_errors)
        panel_map = {index: pair for index, pair in enumerate(panels, start=1)}
        image_panels = set()
        panel_stages = {}
        stage_paths = {}

        for path in images:
            match = PANEL_FILE_RE.match(path.name)
            if not match or f"issue-{match.group(1)}" != issue:
                errors.append(
                    f"{path.as_posix()}: {issue}: image name must look like "
                    f"{issue}_p01_inks.png"
                )
                continue
            index = int(match.group(2))
            if index not in panel_map:
                errors.append(
                    f"{path.as_posix()}: {issue}: extra panel image for panel "
                    f"p{index:02d}; no scripted page/panel matches it "
                    f"(script has {len(panels)} panel(s))"
                )
                continue
            image_panels.add(index)
            stage = match.group(3)
            page, panel = panel_map[index]
            label = f"{issue} page {page} panel {panel}"
            if (index, stage) in stage_paths:
                errors.append(
                    f"{path.as_posix()}: {label}: duplicate {stage} image for "
                    f"panel p{index:02d} (already {stage_paths[(index, stage)].as_posix()})"
                )
            else:
                stage_paths[(index, stage)] = path
                panel_stages.setdefault(index, set()).add(stage)
            if path.suffix.lower() not in IMAGE_EXT:
                errors.append(
                    f"{path.as_posix()}: {label}: image must be a valid PNG or "
                    f"JPEG file, not '{path.suffix}'"
                )
                continue
            size, reason = inspect_image(root, path)
            if size is None:
                errors.append(f"{path.as_posix()}: {label}: {reason}")
                continue
            width, height = size
            spec = specs.get(index)
            if spec is not None:
                need_width = spec["width"]
                need_height = spec["height"]
                if width != need_width or height != need_height:
                    errors.append(
                        f"{path.as_posix()}: {label}: image is {width} x "
                        f"{height} pixels, needs {need_width} x {need_height} "
                        f"pixels (panel p{index:02d})"
                    )
            if (
                width < panel_spec.MIN_WIDTH_PX
                or height < panel_spec.MIN_HEIGHT_PX
            ):
                errors.append(
                    f"{path.as_posix()}: {label}: image is {width} x {height} "
                    f"pixels, below minimum {panel_spec.MIN_WIDTH_PX} x "
                    f"{panel_spec.MIN_HEIGHT_PX} pixels"
                )

        unreviewed = unreviewed_panels(root, issue)
        for index in sorted(panel_map):
            page, panel = panel_map[index]
            panel_id = f"p{index:02d}"
            if index not in image_panels:
                message = (
                    f"panels/{issue}: {issue} page {page} panel {panel}: "
                    f"missing panel image for panel p{index:02d} "
                    f"(expected like {issue}_p{index:02d}_inks.png)"
                )
                if draft or panel_id in unreviewed:
                    missing.append(message)
                else:
                    errors.append(message)
            if final and "colors" not in panel_stages.get(index, set()):
                errors.append(
                    f"panels/{issue}: {issue} page {page} panel {panel}: "
                    f"missing colors image for final issue (panel p{index:02d})"
                )

    if errors:
        print(f"{len(errors)} problem(s):")
        for error in errors:
            print(" -", error)
        if missing:
            print(f"{len(missing)} panel image(s) missing (not a pass):")
            for item in missing:
                print(" -", item)
        sys.exit(1)
    if missing:
        print(f"{len(missing)} panel image(s) missing (draft issue, not a pass):")
        for item in missing:
            print(" -", item)
        return
    print("OK: panel art passed all checks")


if __name__ == "__main__":
    main()
