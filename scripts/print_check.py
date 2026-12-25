#!/usr/bin/env python3
"""Check page images for print, and validate the print rules.

Usage:
  python scripts/print_check.py <page-image-or-folder>
  python scripts/print_check.py --sheet <issue> <page-image-or-folder>
  python scripts/print_check.py --rules-only

Page geometry, pixel density, bleed, colour space and size cap come from
spec/print_rules.json. The safe margin and panel shapes come from
spec/panel_rules.json. The layout sheet JSON at build/spec/<issue>.json is
used only for the --sheet page count and the panel safe-margin warning.
"""
import contextlib
import importlib.util
import io
import itertools
import json
import math
import os
import re
import stat
import struct
import subprocess
import sys
import zlib
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import layout_sheet  # noqa: E402
import lfs_check  # noqa: E402
import panel_spec  # noqa: E402
from timeout_guard import TimeoutUnavailable, time_limit  # noqa: E402

PRINT_RULES_PATH = Path("spec/print_rules.json")
SHEET_DIR = Path("build/spec")
PRINT_RULES_REL = "spec/print_rules.json"
MAX_ARG_CHARS = 4096
MAX_IMAGE_BYTES = 256 * 1024 * 1024
MAX_IMAGE_SIDE = 20_000
MAX_IMAGE_PIXELS = 120_000_000
MAX_PNG_RAW_BYTES = 512 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SOF_MARKERS = {
    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
}
PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
PNG_ALLOWED_DEPTHS = {
    0: {1, 2, 4, 8, 16},
    2: {8, 16},
    3: {1, 2, 4, 8},
    4: {8, 16},
    6: {8, 16},
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}
HELPER_TIMEOUT = 300.0
HELPER_TIMEOUT_ENV = "PRINT_CHECK_HELPER_TIMEOUT"


class PrintError(Exception):
    """One plain error line for bad input or bad rules."""


class ImageError(Exception):
    """One plain reason an image is not readable."""


def clean_text(value):
    return "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(value)
    )


def short_arg(raw, limit=80):
    text = clean_text(raw)
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def shown(path):
    return clean_text(Path(path).as_posix())


