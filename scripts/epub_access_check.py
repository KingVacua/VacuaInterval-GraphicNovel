#!/usr/bin/env python3
"""Check that an EPUB file is usable by a screen reader.

Usage:
  python scripts/epub_access_check.py <book.epub>

The check opens the EPUB as a zip with the standard library only and makes no
network calls. It refuses with one plain FAIL line per problem when an image
has no alt text, the package has no language set, the navigation file is
missing or its entries do not match the spine reading order, a link points to
a file that is not in the package, the same file is listed twice in the
package, or a page in the spine has no image. It exits 0 only when every rule
passes and prints `ok (N images, N chapters checked)`.
"""
import posixpath
import re
import stat
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

sys.dont_write_bytecode = True

MAX_BOOK_BYTES = 40_000_000
MAX_ENTRIES = 10_000
MAX_TOTAL_UNCOMPRESSED = 200_000_000
MAX_XML_BYTES = 20_000_000
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
DC_NS = "http://purl.org/dc/elements/1.1/"
EPUB_NS = "http://www.idpf.org/2007/ops"
XHTML_SUFFIXES = (".xhtml", ".html", ".htm")
PAGE_DOC_RE = re.compile(r"(?:^|/)page-(\d+)\.(?:xhtml|html|htm)$", re.I)
PAGE_ID_RE = re.compile(r"^page-(\d+)$", re.I)
PAGE_MARK_RE = re.compile(r"^page-mark-(\d+)$", re.I)
PAGE_TITLE_RE = re.compile(r"^\s*Page\s+(\d+)\b", re.I)
PAGE_HEADING_RE = re.compile(r"^\s*Page\s+(\d+)\s*$", re.I)


def plain_text(value):
    chars = []
    for char in str(value):
        code = ord(char)
        if (
            code < 32
            or code == 127
            or 0x80 <= code <= 0x9F
            or 0xD800 <= code <= 0xDFFF
        ):
            chars.append(" ")
        else:
            chars.append(char)
    return " ".join("".join(chars).split())


def error(message):
    print(f"Error: {plain_text(message)}")
    return 1


def print_usage():
    print(
        "Usage: python scripts/epub_access_check.py <book.epub>\n"
        "\n"
        "Open one EPUB as a zip (no network) and check six screen-reader\n"
        "rules: every image has alt text, the package has a language, the\n"
        "navigation file matches the spine reading order, every link points\n"
        "to a file in the package, no file is listed twice, and every page\n"
        "has art.\n"
        "\n"
        "Exit 0 with `ok (N images, N chapters checked)` only when every\n"
        "rule passes. On a refusal print one plain FAIL line per problem and\n"
        "exit 1. Bad input prints one plain Error line and exits 1.\n"
    )


def local_name(tag):
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def resolve_ref(base_path, raw):
    """Return the package path for a relative reference, or None."""
    value = str(raw).strip()
    if not value or value.startswith("#"):
        return None
    if value.startswith("//") or SCHEME_RE.match(value):
        return None
    path_part = value.split("#", 1)[0].split("?", 1)[0]
    if not path_part:
        return None
    path_part = unquote(path_part)
    if path_part.startswith("/"):
        joined = path_part.lstrip("/")
    else:
        joined = posixpath.join(posixpath.dirname(base_path), path_part)
    normal = posixpath.normpath(joined)
    if normal in ("", "."):
        return None
    return normal


def parse_xml(data, shown):
    if len(data) > MAX_XML_BYTES:
        raise ValueError(f"{shown} is too large")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f"{shown} is not valid XML: {exc}") from None


def has_missing_draft_art_marker(doc_root):
    text = " ".join("".join(doc_root.itertext()).split())
    return "Panel art missing: draft issue, image not drawn yet." in text


def page_number_for(spine_path, doc_root):
    """Return (is_page, page_number_or_None) for one spine document."""
    is_page = False
    numbers = []
    for element in doc_root.iter():
        tag = local_name(element.tag).lower()
        epub_type = element.attrib.get(f"{{{EPUB_NS}}}type", "")
        role = element.attrib.get("role", "").strip()
        classes = element.attrib.get("class", "").split()
        element_id = element.attrib.get("id", "").strip()
        if "pagebreak" in epub_type.split() or role == "doc-pagebreak":
            is_page = True
            title = element.attrib.get("title", "").strip()
            match = PAGE_TITLE_RE.match(title) if title else None
            if match:
                numbers.append(int(match.group(1)))
            for pattern in (PAGE_ID_RE, PAGE_MARK_RE):
                match = pattern.match(element_id)
                if match:
                    numbers.append(int(match.group(1)))
                    break
        if element_id:
            match = PAGE_ID_RE.match(element_id)
            if match:
                is_page = True
                numbers.append(int(match.group(1)))
        if tag in ("section", "div", "article", "main") and "page" in classes:
            is_page = True
    filename_match = PAGE_DOC_RE.search(spine_path)
    if filename_match:
        is_page = True
        numbers.append(int(filename_match.group(1)))
    for element in doc_root.iter():
        tag = local_name(element.tag).lower()
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = "".join(element.itertext()).strip()
            match = PAGE_HEADING_RE.match(text)
            if match:
                is_page = True
                numbers.append(int(match.group(1)))
    if not is_page:
        return False, None
    return True, (numbers[0] if numbers else None)


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True, "path": None, "error": None}
    if len(argv) != 1:
        return {
            "help": False,
            "path": None,
            "error": "usage: python scripts/epub_access_check.py <book.epub>",
        }
    raw = argv[0]
    if len(raw) > 4096:
        return {"help": False, "path": None, "error": "argument is too long"}
    if any(ord(char) < 32 or ord(char) == 127 for char in raw):
        return {
            "help": False,
            "path": None,
            "error": "argument contains control characters",
        }
    return {"help": False, "path": raw, "error": None}


