#!/usr/bin/env python3
"""Build one print PDF per issue from finished page images.

Usage:
  python scripts/build_pdf.py
  python scripts/build_pdf.py --issue issue-01
  python scripts/build_pdf.py --help

The build reads page order and count from script/issue-NN/script.md through the
shared page plan and spread check, and reads page numbers, bleed, trim and pixels
per inch from spec/print_rules.json. Page images are read from pages/<issue>/ in
print order as page-NN.png or page-NN.jpg. Each PDF page is the full page size
with bleed; the trim box sits inside the bleed. Output goes to
build/pdf/<issue>.pdf. A clean run prints one line such as
`ok (1 issues, 4 pages written)`. An empty repo prints
`ok (0 issues, 0 pages written)`. No new numbers are added here.
"""
import os
import re
import stat
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import page_plan_check  # noqa: E402
import panel_spec  # noqa: E402
import print_check  # noqa: E402
import spread_check  # noqa: E402

PDF_POINTS_PER_INCH = 72.0
PDF_PAGE_EXTENSIONS = (".png", ".jpg", ".jpeg")
ISSUE_RE = re.compile(r"^(?:issue-)?([0-9]+)$")
MAX_ARG_CHARS = 4096
MAX_PDF_BYTES = 256 * 1024 * 1024


class PdfBuildError(Exception):
    """One plain refusal line."""


def format_byte_cap(value):
    value = int(value)
    if value >= 1024 * 1024 and value % (1024 * 1024) == 0:
        return f"{value // (1024 * 1024)} MB"
    if value >= 1024 and value % 1024 == 0:
        return f"{value // 1024} KB"
    return f"{value} bytes"


def short_arg(raw, limit=80):
    text = print_check.clean_text(raw)
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def normalize_issue(raw):
    text = str(raw)
    if len(text) > MAX_ARG_CHARS:
        raise PdfBuildError("argument is too long")
    if not text.strip():
        raise PdfBuildError("--issue needs an issue name")
    if (
        text.startswith("-")
        or "/" in text
        or "\\" in text
        or ".." in text
        or Path(text).is_absolute()
    ):
        shown = Path(text).name if Path(text).is_absolute() else text
        raise PdfBuildError(
            f"{short_arg(shown)}: path is outside the repository"
        )
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise PdfBuildError("argument contains control characters")
    match = ISSUE_RE.fullmatch(text)
    if match:
        number = int(match.group(1))
        if number < 1:
            raise PdfBuildError(
                f"issue number '{short_arg(text)}' must be 1 or more"
            )
        return f"issue-{number:02d}"
    return text


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True, "issue": None}
    issue = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise PdfBuildError("--issue needs an issue name")
            index += 1
            value = argv[index]
        elif arg.startswith("--issue="):
            value = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            raise PdfBuildError(f"unknown option '{short_arg(arg)}'")
        else:
            raise PdfBuildError(f"unexpected argument '{short_arg(arg)}'")
        if issue is not None:
            raise PdfBuildError("give --issue only once")
        issue = value
        index += 1
    if issue is not None:
        issue = normalize_issue(issue)
    return {"help": False, "issue": issue}


def print_usage():
    print(
        "Usage: python scripts/build_pdf.py [--issue <name>]\n"
        "\n"
        "Build build/pdf/<issue>.pdf from pages/<issue>/ in script print\n"
        "order, using spec/print_rules.json for page size, bleed, trim and\n"
        "pixels per inch. With no --issue, build every scripted issue that\n"
        "has a pages folder; an empty repo prints\n"
        "ok (0 issues, 0 pages written).\n"
        "  --issue <name>  build one named issue; missing pages is refused\n"
    )


def check_relative_path(root, rel, noun="path"):
    rel = Path(rel)
    if not panel_spec.is_within(root, root / rel):
        raise PdfBuildError(
            f"{rel.as_posix()}: {noun} is outside the repository"
        )
    if panel_spec.has_symlink_component(root, rel):
        raise PdfBuildError(
            f"{rel.as_posix()}: path is a symlink; refusing to read outside "
            "the repo"
        )
    return rel


def output_rel_for(issue):
    return Path("build") / "pdf" / f"{issue}.pdf"