def fmt_number(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return f"{value:g}" if isinstance(value, float) else str(value)


def short_value(value, limit=60):
    if isinstance(value, str):
        text = json.dumps(value)
    else:
        try:
            text = json.dumps(value)
        except (TypeError, ValueError):
            text = str(value)
    text = clean_text(text)
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def value_note(value, include_values):
    if not include_values:
        return ""
    return f" (got {short_value(value)})"


def is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def print_error(message):
    print(f"Error: {clean_text(message)}")


def print_warning(message):
    print(f"Warning: {clean_text(message)}")


def json_no_duplicates(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate key {key!r}")
        data[key] = value
    return data


def load_json_text(root, rel, include_values=False):
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise PrintError(error)
    try:
        data = json.loads(text, object_pairs_hook=json_no_duplicates)
    except ValueError as exc:
        reason = " ".join(str(exc).splitlines())
        if include_values:
            snippet = " ".join(text.split())
            if snippet:
                reason += f" (near {short_value(snippet, 60)})"
        raise PrintError(f"{rel.as_posix()}: invalid JSON: {reason}") from None
    return data


def _dimension_problem(container, label, errors, include_values=False):
    if not isinstance(container, dict):
        errors.append(
            f"{label} must be an object{value_note(container, include_values)}"
        )
        return
    for unit in ("in", "mm"):
        value = container.get(unit)
        if not is_number(value) or value <= 0:
            errors.append(
                f"{label} {unit} must be a positive number"
                f"{value_note(value, include_values)}"
            )
    if all(is_number(container.get(unit)) for unit in ("in", "mm")):
        inches = float(container["in"])
        millimetres = float(container["mm"])
        if abs(millimetres - inches * 25.4) > 0.06:
            errors.append(
                f"{label} mm and in values do not agree "
                f"({fmt_number(millimetres)} mm vs {fmt_number(inches)} in)"
            )


def validate_print_rules(data, include_values=False):
    errors = []
    if not isinstance(data, dict):
        return [
            "top level must be an object"
            f"{value_note(data, include_values)}"
        ]
    if "version" in data and data["version"] != 1:
        errors.append(
            f"version must be 1{value_note(data['version'], include_values)}"
        )

    page_size = data.get("page_size")
    if not isinstance(page_size, dict):
        errors.append(
            "page_size must be an object"
            f"{value_note(page_size, include_values)}"
        )
        page_size = None
    else:
        _dimension_problem(
            page_size.get("width"), "page_size width", errors, include_values
        )
        _dimension_problem(
            page_size.get("height"), "page_size height", errors, include_values
        )

    bleed = data.get("bleed")
    _dimension_problem(bleed, "bleed", errors, include_values)

    trim = data.get("trim")
    if not isinstance(trim, dict):
        errors.append(
            f"trim must be an object{value_note(trim, include_values)}"
        )
        trim = None
    else:
        _dimension_problem(
            trim.get("width"), "trim width", errors, include_values
        )
        _dimension_problem(
            trim.get("height"), "trim height", errors, include_values
        )

    if (
        isinstance(page_size, dict)
        and isinstance(trim, dict)
        and isinstance(bleed, dict)
    ):
        for axis in ("width", "height"):
            page = page_size.get(axis)
            finished = trim.get(axis)
            if not isinstance(page, dict) or not isinstance(finished, dict):
                continue
            if not all(
                is_number(part.get(unit))
                for part in (page, finished, bleed)
                for unit in ("in", "mm")
            ):
                continue
            bleed_in = float(bleed["in"])
            bleed_mm = float(bleed["mm"])
            wanted_in = float(finished["in"]) + 2.0 * bleed_in
            wanted_mm = float(finished["mm"]) + 2.0 * bleed_mm
            if abs(float(page["in"]) - wanted_in) > 0.02:
                errors.append(
                    f"page_size {axis} in must equal trim {axis} in plus "
                    "two bleeds"
                )
            if abs(float(page["mm"]) - wanted_mm) > 0.5:
                errors.append(
                    f"page_size {axis} mm must equal trim {axis} mm plus "
                    "two bleeds"
                )

    tolerance = data.get("shape_tolerance")
    if not is_number(tolerance) or not (0 < float(tolerance) <= 0.25):
        errors.append(
            "shape_tolerance must be a number above 0 and at most 0.25"
            f"{value_note(tolerance, include_values)}"
        )

    ppi = data.get("required_ppi")
    if not is_number(ppi) or ppi <= 0 or ppi > 2400:
        errors.append(
            "required_ppi must be a number above 0 and at most 2400"
            f"{value_note(ppi, include_values)}"
        )

    size_cap = data.get("size_cap")
    if not isinstance(size_cap, dict):
        errors.append(
            f"size_cap must be an object{value_note(size_cap, include_values)}"
        )
    else:
        for field in ("width_px", "height_px", "file_mb"):
            value = size_cap.get(field)
            if not is_number(value) or value <= 0:
                errors.append(
                    f"size_cap {field} must be a positive number"
                    f"{value_note(value, include_values)}"
                )

    colour = data.get("colour_space")
    if not isinstance(colour, dict):
        errors.append(
            "colour_space must be an object"
            f"{value_note(colour, include_values)}"
        )
    else:
        required = colour.get("required")
        if not isinstance(required, str) or not required.strip():
            errors.append(
                "colour_space required must be non-empty text"
                f"{value_note(required, include_values)}"
            )
        elif required.strip().upper() not in ("RGB", "CMYK"):
            errors.append(
                "colour_space required must be RGB or CMYK"
                f"{value_note(required, include_values)}"
            )
        note = colour.get("note")
        if not isinstance(note, str) or not note.strip():
            errors.append(
                "colour_space note must be non-empty text"
                f"{value_note(note, include_values)}"
            )
        elif len(note) > 500 or panel_spec._has_control(note):
            errors.append(
                "colour_space note contains unsupported characters"
                f"{value_note(note, include_values)}"
            )
    return errors


def load_print_rules(root, include_values=False):
    data = load_json_text(root, PRINT_RULES_PATH, include_values=include_values)
    problems = validate_print_rules(data, include_values=include_values)
    if problems:
        raise PrintError(f"{PRINT_RULES_REL}: " + "; ".join(problems))
    return data


def load_panel_rules(root):
    panel_rules = panel_spec.load_panel_rules(root)
    return panel_rules


def load_sheet(root, raw):
    if panel_spec.argument_problem(raw):
        raise PrintError("--sheet argument " + panel_spec.argument_problem(raw))
    label, _folder, _script = panel_spec.sheet_target_from_arg(root, raw)
    rel = SHEET_DIR / f"{label}.json"
    data = load_json_text(root, rel)
    if not isinstance(data, dict):
        raise PrintError(f"{rel.as_posix()}: sheet must be a JSON object")
    pages = data.get("pages")
    if not isinstance(pages, list):
        raise PrintError(f"{rel.as_posix()}: sheet pages are missing or not a list")
    for index, page in enumerate(pages, start=1):
        if not isinstance(page, dict):
            raise PrintError(
                f"{rel.as_posix()}: sheet page {index} must be an object"
            )
        panels = page.get("panels")
        if not isinstance(panels, list):
            raise PrintError(
                f"{rel.as_posix()}: sheet page {index} panels must be a list"
            )
    return label, data


def resolve_input(root, raw):
    if len(raw) > MAX_ARG_CHARS:
        raise PrintError("page path is too long")
    if panel_spec._has_control(raw):
        raise PrintError("page path contains control characters")
    if not raw.strip():
        raise PrintError("page path is empty")
    candidate = Path(raw)
    if candidate.is_absolute():
        root_abs = Path(os.path.abspath("."))
        abs_path = Path(os.path.abspath(raw))
        try:
            rel = abs_path.relative_to(root_abs)
        except ValueError:
            raise PrintError(
                f"{short_arg(raw)}: path is outside the repository"
            ) from None
    else:
        if ".." in raw.replace("\\", "/").split("/"):
            raise PrintError(f"{short_arg(raw)}: path is outside the repository")
        rel = candidate
    pretty = rel.as_posix() or "."
    if panel_spec.has_symlink_component(root, rel):
        raise PrintError(
            f"{pretty}: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, rel):
        raise PrintError(f"{pretty}: path is outside the repository")
    if not rel.exists():
        raise PrintError(f"{pretty}: page image or folder is not found")
    return rel


def natural_key(path):
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.lower())
        for part in re.split(r"(\d+)", path.as_posix())
    )


def collect_pages(root, rel):
    if rel.is_dir():
        if panel_spec.is_unreadable_dir(rel):
            raise PrintError(
                f"{shown(rel)}: cannot read folder: permission denied"
            )
        pages = []
        errors = []

        def walk(folder):
            try:
                entries = sorted(folder.iterdir(), key=natural_key)
            except OSError as exc:
                errors.append(
                    f"{shown(folder)}: cannot read folder: "
                    f"{exc.strerror or 'cannot read'}"
                )
                return
            for path in entries:
                if path.is_symlink():
                    errors.append(
                        f"{shown(path)}: path is a symlink; "
                        "refusing to read outside the repo"
                    )
                    continue
                if path.is_dir():
                    if path.name.startswith("."):
                        continue
                    walk(path)
                    continue
                if path.name == ".gitkeep":
                    continue
                if not stat.S_ISREG(path.stat().st_mode):
                    errors.append(f"{shown(path)}: not a regular file")
                    continue
                pages.append(path)

        walk(rel)
        if errors:
            raise PrintError("\n".join(errors))
        if not pages:
            raise PrintError(f"{shown(rel)}: folder has no page images")
        return pages
    if not stat.S_ISREG(rel.stat().st_mode):
        raise PrintError(f"{shown(rel)}: not a regular file")
    return [rel]


def parse_png(data):
    if len(data) < 8 or data[:8] != PNG_SIGNATURE:
        raise ImageError("image is not a valid PNG or JPEG")
    pos = 8
    ihdr = None
    idat = bytearray()
    palette = None
    transparency = None
    seen_iend = False
    while pos < len(data):
        if pos + 12 > len(data):
            raise ImageError("PNG chunk is truncated")
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(data):
            raise ImageError("PNG chunk is truncated")
        chunk = data[pos + 8 : pos + 8 + length]
        stored_crc = struct.unpack(">I", data[pos + 8 + length : end])[0]
        actual_crc = zlib.crc32(data[pos + 4 : pos + 8 + length]) & 0xFFFFFFFF
        if actual_crc != stored_crc:
            raise ImageError("PNG chunk checksum does not match")
        if ihdr is None and kind != b"IHDR":
            raise ImageError("PNG does not start with IHDR")
        if kind == b"IHDR":
            if ihdr is not None or length != 13:
                raise ImageError("PNG has a bad IHDR chunk")
            width, height, depth, colour_type, compression, filter_method, interlace = (
                struct.unpack(">IIBBBBB", chunk)
            )
            if width < 1 or height < 1:
                raise ImageError("PNG width and height must be 1 or more")
            if colour_type not in PNG_CHANNELS:
                raise ImageError("PNG colour type is not supported")
            if depth not in PNG_ALLOWED_DEPTHS[colour_type]:
                raise ImageError("PNG bit depth is not supported")
            if compression != 0 or filter_method != 0:
                raise ImageError("PNG compression or filter method is not valid")
            if interlace != 0:
                raise ImageError("interlaced PNG is not supported")
            ihdr = (width, height, depth, colour_type)
        elif kind == b"PLTE":
            if palette is not None or length == 0 or length % 3 != 0:
                raise ImageError("PNG palette chunk is not valid")
            palette = bytes(chunk)
        elif kind == b"tRNS":
            if transparency is not None:
                raise ImageError("PNG has two transparency chunks")
            transparency = bytes(chunk)
        elif kind == b"IDAT":
            if not seen_iend:
                idat.extend(chunk)
        elif kind == b"IEND":
            if length != 0:
                raise ImageError("PNG IEND chunk is not empty")
            seen_iend = True
            pos = end
            break
        pos = end
    if ihdr is None or not seen_iend or not idat:
        raise ImageError("PNG is missing image data")
    if pos != len(data):
        raise ImageError("PNG has data after IEND")
    width, height, depth, colour_type = ihdr
    if colour_type == 3 and palette is None:
        raise ImageError("indexed PNG has no palette")
    if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE:
        raise ImageError("PNG width or height is too large to check")
    if width * height > MAX_IMAGE_PIXELS:
        raise ImageError("PNG has too many pixels to check")
    channels = PNG_CHANNELS[colour_type]
    bits_per_pixel = channels * depth
    row_bytes = (width * bits_per_pixel + 7) // 8
    expected_raw = height * (1 + row_bytes)
    if expected_raw > MAX_PNG_RAW_BYTES:
        raise ImageError("PNG has too much pixel data to check")
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(bytes(idat), expected_raw + 1)
        raw += decoder.flush()
    except zlib.error:
        raise ImageError("PNG pixel data is not valid") from None
    if len(raw) != expected_raw or not decoder.eof:
        raise ImageError("PNG pixel data size does not match its header")
    if colour_type in (2, 3, 6):
        colour_space = "RGB"
    else:
        colour_space = "Grayscale"
    return {
        "format": "PNG",
        "width": width,
        "height": height,
        "colour_space": colour_space,
        "png": {
            "width": width,
            "height": height,
            "depth": depth,
            "colour_type": colour_type,
            "channels": channels,
            "bpp": max(1, (bits_per_pixel + 7) // 8),
            "row_bytes": row_bytes,
            "raw": raw,
            "palette": palette,
            "transparency": transparency,
        },
    }


def parse_jpeg(data):
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        raise ImageError("image is not a valid PNG or JPEG")
    pos = 2
    width = None
    height = None
    components = None
    seen_eoi = False
    while pos < len(data):
        if data[pos] != 0xFF:
            raise ImageError("JPEG marker is missing")
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            raise ImageError("JPEG is truncated")
        marker = data[pos]
        pos += 1
        if marker == 0xD9:
            seen_eoi = True
            break
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if pos + 2 > len(data):
            raise ImageError("JPEG segment is truncated")
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > len(data):
            raise ImageError("JPEG segment is truncated")
        segment = data[pos + 2 : pos + seg_len]
        if marker in JPEG_SOF_MARKERS:
            if len(segment) < 6:
                raise ImageError("JPEG frame header is truncated")
            height, width = struct.unpack(">HH", segment[1:5])
            components = segment[5]
            if len(segment) < 6 + 3 * components:
                raise ImageError("JPEG frame header is truncated")
        if marker == 0xDA:
            if data.find(b"\xff\xd9", pos + seg_len) != -1:
                seen_eoi = True
            break
        pos += seg_len
    if width is None or height is None or components is None:
        raise ImageError("JPEG has no frame header")
    if width < 1 or height < 1:
        raise ImageError("JPEG width and height must be 1 or more")
    if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE:
        raise ImageError("JPEG width or height is too large to check")
    if width * height > MAX_IMAGE_PIXELS:
        raise ImageError("JPEG has too many pixels to check")
    if not seen_eoi:
        raise ImageError("JPEG is missing its end marker")
    if components == 1:
        colour_space = "Grayscale"
    elif components == 3:
        colour_space = "RGB"
    elif components == 4:
        colour_space = "CMYK"
    else:
        colour_space = f"{components} components"
    return {
        "format": "JPEG",
        "width": width,
        "height": height,
        "colour_space": colour_space,
        "jpeg": {"components": components},
    }


def read_image(root, rel):
    pretty = shown(rel)
    if panel_spec.has_symlink_component(root, rel):
        raise ImageError("path is a symlink; refusing to read outside the repo")
    if not panel_spec.is_within(root, rel):
        raise ImageError("path is outside the repository")
    try:
        info = rel.stat()
    except OSError as exc:
        raise ImageError(f"cannot read: {exc.strerror or 'cannot read'}") from None
    if not stat.S_ISREG(info.st_mode):
        raise ImageError("not a regular file")
    if info.st_size == 0:
        raise ImageError("not a readable image: file is empty")
    if info.st_size > MAX_IMAGE_BYTES:
        raise ImageError("not a readable image: file is too large to check")
    if (info.st_mode & 0o444) == 0:
        raise ImageError("not a readable image: cannot read: permission denied")
    try:
        prefix = lfs_check.first_bytes(rel)
    except OSError as exc:
        raise ImageError(
            f"not a readable image: cannot read: {exc.strerror or 'cannot read'}"
        ) from None
    if lfs_check.is_pointer(prefix):
        raise lfs_check.LfsPointerError(lfs_check.pointer_message(pretty))
    suffix = rel.suffix.lower()
    if suffix not in IMAGE_EXTENSIONS:
        raise ImageError("not a readable image: needs a PNG or JPEG file")
    try:
        data = rel.read_bytes()
    except OSError as exc:
        raise ImageError(
            f"not a readable image: cannot read: {exc.strerror or 'cannot read'}"
        ) from None
    try:
        if suffix == ".png":
            parsed = parse_png(data)
        else:
            parsed = parse_jpeg(data)
    except ImageError as exc:
        raise ImageError(f"not a readable image: {exc}") from None
    parsed["file_bytes"] = len(data)
    parsed["path"] = pretty
    return parsed


def required_pixels(inches, ppi):
    return int(math.ceil(float(inches) * float(ppi) - 1e-9))


def image_limits(rules):
    ppi = float(rules["required_ppi"])
    trim_w = float(rules["trim"]["width"]["in"])
    trim_h = float(rules["trim"]["height"]["in"])
    page_w = float(rules["page_size"]["width"]["in"])
    page_h = float(rules["page_size"]["height"]["in"])
    return {
        "ppi": ppi,
        "trim_w_in": trim_w,
        "trim_h_in": trim_h,
        "page_w_in": page_w,
        "page_h_in": page_h,
        "bleed_in": float(rules["bleed"]["in"]),
        "trim_w_px": required_pixels(trim_w, ppi),
        "trim_h_px": required_pixels(trim_h, ppi),
        "full_w_px": required_pixels(page_w, ppi),
        "full_h_px": required_pixels(page_h, ppi),
    }


def geometry_refusal(image, rules):
    width = image["width"]
    height = image["height"]
    limits = image_limits(rules)
    ppi = limits["ppi"]
    tolerance = float(rules["shape_tolerance"])
    expected_ratio = limits["trim_w_in"] / limits["trim_h_in"]
    actual_ratio = width / height
    if abs(actual_ratio - expected_ratio) / expected_ratio > tolerance:
        return (
            "sides do not match the page shape: image is "
            f"{width} x {height} pixels, page shape is "
            f"{fmt_number(limits['trim_w_in'])} x "
            f"{fmt_number(limits['trim_h_in'])} in"
        )
    if width < limits["trim_w_px"] or height < limits["trim_h_px"]:
        return (
            f"pixel size does not reach the required {fmt_number(ppi)} "
            "pixels per inch (ppi) at the page size: image is "
            f"{width} x {height} pixels, needs at least "
            f"{limits['trim_w_px']} x {limits['trim_h_px']} pixels for "
            f"{fmt_number(limits['trim_w_in'])} x "
            f"{fmt_number(limits['trim_h_in'])} in"
        )
    if width < limits["full_w_px"] or height < limits["full_h_px"]:
        return (
            "no bleed area: image is "
            f"{width} x {height} pixels, needs at least "
            f"{limits['full_w_px']} x {limits['full_h_px']} pixels for "
            f"{fmt_number(limits['bleed_in'])} in bleed on each side at "
            f"{fmt_number(ppi)} ppi"
        )
    if image["format"] == "PNG":
        try:
            reaches = png_art_reaches_trim(image, rules)
        except ImageError as exc:
            return f"not a readable image: {exc}"
        if not reaches:
            return (
                "art does not reach the trim: blank or transparent pixels "
                "touch the trim edge inside the "
                f"{fmt_number(limits['trim_w_in'])} x "
                f"{fmt_number(limits['trim_h_in'])} in trim"
            )
    return None


def _sample_bits(line, x, depth):
    bit_pos = x * depth
    byte_index = bit_pos // 8
    shift = 8 - depth - (bit_pos % 8)
    mask = (1 << depth) - 1
    return (line[byte_index] >> shift) & mask


def _pixel_blank(png, line, x):
    colour_type = png["colour_type"]
    depth = png["depth"]
    if colour_type == 6:
        if depth == 8:
            offset = x * 4
            red, green, blue, alpha = line[offset : offset + 4]
        else:
            offset = x * 8
            red, green, blue, alpha = (
                line[offset],
                line[offset + 2],
                line[offset + 4],
                line[offset + 6],
            )
        return alpha == 0 or (red >= 250 and green >= 250 and blue >= 250)
    if colour_type == 2:
        if depth == 8:
            offset = x * 3
            red, green, blue = line[offset : offset + 3]
        else:
            offset = x * 6
            red, green, blue = (
                line[offset],
                line[offset + 2],
                line[offset + 4],
            )
        return red >= 250 and green >= 250 and blue >= 250
    if colour_type == 4:
        if depth == 8:
            offset = x * 2
            value, alpha = line[offset], line[offset + 1]
        else:
            offset = x * 4
            value, alpha = line[offset], line[offset + 2]
        return alpha == 0 or value >= 250
    if colour_type == 0:
        if depth == 8:
            value = line[x]
        elif depth == 16:
            value = line[x * 2]
        else:
            value = _sample_bits(line, x, depth)
            maximum = (1 << depth) - 1
            return value >= max(1, int(round(maximum * 250 / 255)))
        return value >= 250
    if colour_type == 3:
        if depth == 8:
            index = line[x]
        else:
            index = _sample_bits(line, x, depth)
        palette = png["palette"]
        transparency = png["transparency"]
        if transparency is not None and index < len(transparency):
            if transparency[index] == 0:
                return True
        offset = index * 3
        if offset + 3 > len(palette):
            return True
        red, green, blue = palette[offset : offset + 3]
        return red >= 250 and green >= 250 and blue >= 250
    return False


def _unfiltered_rows(png):
    raw = png["raw"]
    width = png["width"]
    height = png["height"]
    row_bytes = png["row_bytes"]
    bpp = png["bpp"]
    prev = bytes(row_bytes)
    pos = 0
    for y in range(height):
        filter_type = raw[pos]
        pos += 1
        line = bytearray(raw[pos : pos + row_bytes])
        pos += row_bytes
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for i in range(bpp, row_bytes):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif filter_type == 2:
            for i in range(row_bytes):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif filter_type == 3:
            for i in range(row_bytes):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(row_bytes):
                left = line[i - bpp] if i >= bpp else 0
                up = prev[i]
                upper_left = prev[i - bpp] if i >= bpp else 0
                p = left + up - upper_left
                pa = abs(p - left)
                pb = abs(p - up)
                pc = abs(p - upper_left)
                if pa <= pb and pa <= pc:
                    predictor = left
                elif pb <= pc:
                    predictor = up
                else:
                    predictor = upper_left
                line[i] = (line[i] + predictor) & 0xFF
        else:
            raise ImageError("PNG filter type is not valid")
        yield y, line
        prev = bytes(line)


def png_art_reaches_trim(image, rules):
    png = image["png"]
    width = image["width"]
    height = image["height"]
    limits = image_limits(rules)
    left = int(round(limits["bleed_in"] / limits["page_w_in"] * width))
    top = int(round(limits["bleed_in"] / limits["page_h_in"] * height))
    left = max(0, min(width - 1, left))
    top = max(0, min(height - 1, top))
    right = width - 1 - left
    bottom = height - 1 - top
    if right < left or bottom < top:
        return False
    found_top = False
    found_bottom = False
    found_left = False
    found_right = False
    for y, line in _unfiltered_rows(png):
        if y > bottom:
            break
        if y == top or y == bottom:
            for x in range(left, right + 1):
                if not _pixel_blank(png, line, x):
                    if y == top:
                        found_top = True
                    if y == bottom:
                        found_bottom = True
                    break
        if y >= top:
            if not _pixel_blank(png, line, left):
                found_left = True
            if not _pixel_blank(png, line, right):
                found_right = True
        if found_top and found_bottom and found_left and found_right:
            return True
    return found_top and found_bottom and found_left and found_right


def image_warnings(image, rules):
    warnings = []
    width = image["width"]
    height = image["height"]
    cap = rules["size_cap"]
    cap_w = int(cap["width_px"])
    cap_h = int(cap["height_px"])
    if width > cap_w or height > cap_h:
        warnings.append(
            "page is above the size cap: image is "
            f"{width} x {height} pixels, cap is {cap_w} x {cap_h} pixels"
        )
    cap_bytes = float(cap["file_mb"]) * 1024 * 1024
    if image["file_bytes"] > cap_bytes:
        warnings.append(
            "page is above the size cap: file is "
            f"{image['file_bytes'] / (1024 * 1024):.1f} MB, cap is "
            f"{fmt_number(cap['file_mb'])} MB"
        )
    required = rules["colour_space"]["required"].strip().upper()
    actual = image["colour_space"].upper()
    if actual != required:
        warnings.append(
            f"wrong colour space: image is {image['colour_space']}, "
            f"required is {required}"
        )
    return warnings


def panel_margin_warning(page_index, page, panel_rules):
    panels = page.get("panels", [])
    if not panels:
        return None
    margin = panel_rules.get("safe_margin", {})
    value = margin.get("value")
    unit = margin.get("unit")
    if not is_number(value) or not isinstance(unit, str):
        return None
    unit_key = unit.strip().lower()
    if unit_key == "rem":
        margin_rem = float(value)
    elif unit_key == "px":
        margin_rem = float(value) / float(layout_sheet.ROOT_FONT_PX)
    else:
        return None
    page_width = float(layout_sheet.PAGE_MAX_REM)
    padding = float(layout_sheet.PAGE_PADDING_REM)
    gap = float(layout_sheet.PANEL_GAP_REM)
    min_col = float(layout_sheet.PANEL_MIN_REM)
    content = page_width - 2.0 * padding
    if content <= 0 or min_col <= 0 or gap < 0:
        return None
    capacity = max(1, int((content + gap) // (min_col + gap)))
    columns = max(1, min(len(panels), capacity))
    cell_width = (content - (columns - 1) * gap) / columns
    page_number = page.get("page", page_index)
    for index, panel in enumerate(panels):
        column = index % columns
        x = padding + column * (cell_width + gap)
        if (
            x < margin_rem - 1e-9
            or x + cell_width > page_width - margin_rem + 1e-9
        ):
            panel_id = panel.get("id") if isinstance(panel, dict) else None
            label = f"Page {page_number}"
            if panel_id:
                label += f" Panel {panel.get('panel', index + 1)} ({panel_id})"
            return (
                f"{label} panel boxes from the layout sheet land inside "
                f"the {fmt_number(value)} {unit} safe margin"
            )
    return None


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True}
    rules_only = False
    sheet_arg = None
    paths = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--rules-only":
            rules_only = True
        elif arg == "--sheet":
            if index + 1 >= len(argv):
                raise PrintError("--sheet needs an issue number or issue folder")
            index += 1
            sheet_arg = argv[index]
            if not sheet_arg:
                raise PrintError("--sheet needs an issue number or issue folder")
        elif arg.startswith("--sheet="):
            sheet_arg = arg.split("=", 1)[1]
            if not sheet_arg:
                raise PrintError("--sheet needs an issue number or issue folder")
        elif arg.startswith("-"):
            raise PrintError(
                f"unknown option '{short_arg(arg)}'"
            )
        else:
            if len(arg) > MAX_ARG_CHARS:
                raise PrintError("argument is too long")
            if panel_spec._has_control(arg):
                raise PrintError("argument contains control characters")
            paths.append(arg)
        index += 1
    if rules_only:
        if paths or sheet_arg is not None:
            raise PrintError("--rules-only takes no page image, folder or --sheet")
        return {"rules_only": True}
    if len(paths) != 1:
        if not paths:
            raise PrintError("give one page image or one folder of page images")
        raise PrintError("give one page image or one folder, not several")
    return {"path": paths[0], "sheet": sheet_arg}


def helper_timeout(env=None):
    source = os.environ if env is None else env
    raw = source.get(HELPER_TIMEOUT_ENV, "").strip()
    if not raw:
        return float(HELPER_TIMEOUT)
    try:
        value = float(raw)
    except ValueError:
        raise PrintError(
            f"{HELPER_TIMEOUT_ENV}: must be a positive number of seconds"
        ) from None
    if not (0 < value <= 3600):
        raise PrintError(
            f"{HELPER_TIMEOUT_ENV}: must be a positive number of seconds"
        )
    return value


_INPROCESS_SEQUENCE = itertools.count()


def _run_helper_module(root, script_name, argv, key, timeout=None):
    """Run one helper script in this process under a real time limit."""
    script = SCRIPT_DIR / script_name
    if not script.is_file():
        return None, None
    scripts_dir = SCRIPT_DIR.resolve()
    names = {path.stem for path in scripts_dir.glob("*.py")}
    for name in list(sys.modules):
        if name not in names:
            continue
        cached = sys.modules.get(name)
        filename = getattr(cached, "__file__", None)
        if not filename:
            continue
        try:
            parent = Path(filename).resolve().parent
        except (OSError, RuntimeError):
            continue
        if parent != scripts_dir:
            del sys.modules[name]
    if timeout is None:
        timeout = helper_timeout()
    message = f"Error: scripts/{script_name} timed out after {timeout:g} seconds"
    module_key = f"_print_check_{key}_{next(_INPROCESS_SEQUENCE)}"
    out = io.StringIO()
    err = io.StringIO()
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_dont_write = sys.dont_write_bytecode
    limit = None
    code = 0
    try:
        os.chdir(root)
        sys.argv = [str(script), *argv]
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        sys.dont_write_bytecode = True
        try:
            with time_limit(timeout, message) as limit:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    try:
                        spec = importlib.util.spec_from_file_location(
                            module_key, script
                        )
                        module = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(module)
                    except Exception as exc:
                        err.write(f"{exc.__class__.__name__}: {exc}\n")
                        code = 1
                    else:
                        try:
                            result = module.main()
                        except SystemExit as exc:
                            value = exc.code
                            if value is None:
                                code = 0
                            elif isinstance(value, int):
                                code = value
                            else:
                                err.write(f"{value}\n")
                                code = 1
                        except Exception as exc:
                            err.write(f"{exc.__class__.__name__}: {exc}\n")
                            code = 1
                        else:
                            if result is None:
                                code = 0
                            elif isinstance(result, bool):
                                code = 0 if result else 1
                            elif isinstance(result, int):
                                code = result
                            else:
                                code = 0 if result else 1
        except TimeoutUnavailable as exc:
            return 1, [
                f"Error: scripts/{script_name} could not enforce time limit: {exc}"
            ]
    finally:
        sys.argv = old_argv
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_dont_write
        os.chdir(old_cwd)
    if limit is not None and limit.expired:
        return 1, [message]
    combined = out.getvalue()
    if err.getvalue():
        combined += "\n" + err.getvalue()
    lines = [line.strip() for line in combined.splitlines() if line.strip()]
    return code, lines


def page_proof_check_lines(root):
    """Run the page proof check and return (ok, output_lines)."""
    code, lines = _run_helper_module(
        root, "page_proof_check.py", [], "page_proof_check"
    )
    if code is None:
        return False, ["Error: scripts/page_proof_check.py is missing"]
    if code == 0:
        ok_lines = [line for line in lines if line.startswith("ok (")]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: page proof check failed: {lines[-1]}"]
    return False, ["Error: page proof check failed"]


def proof_sheet_lines(root):
    """Run the proof sheet and return (ok, output_lines)."""
    build_dir = Path(root) / "build"
    if build_dir.exists() and not build_dir.is_dir():
        return True, []
    code, lines = _run_helper_module(
        root, "proof_sheet.py", ["--issue", "01"], "proof_sheet"
    )
    if code is None:
        return False, ["Error: scripts/proof_sheet.py is missing"]
    if code == 0:
        ok_lines = [
            line for line in lines if line.startswith("ok (") and "pages not ready" in line
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: proof sheet failed: {lines[-1]}"]
    return False, ["Error: proof sheet failed"]


def spread_check_lines(root):
    """Run the spread check and return (ok, output_lines)."""
    code, lines = _run_helper_module(
        root, "spread_check.py", [], "spread_check"
    )
    if code is None:
        return False, ["Error: scripts/spread_check.py is missing"]
    if code == 0:
        ok_lines = [
            line
            for line in lines
            if line.startswith("ok (") and "filler pages" in line
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: spread check failed: {lines[-1]}"]
    return False, ["Error: spread check failed"]


def body_check_lines(root):
    """Run the body and pose check and return (ok, output_lines)."""
    code, lines = _run_helper_module(
        root, "body_check.py", [], "body_check"
    )
    if code is None:
        return False, ["Error: scripts/body_check.py is missing"]
    if code == 0:
        ok_lines = [
            line
            for line in lines
            if line.startswith("ok (") and line.endswith("figures)")
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: body check failed: {lines[-1]}"]
    return False, ["Error: body check failed"]


def cinematic_check_lines(root):
    """Run the cinematic check and return (ok, output_lines)."""
    code, lines = _run_helper_module(
        root, "cinematic_check.py", [], "cinematic_check"
    )
    if code is None:
        return False, ["Error: scripts/cinematic_check.py is missing"]
    if code == 0:
        ok_lines = [
            line
            for line in lines
            if line.startswith("ok (") and line.endswith("0 problems)")
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: cinematic check failed: {lines[-1]}"]
    return False, ["Error: cinematic check failed"]


def scene_engine_lines(root):
    """Run the scene engine and return (ok, output_lines)."""
    code, lines = _run_helper_module(
        root, "scene_engine.py", [], "scene_engine"
    )
    if code is None:
        return False, ["Error: scripts/scene_engine.py is missing"]
    if code == 0:
        ok_lines = [
            line
            for line in lines
            if line.startswith("ok (") and line.endswith("briefs)")
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: scene engine failed: {lines[-1]}"]
    return False, ["Error: scene engine failed"]


def build_pdf_lines(root):
    """Run the PDF build and return (ok, output_lines)."""
    code, lines = _run_helper_module(root, "build_pdf.py", [], "build_pdf")
    if code is None:
        return False, ["Error: scripts/build_pdf.py is missing"]
    if code == 0:
        ok_lines = [
            line
            for line in lines
            if line.startswith("ok (") and line.endswith("pages written)")
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: PDF build failed: {lines[-1]}"]
    return False, ["Error: PDF build failed"]


def pdf_check_lines(root):
    """Run the PDF check and return (ok, output_lines)."""
    code, lines = _run_helper_module(root, "pdf_check.py", [], "pdf_check")
    if code is None:
        return False, ["Error: scripts/pdf_check.py is missing"]
    if code == 0:
        ok_lines = [
            line for line in lines if line.startswith("ok (") and line.endswith("0 problems)")
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: PDF check failed: {lines[-1]}"]
    return False, ["Error: PDF check failed"]


def _run_handoff_module(root, script_name, module_name, noun, timeout=None):
    """Run one handoff helper in this process under a real time limit."""
    script = SCRIPT_DIR / script_name
    if not script.is_file():
        return False, [f"Error: scripts/{script_name} is missing"], None
    if timeout is None:
        timeout = helper_timeout()
    message = f"Error: {noun} timed out after {timeout:g} seconds"
    module_key = f"_print_check_{module_name}_{id(root)}"
    out = io.StringIO()
    err = io.StringIO()
    old = os.getcwd()
    limit = None
    code = 0
    try:
        os.chdir(root)
        try:
            with time_limit(timeout, message) as limit:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    try:
                        spec = importlib.util.spec_from_file_location(
                            module_key, script
                        )
                        module = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(module)
                        value = module.main([])
                    except SystemExit as exc:
                        value = exc.code
                        if value is None:
                            code = 0
                        elif isinstance(value, int):
                            code = value
                        else:
                            code = 1
                    except Exception as exc:
                        return False, [
                            f"Error: {noun} could not run: {exc.__class__.__name__}"
                        ], None
                    else:
                        if value is None:
                            code = 0
                        elif isinstance(value, bool):
                            code = 0 if value else 1
                        elif isinstance(value, int):
                            code = value
                        else:
                            code = 0 if value else 1
        except TimeoutUnavailable as exc:
            return False, [
                f"Error: {noun} could not enforce time limit: {exc}"
            ], None
    finally:
        os.chdir(old)
    if limit is not None and limit.expired:
        return False, [message], 124
    lines = [
        line.strip()
        for line in ((out.getvalue() or "") + "\n" + (err.getvalue() or "")).splitlines()
        if line.strip()
    ]
    return code == 0, lines, code


def handoff_build_lines(root):
    """Run the handoff build and return (ok, output_lines)."""
    ok, lines, code = _run_handoff_module(
        root, "print_handoff.py", "print_handoff", "handoff build"
    )
    if code is None:
        return False, lines
    if ok:
        ok_lines = [
            line
            for line in lines
            if line.startswith("ok (") and line.endswith("folders written)")
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: handoff build failed: {lines[-1]}"]
    return False, ["Error: handoff build failed"]


def handoff_check_lines(root):
    """Run the handoff check and return (ok, output_lines)."""
    ok, lines, code = _run_handoff_module(
        root, "handoff_check.py", "handoff_check", "handoff check"
    )
    if code is None:
        return False, lines
    if ok:
        ok_lines = [
            line
            for line in lines
            if line.startswith("ok (") and line.endswith("0 problems)")
        ]
        return True, ok_lines[-1:]
    errors = [line for line in lines if line.startswith("Error:")]
    if errors:
        return False, errors[:1]
    if lines:
        return False, [f"Error: handoff check failed: {lines[-1]}"]
    return False, ["Error: handoff check failed"]


def print_usage():
    print(
        "Usage: python scripts/print_check.py <page-image-or-folder>\n"
        "       python scripts/print_check.py --sheet <issue> "
        "<page-image-or-folder>\n"
        "       python scripts/print_check.py --rules-only\n"
        "\n"
        "Check page images for print using spec/print_rules.json and "
        "spec/panel_rules.json.\n"
        "  --sheet <issue>  also compare page count with "
        "build/spec/<issue>.json and check panel safe margins\n"
        "  --rules-only     validate the rule files only; needs no page images\n"
    )


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        if args.get("help"):
            print_usage()
            return 0
        helper_timeout()
        root = Path(".")
        panel_rules = load_panel_rules(root)
        print_rules = load_print_rules(root)
        if args.get("rules_only"):
            proof_ok, proof_lines = page_proof_check_lines(root)
            if not proof_ok:
                for line in proof_lines:
                    print(line)
                return 1
            for line in proof_lines:
                print(line)
            sheet_ok, sheet_lines = proof_sheet_lines(root)
            if not sheet_ok:
                for line in sheet_lines:
                    print(line)
                return 1
            for line in sheet_lines:
                print(line)
            spread_ok, spread_lines = spread_check_lines(root)
            if not spread_ok:
                for line in spread_lines:
                    print(line)
                return 1
            for line in spread_lines:
                print(line)
            helper_checks = (
                (body_check_lines, "body check"),
                (cinematic_check_lines, "cinematic check"),
                (scene_engine_lines, "scene engine"),
            )
            for helper, _label in helper_checks:
                ok, helper_lines = helper(root)
                if not ok:
                    for line in helper_lines:
                        print(line)
                    return 1
                for line in helper_lines:
                    print(line)
            build_ok, build_lines = build_pdf_lines(root)
            if not build_ok:
                for line in build_lines:
                    print(line)
                return 1
            for line in build_lines:
                print(line)
            pdf_ok, pdf_lines = pdf_check_lines(root)
            if not pdf_ok:
                for line in pdf_lines:
                    print(line)
                return 1
            for line in pdf_lines:
                print(line)
            handoff_ok, handoff_lines = handoff_build_lines(root)
            if not handoff_ok:
                for line in handoff_lines:
                    print(line)
                return 1
            for line in handoff_lines:
                print(line)
            handoff_check_ok, handoff_check_output = handoff_check_lines(root)
            if not handoff_check_ok:
                for line in handoff_check_output:
                    print(line)
                return 1
            for line in handoff_check_output:
                print(line)
            print("OK: print rules passed (no page images checked)")
            return 0

        sheet_label = None
        sheet_data = None
        if args.get("sheet") is not None:
            sheet_label, sheet_data = load_sheet(root, args["sheet"])
        rel = resolve_input(root, args["path"])
        page_paths = collect_pages(root, rel)
        sheet_pages = (
            sheet_data.get("pages", []) if sheet_data is not None else []
        )

        refusals = []
        warnings = []
        for page_index, path in enumerate(page_paths):
            pretty = shown(path)
            try:
                image = read_image(root, path)
            except lfs_check.LfsPointerError as exc:
                refusals.append(str(exc))
                continue
            except ImageError as exc:
                refusals.append(f"{pretty}: {exc}")
                continue
            refusal = geometry_refusal(image, print_rules)
            if refusal:
                refusals.append(f"{pretty}: {refusal}")
                continue
            for message in image_warnings(image, print_rules):
                warnings.append(f"{pretty}: {message}")
            if (
                sheet_data is not None
                and page_index < len(sheet_pages)
            ):
                margin_message = panel_margin_warning(
                    page_index + 1,
                    sheet_pages[page_index],
                    panel_rules,
                )
                if margin_message:
                    warnings.append(f"{pretty}: {margin_message}")

        if refusals:
            for message in refusals:
                print_error(message)
            return 1

        for message in warnings:
            print_warning(message)
        if sheet_data is not None:
            image_count = len(page_paths)
            sheet_count = len(sheet_pages)
            print(
                f"Page count: {image_count} page image(s); sheet "
                f"{sheet_label}: {sheet_count} page(s)"
            )
            if image_count != sheet_count:
                print_warning(
                    f"page count differs: {image_count} page image(s); "
                    f"sheet {sheet_label} says {sheet_count} page(s)"
                )
        proof_ok, proof_lines = page_proof_check_lines(root)
        if not proof_ok:
            for line in proof_lines:
                print(line)
            return 1
        for line in proof_lines:
            print(line)
        sheet_ok, sheet_lines = proof_sheet_lines(root)
        if not sheet_ok:
            for line in sheet_lines:
                print(line)
            return 1
        for line in sheet_lines:
            print(line)
        spread_ok, spread_lines = spread_check_lines(root)
        if not spread_ok:
            for line in spread_lines:
                print(line)
            return 1
        for line in spread_lines:
            print(line)
        print(f"OK: print check passed for {len(page_paths)} page image(s)")
        return 0
    except PrintError as exc:
        text = str(exc)
        for line in text.splitlines() or [""]:
            print_error(line)
        return 1


if __name__ == "__main__":
    sys.exit(main())