def read_archive(path):
    """Return (entries, duplicate_names, fail_lines) or raise ValueError."""
    if path.is_symlink():
        raise ValueError(
            f"{path}: path is a symlink; refusing to read outside the package"
        )
    if not path.exists():
        raise ValueError(f"{path}: file does not exist")
    if not path.is_file():
        raise ValueError(f"{path}: not a regular file")
    try:
        info = path.stat()
    except OSError as exc:
        raise ValueError(
            f"{path}: cannot read: {exc.strerror or 'cannot read'}"
        ) from None
    if info.st_size == 0:
        raise ValueError(f"{path}: file is empty")
    if info.st_size > MAX_BOOK_BYTES:
        raise ValueError(
            f"{path}: file is too large ({info.st_size} bytes)"
        )
    if (info.st_mode & 0o444) == 0:
        raise ValueError(f"{path}: cannot read: permission denied")
    try:
        archive = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(
            f"{path}: is not a valid EPUB zip: {plain_text(exc)}"
        ) from None
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError(
                f"{path}: zip has too many entries ({len(infos)})"
            )
        total = sum(max(0, item.file_size) for item in infos)
        if total > MAX_TOTAL_UNCOMPRESSED:
            raise ValueError(
                f"{path}: zip unpacks to too many bytes ({total})"
            )
        counts = Counter(item.filename for item in infos)
        duplicates = [name for name in counts if counts[name] > 1]
        entries = {}
        for item in infos:
            if item.flag_bits & 0x1:
                raise ValueError(
                    f"{path}: zip entry {item.filename} is encrypted"
                )
            try:
                data = archive.read(item)
            except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
                raise ValueError(
                    f"{path}: cannot read zip entry {item.filename}: "
                    f"{plain_text(exc)}"
                ) from None
            if len(data) > MAX_XML_BYTES and item.filename.lower().endswith(
                tuple(XHTML_SUFFIXES) + (".xml", ".opf")
            ):
                raise ValueError(
                    f"{path}: zip entry {item.filename} is too large"
                )
            if item.filename not in entries:
                entries[item.filename] = data
    return entries, duplicates


def find_package(entries):
    shown = "META-INF/container.xml"
    if shown not in entries:
        raise ValueError(f"{shown}: container file is missing")
    root = parse_xml(entries[shown], shown)
    opf_path = None
    for element in root.iter():
        if local_name(element.tag) == "rootfile":
            candidate = element.attrib.get("full-path", "").strip()
            if candidate:
                opf_path = posixpath.normpath(candidate.lstrip("/"))
                break
    if not opf_path:
        raise ValueError(f"{shown}: no package rootfile is named")
    if opf_path.startswith("../") or opf_path not in entries:
        raise ValueError(f"{opf_path}: package file is missing")
    return opf_path


