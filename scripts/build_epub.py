#!/usr/bin/env python3
"""Build one self-contained EPUB of the book at build/unacceptable.epub.

Usage:
  python scripts/build_epub.py

The EPUB reads the same issue, page and panel list as the reader, in the same
order. It contains a cover, every scripted page, the page and issue breaks, the
end page and the panel images inside the zip. The book title and language come
from README.md. The zip is repeatable: fixed entry order, timestamps and
permissions. It refuses bad input with one plain Error line and writes no file.
"""
import base64
import hashlib
import html
import io
import re
import shutil
import stat
import struct
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_reader  # noqa: E402
from panel_spec import has_symlink_component, is_within  # noqa: E402

OUTPUT_REL = Path("build") / "unacceptable.epub"
MAX_OUTPUT_BYTES = 40_000_000
MAX_README_BYTES = 1_000_000
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
MODIFIED_TIME = "1980-01-01T00:00:00Z"
LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
DATA_URL_RE = re.compile(
    r"^data:(image/(?:png|jpeg));base64,([A-Za-z0-9+/=]+)$"
)
CAPTION_RE = re.compile(r"^\s*-\s*Caption\b", re.I)
XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"

CSS = """html, body { margin: 0; padding: 0; }
body { font-family: serif; line-height: 1.5; color: #14130f; background: #fffdf7; }
.cover, .end { padding: 2em 1em; text-align: center; }
.issue-break { padding: 1.5em 1em; text-align: center; }
.page { padding: 1em; }
.page-mark { display: block; height: 0; }
.panel { margin: 0 0 1.5em; }
figure { margin: 0 0 0.5em; }
img { max-width: 100%; height: auto; }
.page-note, .caption, .lettering { color: #3c362c; }
.lettering { border-left: 3px solid #8a8172; padding-left: 0.65em; }
""".strip()


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def argument_problem(raw):
    if len(raw) > 4096:
        return "argument is too long"
    if any(ord(char) < 32 or ord(char) == 127 for char in raw):
        return "argument contains control characters"
    return None


def esc(value):
    return html.escape(str(value), quote=True)