def check_output_ready(root, rels):
    """Refuse unwritable, symlinked or non-folder output paths early."""
    if not rels:
        return
    first = rels[0].as_posix()
    build_rel = Path("build")
    if panel_spec.has_symlink_component(root, build_rel):
        raise PdfBuildError(
            f"cannot write {first}: build/: path is a symlink; refusing to "
            "write through it"
        )
    build_path = root / build_rel
    if build_path.exists() and not build_path.is_dir():
        raise PdfBuildError(
            f"cannot write {first}: parent path is not a folder"
        )
    pdf_rel = Path("build") / "pdf"
    if panel_spec.has_symlink_component(root, pdf_rel):
        raise PdfBuildError(
            f"cannot write {first}: build/pdf: path is a symlink; refusing "
            "to write through it"
        )
    pdf_path = root / pdf_rel
    if pdf_path.exists():
        if not pdf_path.is_dir():
            raise PdfBuildError(
                f"cannot write {first}: parent path is not a folder"
            )
        if (pdf_path.stat().st_mode & 0o222) == 0:
            raise PdfBuildError(
                f"cannot write {first}: folder is read-only"
            )
    elif build_path.exists() and (
        build_path.stat().st_mode & 0o222
    ) == 0:
        raise PdfBuildError(f"cannot write {first}: folder is read-only")
    for rel in rels:
        if not panel_spec.is_within(root, root / rel):
            raise PdfBuildError(
                f"cannot write {rel.as_posix()}: path is outside the "
                "repository"
            )
        if panel_spec.has_symlink_component(root, rel):
            raise PdfBuildError(
                f"cannot write {rel.as_posix()}: path is a symlink; refusing "
                "to write through it"
            )
        path = root / rel
        if path.exists():
            if not path.is_file():
                raise PdfBuildError(
                    f"cannot write {rel.as_posix()}: path is not a regular "
                    "file"
                )
            if (path.stat().st_mode & 0o222) == 0:
                raise PdfBuildError(
                    f"cannot write {rel.as_posix()}: file is read-only"
                )


def page_extensions_for(number):
    return [f"page-{number:02d}{ext}" for ext in PDF_PAGE_EXTENSIONS]