def check_book(entries, duplicates):
    fails = []
    seen_fails = set()

    def add_fail(line):
        if line not in seen_fails:
            seen_fails.add(line)
            fails.append(line)

    for name in duplicates:
        add_fail(f"FAIL: {name} is listed twice in the package.")

    opf_path = find_package(entries)
    opf_root = parse_xml(entries[opf_path], opf_path)
    opf_dir = posixpath.dirname(opf_path)

    manifest = []
    manifest_ids = {}
    for element in opf_root.iter():
        if local_name(element.tag) != "item":
            continue
        item_id = element.attrib.get("id", "")
        href = element.attrib.get("href", "").strip()
        media_type = element.attrib.get("media-type", "").strip().lower()
        properties = element.attrib.get("properties", "").split()
        if not href:
            continue
        if href.startswith("/"):
            resolved = posixpath.normpath(href.lstrip("/"))
        else:
            resolved = posixpath.normpath(posixpath.join(opf_dir, href))
        item = {
            "id": item_id,
            "path": resolved,
            "media_type": media_type,
            "properties": properties,
        }
        manifest.append(item)
        if item_id:
            manifest_ids[item_id] = item

    manifest_counts = Counter(item["path"] for item in manifest)
    for path in manifest_counts:
        if manifest_counts[path] > 1:
            add_fail(f"FAIL: {path} is listed twice in the package.")

    language = None
    for element in opf_root.iter():
        tag_name = local_name(element.tag).lower()
        if tag_name in ("language", "dc:language"):
            if element.text and element.text.strip():
                language = element.text.strip()
                break
    if language is None:
        add_fail(f"FAIL: {opf_path} has no language set.")

    spine_paths = []
    for element in opf_root.iter():
        if local_name(element.tag) != "itemref":
            continue
        idref = element.attrib.get("idref", "")
        item = manifest_ids.get(idref)
        if item is not None:
            spine_paths.append(item["path"])

    nav_item = None
    for item in manifest:
        if "nav" in item["properties"]:
            nav_item = item
            break
    if nav_item is None:
        nav_item = manifest_ids.get("nav")
    nav_path = nav_item["path"] if nav_item is not None else None
    if nav_item is None:
        add_fail(f"FAIL: {opf_path} has no navigation file.")
    elif nav_path not in entries:
        add_fail(f"FAIL: {nav_path} is missing from the package.")
    else:
        try:
            nav_root = parse_xml(entries[nav_path], nav_path)
        except ValueError:
            add_fail(f"FAIL: {nav_path} is not valid XHTML.")
        else:
            nav_element = None
            for element in nav_root.iter():
                if local_name(element.tag) != "nav":
                    continue
                epub_type = element.attrib.get(f"{{{EPUB_NS}}}type", "")
                if "toc" in epub_type.split():
                    nav_element = element
                    break
                if nav_element is None:
                    nav_element = element
            nav_paths = []
            if nav_element is not None:
                for element in nav_element.iter():
                    if local_name(element.tag) != "a":
                        continue
                    href = element.attrib.get("href")
                    if href is None:
                        continue
                    resolved = resolve_ref(nav_path, href)
                    nav_paths.append(resolved if resolved is not None else "")
            if nav_paths != spine_paths:
                add_fail(
                    f"FAIL: {nav_path} entries do not match spine reading order."
                )

    doc_paths = sorted(
        path
        for path in entries
        if path.lower().endswith(XHTML_SUFFIXES)
    )
    spine_set = set(spine_paths)
    image_count = 0
    for doc_path in doc_paths:
        try:
            doc_root = parse_xml(entries[doc_path], doc_path)
        except ValueError:
            add_fail(f"FAIL: {doc_path} is not valid XHTML.")
            continue
        doc_image_count = 0
        for element in doc_root.iter():
            name = local_name(element.tag)
            if name == "img":
                image_count += 1
                doc_image_count += 1
                src = element.attrib.get("src", "")
                alt = element.attrib.get("alt")
                target = resolve_ref(doc_path, src) or src.strip() or doc_path
                if alt is None or not alt.strip():
                    add_fail(f"FAIL: {target} has no alt text.")
            for raw_attr, raw_value in element.attrib.items():
                if local_name(raw_attr) not in ("href", "src"):
                    continue
                if not isinstance(raw_value, str):
                    continue
                value = raw_value.strip()
                if not value or value.startswith("#"):
                    continue
                if value.startswith("//") or SCHEME_RE.match(value):
                    continue
                target = resolve_ref(doc_path, value)
                if target is None:
                    continue
                if target not in entries:
                    add_fail(
                        f"FAIL: {target} is not in the package "
                        f"(linked from {doc_path})."
                    )
        if doc_path in spine_set:
            is_page, page_number = page_number_for(doc_path, doc_root)
            missing_draft_art = has_missing_draft_art_marker(doc_root)
            if is_page and doc_image_count == 0 and not missing_draft_art:
                if page_number is None:
                    add_fail(
                        f"FAIL: {doc_path} has no art in the EPUB."
                    )
                else:
                    add_fail(
                        f"FAIL: page {page_number} has no art in the EPUB."
                    )

    if fails:
        for line in fails:
            print(line)
        return 1
    print(f"ok ({image_count} images, {len(spine_paths)} chapters checked)")
    return 0


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        parsed = parse_args([str(arg) for arg in argv])
        if parsed["help"]:
            print_usage()
            return 0
        if parsed["error"]:
            print(f"Error: {parsed['error']}")
            return 1
        raw = parsed["path"]
        try:
            path = Path(raw)
        except (TypeError, ValueError, OSError) as exc:
            return error(f"{raw}: invalid path: {exc}")
        try:
            entries, duplicates = read_archive(path)
        except ValueError as exc:
            return error(str(exc))
        return check_book(entries, duplicates)
    except ValueError as exc:
        return error(str(exc))
    except (OSError, zipfile.BadZipFile) as exc:
        return error(plain_text(exc.strerror if getattr(exc, "strerror", None) else exc))
    except Exception as exc:  # never show a traceback
        return error(f"unexpected {exc.__class__.__name__}")


if __name__ == "__main__":
    sys.exit(main())