def read_book_source(root):
    """Return the book title and language from the book's README.md."""
    rel = Path("README.md")
    shown = rel.as_posix()
    if has_symlink_component(root, rel):
        fail(f"{shown}: path is a symlink; refusing to read outside the repo")
    if not is_within(root, rel):
        fail(f"{shown}: path is outside the repository")
    path = root / rel
    if not path.exists():
        fail(f"{shown} is not found (book title is missing)")
    if not path.is_file():
        fail(f"{shown}: not a regular file")
    try:
        info = path.stat()
        if (info.st_mode & 0o444) == 0:
            fail(f"{shown}: cannot read: permission denied")
        if info.st_size == 0:
            fail(f"{shown}: file is empty")
        if info.st_size > MAX_README_BYTES:
            fail(f"{shown}: file is too large ({info.st_size} bytes)")
        data = path.read_bytes()
    except OSError as exc:
        fail(f"{shown}: cannot read: {exc.strerror or 'cannot read'}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        fail(f"{shown}: not valid UTF-8")
    line_no, reason = build_reader.first_text_problem(text)
    if reason:
        fail(f"{shown}: line {line_no}: {reason}")
    title = None
    language = None
    for line in text.splitlines():
        if title is None:
            match = re.match(r"^#\s+(.*\S)\s*$", line)
            if match:
                title = match.group(1).strip()
        if language is None:
            match = re.match(r"^Language:\s*(\S+)\s*$", line, re.I)
            if match:
                language = match.group(1)
    if not title:
        fail("README.md: book title is missing")
    if not language:
        fail("README.md: book language is missing")
    if not LANGUAGE_RE.fullmatch(language):
        fail("README.md: book language is not valid")
    if any(ord(char) < 32 or ord(char) == 127 for char in title):
        fail("README.md: book title contains control characters")
    return title, language


def decode_image(panel):
    match = DATA_URL_RE.fullmatch(panel.get("image", ""))
    if not match:
        fail("panel image data is not a valid embedded image")
    mime = match.group(1)
    try:
        data = base64.b64decode(match.group(2), validate=True)
    except (ValueError, base64.binascii.Error):
        fail("panel image data is not valid base64")
    suffix = ".png" if mime == "image/png" else ".jpg"
    return mime, suffix, data


def xhtml_head(title, language):
    return [
        '<?xml version="1.0" encoding="utf-8"?>',
        "<!DOCTYPE html>",
        (
            f'<html xmlns="{XHTML_NS}" xmlns:epub="{EPUB_NS}" '
            f'xml:lang="{language}" lang="{language}">'
        ),
        "<head>",
        '<meta charset="utf-8" />',
        f"<title>{esc(title)}</title>",
        '<link rel="stylesheet" type="text/css" href="book.css" />',
        "</head>",
    ]


def render_cover(book_title, language, page_count):
    out = xhtml_head(book_title, language)
    out.extend(
        [
            "<body>",
            '<section class="cover" id="cover">',
            '<p class="label">Cover</p>',
            f"<h1>{esc(book_title)}</h1>",
        ]
    )
    if page_count == 0:
        out.append('<p class="note">No pages yet.</p>')
    out.extend(["</section>", "</body>", "</html>", ""])
    return "\n".join(out)


def render_end(book_title, language):
    out = xhtml_head(f"End - {book_title}", language)
    out.extend(
        [
            "<body>",
            '<section class="end" id="end">',
            "<h1>End</h1>",
            "</section>",
            "</body>",
            "</html>",
            "",
        ]
    )
    return "\n".join(out)


def render_page(issue, issue_number, page, first_in_issue, language, images):
    number = page["reader_number"]
    issue_title = issue.get("title") or f"Issue {issue_number}"
    doc_title = f"Page {number} - {issue_title}" if issue.get("title") else f"Page {number}"
    out = xhtml_head(doc_title, language)
    out.extend(["<body>", '<div class="book">'])
    if first_in_issue:
        out.extend(
            [
                '<section class="issue-break" epub:type="part">',
                f"<h1>{esc(issue_title)}</h1>",
                "</section>",
            ]
        )
    out.extend(
        [
            f'<section class="page" id="page-{number}">',
            (
                f'<span class="page-mark" id="page-mark-{number}" '
                f'epub:type="pagebreak" role="doc-pagebreak" '
                f'title="Page {number}"></span>'
            ),
            f"<h2>Page {number}</h2>",
        ]
    )
    for note in page["notes"]:
        out.append(f'<p class="page-note">{esc(note)}</p>')
    for panel in page["panels"]:
        out.append('<article class="panel">')
        if panel.get("image"):
            mime, suffix, _data = decode_image(panel)
            image_number = panel["epub_index"]
            image_name = f"images/panel-{image_number:03d}{suffix}"
            images[image_number] = (mime, image_name, _data)
            out.append("<figure>")
            out.append(
                f'<img src="{image_name}" '
                f'alt="Page {number} Panel {panel["number"]} art" />'
            )
            out.append("</figure>")
        else:
            out.append(
                '<p class="page-note">Panel art missing: '
                'draft issue, image not drawn yet.</p>'
            )
        if panel["lines"]:
            out.append('<div class="panel-text">')
            for line in panel["lines"]:
                if CAPTION_RE.match(line):
                    out.append(f'<p class="caption">{esc(line)}</p>')
                else:
                    out.append(f"<p>{esc(line)}</p>")
            out.append("</div>")
        if panel.get("lettering"):
            out.append('<div class="lettering">')
            for line in panel["lettering"].splitlines():
                out.append(f"<p>{esc(line)}</p>")
            out.append("</div>")
        out.append("</article>")
    out.extend(["</section>", "</div>", "</body>", "</html>", ""])
    return "\n".join(out)


def render_nav(book_title, language, issues):
    out = xhtml_head(f"Contents - {book_title}", language)
    out.extend(
        [
            "<body>",
            '<nav epub:type="toc" id="toc">',
            "<h1>Contents</h1>",
            "<ol>",
            '<li><a href="cover.xhtml">Cover</a></li>',
        ]
    )
    for issue_number, issue in enumerate(issues, start=1):
        if not issue["pages"]:
            continue
        issue_title = issue.get("title") or f"Issue {issue_number}"
        out.append(f"<li><span>{esc(issue_title)}</span><ol>")
        for page in issue["pages"]:
            number = page["reader_number"]
            label = f"Page {number}"
            if issue.get("title"):
                label += f" - {issue['title']}"
            out.append(
                f'<li><a href="page-{number:03d}.xhtml">{esc(label)}</a></li>'
            )
        out.append("</ol></li>")
    out.extend(
        [
            '<li><a href="end.xhtml">End</a></li>',
            "</ol>",
            "</nav>",
            "</body>",
            "</html>",
            "",
        ]
    )
    return "\n".join(out)


def render_opf(book_title, language, book_id, page_count, images):
    out = [
        '<?xml version="1.0" encoding="utf-8"?>',
        (
            f'<package xmlns="{OPF_NS}" version="3.0" '
            f'unique-identifier="book-id" xml:lang="{language}">'
        ),
        f'<metadata xmlns:dc="{DC_NS}">',
        f'<dc:identifier id="book-id">{esc(book_id)}</dc:identifier>',
        f"<dc:title>{esc(book_title)}</dc:title>",
        f"<dc:language>{esc(language)}</dc:language>",
        f'<meta property="dcterms:modified">{MODIFIED_TIME}</meta>',
        "</metadata>",
        "<manifest>",
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />',
        '<item id="css" href="book.css" media-type="text/css" />',
        '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml" />',
        '<item id="end" href="end.xhtml" media-type="application/xhtml+xml" />',
    ]
    for number in range(1, page_count + 1):
        out.append(
            f'<item id="page-{number:03d}" href="page-{number:03d}.xhtml" '
            'media-type="application/xhtml+xml" />'
        )
    for index in sorted(images):
        mime, image_name, _data = images[index]
        out.append(
            f'<item id="image-{index:03d}" href="{image_name}" '
            f'media-type="{mime}" />'
        )
    out.extend(["</manifest>", "<spine>"])
    out.append('<itemref idref="cover" />')
    for number in range(1, page_count + 1):
        out.append(f'<itemref idref="page-{number:03d}" />')
    out.append('<itemref idref="end" />')
    out.extend(["</spine>", "</package>", ""])
    return "\n".join(out)


def render_container():
    return "\n".join(
        [
            '<?xml version="1.0" encoding="utf-8"?>',
            f'<container version="1.0" xmlns="{CONTAINER_NS}">',
            "<rootfiles>",
            (
                '<rootfile full-path="OEBPS/content.opf" '
                'media-type="application/oebps-package+xml" />'
            ),
            "</rootfiles>",
            "</container>",
            "",
        ]
    )


def zip_epub(entries):
    buffer = io.BytesIO()
    order = ["mimetype"] + sorted(
        name for name in entries if name != "mimetype"
    )
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in order:
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = (
                zipfile.ZIP_STORED
                if name == "mimetype"
                else zipfile.ZIP_DEFLATED
            )
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.internal_attr = 0
            info.flag_bits = 0
            archive.writestr(
                info,
                entries[name],
                compress_type=info.compress_type,
                compresslevel=None if name == "mimetype" else 6,
            )
    return buffer.getvalue()


def validate_epub_entries(entries):
    """Return a plain problem for any broken generated XHTML or XML, or None."""
    for name in sorted(entries):
        if not name.endswith((".xhtml", ".opf", ".xml")):
            continue
        try:
            text = entries[name].decode("utf-8")
        except UnicodeDecodeError:
            return f"{name}: not valid UTF-8"
        line_no, reason = build_reader.first_text_problem(text, check_lines=False)
        if reason:
            return f"{name}: line {line_no}: {reason}"
        try:
            ET.fromstring(text)
        except ET.ParseError as exc:
            return f"{name}: not valid XML: {exc.msg}"
    return None


def build_entries(root):
    book_title, language = read_book_source(root)
    issues = build_reader.collect_issues(root)
    page_count = sum(len(issue["pages"]) for issue in issues)
    images = {}
    entries = {}
    entries["OEBPS/book.css"] = CSS.encode("utf-8")
    entries["OEBPS/cover.xhtml"] = render_cover(
        book_title, language, page_count
    ).encode("utf-8")
    entries["OEBPS/end.xhtml"] = render_end(book_title, language).encode("utf-8")
    image_counter = 0
    for issue_number, issue in enumerate(issues, start=1):
        for page_index, page in enumerate(issue["pages"]):
            number = page["reader_number"]
            first_in_issue = page_index == 0
            for panel in page["panels"]:
                image_counter += 1
                panel["epub_index"] = image_counter
            text = render_page(
                issue,
                issue_number,
                page,
                first_in_issue,
                language,
                images,
            )
            entries[f"OEBPS/page-{number:03d}.xhtml"] = text.encode("utf-8")
    for index in sorted(images):
        mime, image_name, data = images[index]
        entries[f"OEBPS/{image_name}"] = data
    entries["OEBPS/nav.xhtml"] = render_nav(
        book_title, language, issues
    ).encode("utf-8")
    seed = hashlib.sha256()
    seed.update(book_title.encode("utf-8"))
    seed.update(b"\0")
    seed.update(language.encode("utf-8"))
    for name in sorted(entries):
        seed.update(b"\0")
        seed.update(name.encode("ascii"))
        seed.update(b"\0")
        seed.update(entries[name])
    book_id = "urn:uuid:" + str(
        uuid.uuid5(uuid.NAMESPACE_URL, seed.hexdigest())
    )
    entries["OEBPS/content.opf"] = render_opf(
        book_title, language, book_id, page_count, images
    ).encode("utf-8")
    entries["META-INF/container.xml"] = render_container().encode("utf-8")
    entries["mimetype"] = b"application/epub+zip"
    return entries, page_count, len(images)


def shrink_png(data):
    """Halve a well-formed 8-bit PNG, or return None to keep it as is."""
    signature = b"\x89PNG\r\n\x1a\n"
    if len(data) < 8 or data[:8] != signature:
        return None
    pos = 8
    ihdr = None
    idat = bytearray()
    ended = False
    while pos < len(data):
        if pos + 12 > len(data):
            return None
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(data):
            return None
        chunk = data[pos + 8 : pos + 8 + length]
        stored = struct.unpack(">I", data[pos + 8 + length : end])[0]
        if zlib.crc32(kind + chunk) & 0xFFFFFFFF != stored:
            return None
        if kind == b"IHDR":
            if ihdr is not None or length != 13:
                return None
            ihdr = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"IDAT":
            idat.extend(chunk)
        elif kind == b"IEND":
            if length != 0:
                return None
            ended = True
            pos = end
            break
        pos = end
    if not ended or pos != len(data) or ihdr is None or not idat:
        return None
    width, height, depth, colour, comp, filt, interlace = ihdr
    if (
        depth != 8
        or colour not in (0, 2, 4, 6)
        or comp != 0
        or filt != 0
        or interlace != 0
        or width < 2
        or height < 2
    ):
        return None
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[colour]
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error:
        return None
    stride = width * channels
    if len(raw) != height * (stride + 1):
        return None
    rows = []
    prev = bytearray(stride)
    offset = 0
    for _ in range(height):
        kind = raw[offset]
        offset += 1
        scan = bytearray(raw[offset : offset + stride])
        offset += stride
        if kind == 1:
            for i in range(channels, stride):
                scan[i] = (scan[i] + scan[i - channels]) & 255
        elif kind == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = scan[i - channels] if i >= channels else 0
                scan[i] = (scan[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                left = scan[i - channels] if i >= channels else 0
                up = prev[i]
                corner = prev[i - channels] if i >= channels else 0
                p = left + up - corner
                pa = abs(p - left)
                pb = abs(p - up)
                pc = abs(p - corner)
                if pa <= pb and pa <= pc:
                    predictor = left
                elif pb <= pc:
                    predictor = up
                else:
                    predictor = corner
                scan[i] = (scan[i] + predictor) & 255
        elif kind != 0:
            return None
        rows.append(scan)
        prev = scan
    new_width = width // 2
    new_height = height // 2
    out_rows = []
    for y in range(new_height):
        top = rows[y * 2]
        bottom = rows[y * 2 + 1]
        row = bytearray(new_width * channels)
        for x in range(new_width):
            base = x * 2 * channels
            for channel in range(channels):
                total = (
                    top[base + channel]
                    + top[base + channels + channel]
                    + bottom[base + channel]
                    + bottom[base + channels + channel]
                )
                row[x * channels + channel] = (total + 2) // 4
        out_rows.append(b"\x00" + bytes(row))

    def chunk(kind, payload):
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", crc)
        )

    return (
        signature
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", new_width, new_height, 8, colour, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(b"".join(out_rows), 9))
        + chunk(b"IEND", b"")
    )


def shrink_png_fast(data):
    """Use ffmpeg for a fast halving when it is available."""
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    try:
        result = subprocess.run(
            [
                exe,
                "-v",
                "error",
                "-i",
                "pipe:0",
                "-vf",
                "scale=trunc(iw/2):trunc(ih/2)",
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "pipe:1",
            ],
            input=data,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    smaller = result.stdout
    if not smaller.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return smaller if len(smaller) < len(data) else None


def shrink_image_entries(entries):
    """Shrink clean PNG panel entries to keep the EPUB under the size cap."""
    changed = False
    for name in sorted(entries):
        if not (name.startswith("OEBPS/images/") and name.endswith(".png")):
            continue
        data = entries[name]
        if len(data) > 5_000_000:
            continue
        smaller = shrink_png_fast(data)
        if smaller is None:
            smaller = shrink_png(data)
        if smaller is not None and len(smaller) < len(data):
            entries[name] = smaller
            changed = True
    return changed


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            fail(problem)
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/build_epub.py")
        return 0
    if argv:
        print(f"Error: unexpected argument '{argv[0][:80]}'")
        sys.exit(1)

    root = Path(".")
    entries, page_count, image_count = build_entries(root)
    problem = validate_epub_entries(entries)
    if problem:
        fail(f"build/unacceptable.epub is not valid XHTML or XML: {problem}")
    data = zip_epub(entries)
    attempts = 0
    while len(data) > MAX_OUTPUT_BYTES and attempts < 4:
        if not shrink_image_entries(entries):
            break
        data = zip_epub(entries)
        attempts += 1
    if len(data) > MAX_OUTPUT_BYTES:
        fail(
            f"build/unacceptable.epub would pass 40 MB "
            f"({len(data)} bytes)"
        )
    build_dir = root / "build"
    if build_dir.is_symlink() or has_symlink_component(root, build_dir):
        fail("cannot create build/ folder: build/ is a symlink")
    if build_dir.exists() and not build_dir.is_dir():
        fail("cannot create build/ folder: build is not a folder")
    try:
        build_reader.write_output(root, OUTPUT_REL, data)
    except OSError as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        fail(f"cannot write build/unacceptable.epub: {reason or 'cannot write'}")
    pages_word = "page" if page_count == 1 else "pages"
    images_word = "image" if image_count == 1 else "images"
    print(
        f"Built build/unacceptable.epub: {page_count} {pages_word}, "
        f"{image_count} {images_word}, {len(data)} bytes"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