def resolve_page_image(root, issue, number):
    folder_rel = Path("pages") / issue
    found = []
    for name in page_extensions_for(number):
        rel = folder_rel / name
        if panel_spec.has_symlink_component(root, rel):
            raise PdfBuildError(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        path = root / rel
        if not path.exists():
            continue
        if not path.is_file():
            raise PdfBuildError(
                f"{rel.as_posix()}: not a regular file"
            )
        found.append(rel)
    if len(found) > 1:
        raise PdfBuildError(
            f"{found[1].as_posix()}: duplicate image for page {number} "
            f"({found[0].name} already exists)"
        )
    if found:
        return found[0]
    expected = " or ".join(
        f"page-{number:02d}{ext}" for ext in (".png", ".jpg")
    )
    raise PdfBuildError(
        f"{folder_rel.as_posix()}/: page {number} image is missing "
        f"(expected {expected})"
    )


def _png_header_size(path):
    try:
        with path.open("rb") as handle:
            head = handle.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if head[12:16] != b"IHDR":
        return None
    if struct.unpack(">I", head[8:12])[0] != 13:
        return None
    return struct.unpack(">II", head[16:24])


def _jpeg_header_size(path):
    try:
        with path.open("rb") as handle:
            if handle.read(2) != b"\xff\xd8":
                return None
            while True:
                lead = handle.read(1)
                if lead != b"\xff":
                    return None
                marker = handle.read(1)
                while marker == b"\xff":
                    marker = handle.read(1)
                if not marker:
                    return None
                code = marker[0]
                if code == 0xD9:
                    return None
                if code in (0x01, 0xD8) or 0xD0 <= code <= 0xD7:
                    continue
                length_data = handle.read(2)
                if len(length_data) < 2:
                    return None
                length = int.from_bytes(length_data, "big")
                if length < 2:
                    return None
                if code in print_check.JPEG_SOF_MARKERS:
                    payload = handle.read(length - 2)
                    if len(payload) < 5:
                        return None
                    height, width = struct.unpack(">HH", payload[1:5])
                    return width, height
                if code == 0xDA:
                    return None
                handle.seek(length - 2, os.SEEK_CUR)
    except OSError:
        return None


def check_image_limits(root, rel, print_rules):
    """Refuse a page image over the size caps before full decoding."""
    rel = Path(rel)
    path = root / rel
    try:
        info = path.stat()
    except OSError:
        return
    if not stat.S_ISREG(info.st_mode):
        return
    cap = print_rules["size_cap"]
    file_mb = cap["file_mb"]
    cap_bytes = float(file_mb) * 1024 * 1024
    if info.st_size > cap_bytes:
        raise PdfBuildError(
            f"{rel.as_posix()}: image is too large: page is above the "
            "size cap: file is "
            f"{info.st_size / (1024 * 1024):.1f} MB, cap is "
            f"{print_check.fmt_number(file_mb)} MB"
        )
    suffix = rel.suffix.lower()
    if suffix == ".png":
        dims = _png_header_size(path)
    elif suffix in (".jpg", ".jpeg"):
        dims = _jpeg_header_size(path)
    else:
        return
    if dims is None:
        return
    width, height = dims
    cap_w = int(cap["width_px"])
    cap_h = int(cap["height_px"])
    if width > cap_w or height > cap_h:
        raise PdfBuildError(
            f"{rel.as_posix()}: image is too large: page is above the "
            "size cap: image is "
            f"{width} x {height} pixels, cap is {cap_w} x {cap_h} pixels"
        )


def _pdf_number(value):
    return f"{float(value):.3f}"


def page_boxes(rules):
    page_w = (
        float(rules["page_size"]["width"]["in"]) * PDF_POINTS_PER_INCH
    )
    page_h = (
        float(rules["page_size"]["height"]["in"]) * PDF_POINTS_PER_INCH
    )
    bleed = float(rules["bleed"]["in"]) * PDF_POINTS_PER_INCH
    trim = (
        bleed,
        bleed,
        page_w - bleed,
        page_h - bleed,
    )
    return page_w, page_h, bleed, trim


def _png_raw_rows(png):
    """Yield unfiltered PNG row bytes."""
    for _y, line in print_check._unfiltered_rows(png):
        yield bytes(line)


def _alpha_converted_rows(png):
    """Return (main_rows, alpha_rows, colours) without filter bytes."""
    width = png["width"]
    colour_type = png["colour_type"]
    depth = png["depth"]
    main = []
    alpha = []
    if colour_type in (4, 6):
        gray = colour_type == 4
        for line in _png_raw_rows(png):
            rgb = bytearray()
            mask = bytearray()
            for x in range(width):
                if depth == 8:
                    if gray:
                        value = line[x * 2]
                        a = line[x * 2 + 1]
                        rgb.append(value)
                    else:
                        value = line[x * 4 : x * 4 + 3]
                        a = line[x * 4 + 3]
                        rgb.extend(value)
                else:
                    if gray:
                        value = line[x * 4]
                        a = line[x * 4 + 2]
                        rgb.append(value)
                    else:
                        value = (line[x * 8], line[x * 8 + 2], line[x * 8 + 4])
                        a = line[x * 8 + 6]
                        rgb.extend(value)
                mask.append(a)
            main.append(bytes(rgb))
            alpha.append(bytes(mask))
        return main, alpha, 1 if gray else 3
    # Indexed PNG with transparency: expand palette entries to RGB + alpha.
    palette = png.get("palette") or b""
    transparency = png.get("transparency") or b""
    for line in _png_raw_rows(png):
        rgb = bytearray()
        mask = bytearray()
        for x in range(width):
            if depth == 8:
                index = line[x]
            else:
                index = print_check._sample_bits(line, x, depth)
            offset = index * 3
            if offset + 3 <= len(palette):
                rgb.extend(palette[offset : offset + 3])
            else:
                rgb.extend(b"\x00\x00\x00")
            mask.append(transparency[index] if index < len(transparency) else 255)
        main.append(bytes(rgb))
        alpha.append(bytes(mask))
    return main, alpha, 3


def _compress_rows(rows):
    raw = b"".join(b"\x00" + row for row in rows)
    return zlib.compress(raw)


def _predictor_parms(colours, bits, width):
    return (
        "<< /Predictor 15 /Colors "
        f"{colours} /BitsPerComponent {bits} /Columns {width} >>"
    )


def image_payload(image, data):
    """Return a deterministic PDF image payload for one validated image."""
    if image["format"] == "JPEG":
        components = image["jpeg"]["components"]
        if components == 1:
            colour_space = "/DeviceGray"
        elif components == 4:
            colour_space = "/DeviceCMYK"
        else:
            colour_space = "/DeviceRGB"
        return {
            "stream": data,
            "width": image["width"],
            "height": image["height"],
            "bits": 8,
            "color_space": colour_space,
            "filter": "/DCTDecode",
            "decode_parms": None,
            "smask": None,
        }
    png = image["png"]
    width = png["width"]
    height = png["height"]
    depth = png["depth"]
    colour_type = png["colour_type"]
    channels = png["channels"]
    transparency = png.get("transparency")
    if colour_type in (4, 6) or (colour_type == 3 and transparency is not None):
        main_rows, alpha_rows, colours = _alpha_converted_rows(png)
        main_stream = _compress_rows(main_rows)
        alpha_stream = _compress_rows(alpha_rows)
        colour_space = "/DeviceGray" if colours == 1 else "/DeviceRGB"
        return {
            "stream": main_stream,
            "width": width,
            "height": height,
            "bits": 8,
            "color_space": colour_space,
            "filter": "/FlateDecode",
            "decode_parms": _predictor_parms(colours, 8, width),
            "smask": {
                "stream": alpha_stream,
                "width": width,
                "height": height,
                "bits": 8,
                "color_space": "/DeviceGray",
                "filter": "/FlateDecode",
                "decode_parms": _predictor_parms(1, 8, width),
            },
        }
    if colour_type == 3:
        palette = png.get("palette") or b""
        entries = max(1, len(palette) // 3)
        colour_space = (
            "[/Indexed /DeviceRGB "
            f"{entries - 1} <{palette.hex()}>]"
        )
        colours = 1
    elif colour_type in (0, 4):
        colour_space = "/DeviceGray"
        colours = 1
    else:
        colour_space = "/DeviceRGB"
        colours = 3
    stream = zlib.compress(png["raw"])
    return {
        "stream": stream,
        "width": width,
        "height": height,
        "bits": depth,
        "color_space": colour_space,
        "filter": "/FlateDecode",
        "decode_parms": _predictor_parms(colours, depth, width),
        "smask": None,
    }


def validate_png_filters(image, rel):
    if image["format"] != "PNG":
        return
    png = image["png"]
    raw = png["raw"]
    row_bytes = (
        png["width"] * png["channels"] * png["depth"] + 7
    ) // 8
    stride = row_bytes + 1
    for y in range(png["height"]):
        offset = y * stride
        if offset >= len(raw) or raw[offset] not in (0, 1, 2, 3, 4):
            raise PdfBuildError(
                f"{Path(rel).as_posix()}: not a readable image: PNG filter "
                "type is not valid"
            )


def image_payload_checked(rel, image, data):
    validate_png_filters(image, rel)
    try:
        return image_payload(image, data)
    except print_check.ImageError as exc:
        raise PdfBuildError(f"{Path(rel).as_posix()}: {exc}") from None
    except (zlib.error, ValueError, IndexError, struct.error):
        raise PdfBuildError(
            f"{Path(rel).as_posix()}: not a readable image: cannot encode "
            "page image"
        ) from None


def _image_dict(payload, smask_ref=None):
    parts = [
        "/Type /XObject",
        "/Subtype /Image",
        f"/Width {payload['width']}",
        f"/Height {payload['height']}",
        f"/ColorSpace {payload['color_space']}",
        f"/BitsPerComponent {payload['bits']}",
        f"/Filter {payload['filter']}",
        f"/Length {len(payload['stream'])}",
    ]
    if payload["decode_parms"]:
        parts.append(f"/DecodeParms {payload['decode_parms']}")
    if smask_ref is not None:
        parts.append(f"/SMask {smask_ref} 0 R")
    return "<< " + " ".join(parts) + " >>"


def _stream_object(dict_text, stream):
    return (
        dict_text.encode("ascii")
        + b"\nstream\n"
        + stream
        + b"\nendstream"
    )


def build_pdf_bytes(images, rules):
    """Return PDF bytes for [(page_number, payload), ...]."""
    page_w, page_h, bleed, trim = page_boxes(rules)
    width_text = _pdf_number(page_w)
    height_text = _pdf_number(page_h)
    media_box = f"[0.000 0.000 {width_text} {height_text}]"
    bleed_box = media_box
    trim_box = "[" + " ".join(
        _pdf_number(value) for value in trim
    ) + "]"
    objects = [None, b"", b""]
    page_ids = []
    for _number, payload in images:
        page_id = len(objects)
        content_id = page_id + 1
        image_id = page_id + 2
        smask = payload.get("smask")
        smask_id = page_id + 3 if smask is not None else None
        page_ids.append(page_id)
        page_dict = (
            "<< /Type /Page /Parent 2 0 R "
            f"/MediaBox {media_box} /BleedBox {bleed_box} "
            f"/CropBox {trim_box} /TrimBox {trim_box} "
            f"/Resources << /XObject << /Im0 {image_id} 0 R >> "
            "/ProcSet [/PDF /ImageC] >> "
            f"/Contents {content_id} 0 R >>"
        )
        objects.append(page_dict.encode("ascii"))
        content = (
            f"q {width_text} 0 0 {height_text} 0 0 cm /Im0 Do Q\n"
        ).encode("ascii")
        objects.append(
            _stream_object(
                f"<< /Length {len(content)} >>",
                content,
            )
        )
        image_dict = _image_dict(payload, smask_id)
        objects.append(
            _stream_object(
                image_dict,
                payload["stream"],
            )
        )
        if smask is not None:
            smask_dict = _image_dict(smask)
            objects.append(
                _stream_object(
                    smask_dict,
                    smask["stream"],
                )
            )
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    catalog = "<< /Type /Catalog /Pages 2 0 R >>"
    pages_dict = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>"
    )
    objects[1] = catalog.encode("ascii")
    objects[2] = pages_dict.encode("ascii")
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj_num in range(1, len(objects)):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        out.extend(objects[obj_num])
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objects)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def prepare_issue(root, plan, print_rules):
    issue = plan["issue"]
    source_rel = Path(plan["source"])
    page_count, _spreads, _fillers, error = spread_check.check_issue(
        root, issue, source_rel, print_rules
    )
    if error:
        message = error[len("Error: "):] if error.startswith("Error: ") else error
        raise PdfBuildError(message)
    numbers = [
        page.get("number")
        for page in plan["pages"]
        if isinstance(page.get("number"), int)
    ]
    if len(numbers) != page_count:
        raise PdfBuildError(
            f"{source_rel.as_posix()}: page plan count {len(numbers)} does "
            f"not match spread count {page_count}"
        )
    images = []
    for number in numbers:
        image_rel = resolve_page_image(root, issue, number)
        check_image_limits(root, image_rel, print_rules)
        try:
            image = print_check.read_image(root, image_rel)
        except print_check.lfs_check.LfsPointerError as exc:
            raise PdfBuildError(str(exc)) from None
        except print_check.ImageError as exc:
            raise PdfBuildError(
                f"{image_rel.as_posix()}: {exc}"
            ) from None
        warnings = print_check.image_warnings(image, print_rules)
        for warning in warnings:
            if warning.startswith("page is above the size cap"):
                raise PdfBuildError(
                    f"{image_rel.as_posix()}: image is too large: {warning}"
                )
        refusal = print_check.geometry_refusal(image, print_rules)
        if refusal:
            raise PdfBuildError(
                f"{image_rel.as_posix()}: {refusal}"
            )
        try:
            data = (root / image_rel).read_bytes()
        except OSError as exc:
            raise PdfBuildError(
                f"{image_rel.as_posix()}: cannot read: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        payload = image_payload_checked(image_rel, image, data)
        images.append((number, payload))
    pdf_bytes = build_pdf_bytes(images, print_rules)
    if len(pdf_bytes) > MAX_PDF_BYTES:
        rel = output_rel_for(issue)
        raise PdfBuildError(
            f"{rel.as_posix()}: built PDF is too large: {len(pdf_bytes)} "
            f"bytes; cap is {format_byte_cap(MAX_PDF_BYTES)}"
        )
    return pdf_bytes, len(images)


def selected_plans(root, issue):
    try:
        plans = page_plan_check.load_issue_plans(root)
    except page_plan_check.PlanError as exc:
        raise PdfBuildError(str(exc)) from None
    if issue is not None:
        pages_rel = check_relative_path(
            root, Path("pages") / issue, noun="pages folder"
        )
        pages_path = root / pages_rel
        if not pages_path.exists():
            raise PdfBuildError(f"{pages_rel.as_posix()}/: folder is missing")
        if not pages_path.is_dir():
            raise PdfBuildError(f"{pages_rel.as_posix()}: not a folder")
        if panel_spec.is_unreadable_dir(pages_path):
            raise PdfBuildError(
                f"{pages_rel.as_posix()}/: cannot read folder: permission "
                "denied"
            )
        plan = next((item for item in plans if item["issue"] == issue), None)
        if plan is None:
            raise PdfBuildError(
                f"script/{issue}/script.md is not found"
            )
        return [plan]
    selected = []
    for plan in plans:
        rel = Path("pages") / plan["issue"]
        if panel_spec.has_symlink_component(root, rel):
            raise PdfBuildError(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        path = root / rel
        if not path.exists():
            continue
        if not path.is_dir():
            raise PdfBuildError(f"{rel.as_posix()}: not a folder")
        if panel_spec.is_unreadable_dir(path):
            raise PdfBuildError(
                f"{rel.as_posix()}/: cannot read folder: permission denied"
            )
        selected.append(plan)
    return selected


def write_pdfs_atomic(root, jobs):
    """Stage every PDF in a temp file, then rename complete files."""
    created = []
    staged = []
    try:
        for rel, data in jobs:
            rel = Path(rel)
            parent = root / rel.parent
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
                        raise PdfBuildError(
                            f"cannot write {rel.as_posix()}: {reason}"
                        ) from None
                    created.append(directory)
            if panel_spec.has_symlink_component(root, rel):
                raise PdfBuildError(
                    f"cannot write {rel.as_posix()}: path is a symlink; "
                    "refusing to write through it"
                )
            target = root / rel
            mode = 0o644
            if target.exists():
                if not target.is_file():
                    raise PdfBuildError(
                        f"cannot write {rel.as_posix()}: path is not a "
                        "regular file"
                    )
                mode = stat.S_IMODE(target.stat().st_mode)
            try:
                fd, tmp_name = tempfile.mkstemp(
                    prefix=f".{rel.name}.",
                    suffix=".tmp",
                    dir=str(parent),
                )
            except OSError as exc:
                reason = exc.strerror or str(exc) or "cannot write"
                raise PdfBuildError(
                    f"cannot write {rel.as_posix()}: {reason}"
                ) from None
            staged.append((rel, tmp_name))
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(tmp_name, mode)
            except OSError as exc:
                reason = exc.strerror or str(exc) or "cannot write"
                raise PdfBuildError(
                    f"cannot write {rel.as_posix()}: {reason}"
                ) from None
        for rel, tmp_name in list(staged):
            try:
                os.replace(tmp_name, root / rel)
            except OSError as exc:
                reason = exc.strerror or str(exc) or "cannot write"
                raise PdfBuildError(
                    f"cannot write {rel.as_posix()}: {reason}"
                ) from None
            staged.remove((rel, tmp_name))
    finally:
        for _rel, tmp_name in staged:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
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
            raise PdfBuildError(str(exc)) from None
        plans = selected_plans(root, args["issue"])
        if not plans:
            print("ok (0 issues, 0 pages written)")
            return 0
        outputs = [output_rel_for(plan["issue"]) for plan in plans]
        check_output_ready(root, outputs)
        jobs = []
        for plan in plans:
            pdf_bytes, page_count = prepare_issue(
                root, plan, print_rules
            )
            jobs.append((plan["issue"], page_count, pdf_bytes))
        write_pdfs_atomic(
            root,
            [
                (output_rel_for(issue), pdf_bytes)
                for issue, _page_count, pdf_bytes in jobs
            ],
        )
        total_pages = sum(page_count for _issue, page_count, _b in jobs)
        print(f"ok ({len(jobs)} issues, {total_pages} pages written)")
        return 0
    except PdfBuildError as exc:
        text = str(exc)
        for line in text.splitlines() or [""]:
            print(f"Error: {print_check.clean_text(line)}")
        return 1
    except (OSError, ValueError) as exc:
        print(
            "Error: "
            + print_check.clean_text(
                getattr(exc, "strerror", None) or str(exc) or "build failed"
            )
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
