#!/usr/bin/env python3
"""Read built print PDFs back and prove page count, size, order and images.

Usage:
  python scripts/pdf_check.py
  python scripts/pdf_check.py --issue issue-01
  python scripts/pdf_check.py <pdf-path>
  python scripts/pdf_check.py --help

With no arguments the check reads every build/pdf/<issue>.pdf. With no built
PDFs it prints `ok (0 pages, 0 matched pages, 0 problems)`. A clean run prints
`ok (N pages, M matched pages, 0 problems)`. A wrong page count, page size,
trim box or image order prints one plain Error line naming the page number.
"""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_pdf  # noqa: E402
import page_plan_check  # noqa: E402
import panel_spec  # noqa: E402
import print_check  # noqa: E402
import spread_check  # noqa: E402

BOX_TOLERANCE = 0.01
MAX_ARG_CHARS = 4096


class PdfCheckError(Exception):
    """One plain refusal line that names the problem."""


def plain_text(value):
    return print_check.clean_text(value)


def fmt_pt(value):
    text = f"{float(value):.3f}".rstrip("0").rstrip(".")
    return text or "0"


def print_usage():
    print(
        "Usage: python scripts/pdf_check.py [--issue <name>]\n"
        "       python scripts/pdf_check.py <pdf-path>\n"
        "\n"
        "Read built print PDFs back and prove page count, page size, trim\n"
        "box, page order and page images against script/issue-NN/script.md,\n"
        "pages/<issue>/ and spec/print_rules.json. Prints one line:\n"
        "ok (N pages, M matched pages, 0 problems).\n"
        "  --issue <name>  check only build/pdf/<name>.pdf\n"
    )


def parse_args(argv):
    if argv in (["-h"], ["--help"]):
        return {"help": True, "issue": None, "path": None}
    issue = None
    path = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise PdfCheckError("--issue needs an issue name")
            index += 1
            value = argv[index]
            if issue is not None:
                raise PdfCheckError("give --issue only once")
            issue = build_pdf.normalize_issue(value)
        elif arg.startswith("--issue="):
            if issue is not None:
                raise PdfCheckError("give --issue only once")
            issue = build_pdf.normalize_issue(arg.split("=", 1)[1])
        elif arg.startswith("-"):
            raise PdfCheckError(
                f"unknown option '{print_check.short_arg(arg)}'"
            )
        else:
            if len(arg) > MAX_ARG_CHARS:
                raise PdfCheckError("argument is too long")
            if path is not None:
                raise PdfCheckError("give one PDF path at a time")
            path = arg
        index += 1
    return {"help": False, "issue": issue, "path": path}


def resolve_pdf_path(root, raw):
    if len(raw) > MAX_ARG_CHARS:
        raise PdfCheckError("argument is too long")
    if not raw.strip():
        raise PdfCheckError("PDF path is empty")
    candidate = Path(raw)
    if candidate.is_absolute():
        root_abs = Path(".").resolve(strict=False)
        abs_path = Path(raw).resolve(strict=False)
        try:
            rel = abs_path.relative_to(root_abs)
        except ValueError:
            raise PdfCheckError(
                f"{print_check.short_arg(candidate.name or raw)}: path is "
                "outside the repository"
            ) from None
    else:
        if ".." in raw.replace("\\", "/").split("/"):
            raise PdfCheckError(
                f"{print_check.short_arg(raw)}: path is outside the "
                "repository"
            )
        rel = candidate
    shown = rel.as_posix() or "."
    if panel_spec.has_symlink_component(root, rel):
        raise PdfCheckError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    if not panel_spec.is_within(root, root / rel):
        raise PdfCheckError(f"{shown}: path is outside the repository")
    path = root / rel
    if not path.exists():
        raise PdfCheckError(f"{shown} is not found")
    if not path.is_file():
        raise PdfCheckError(f"{shown}: not a regular file")
    return rel


def parse_pdf(data):
    if not data.startswith(b"%PDF-"):
        raise PdfCheckError("not a valid PDF: missing PDF header")
    if not data.rstrip().endswith(b"%%EOF"):
        raise PdfCheckError("not a valid PDF: missing end marker")
    pos = data.find(b"\n") + 1
    while pos < len(data) and data[pos : pos + 1] == b"%":
        next_nl = data.find(b"\n", pos)
        if next_nl < 0:
            break
        pos = next_nl + 1
    objects = {}
    while pos < len(data):
        while pos < len(data) and data[pos : pos + 1] in b" \t\r\n":
            pos += 1
        if pos >= len(data) or data.startswith(b"xref", pos):
            break
        match = re.match(rb"(\d+) 0 obj\n", data[pos : pos + 64])
        if not match:
            raise PdfCheckError("not a valid PDF: cannot read objects")
        obj_num = int(match.group(1))
        body_start = pos + match.end()
        endobj = data.find(b"endobj", body_start)
        if endobj < 0:
            raise PdfCheckError("not a valid PDF: object is not closed")
        stream_marker = data.find(b"stream\n", body_start, endobj)
        if stream_marker >= 0:
            dict_bytes = data[body_start:stream_marker]
            length_match = re.search(rb"/Length\s+(\d+)", dict_bytes)
            if not length_match:
                raise PdfCheckError(
                    "not a valid PDF: stream has no length"
                )
            length = int(length_match.group(1))
            stream_start = stream_marker + len(b"stream\n")
            stream_end = stream_start + length
            if stream_end > len(data):
                raise PdfCheckError("not a valid PDF: stream is truncated")
            if not data[stream_end:].lstrip().startswith(b"endstream"):
                raise PdfCheckError(
                    "not a valid PDF: stream length does not match"
                )
            stream = data[stream_start:stream_end]
            endobj = data.find(b"endobj", stream_end)
            if endobj < 0:
                raise PdfCheckError("not a valid PDF: object is not closed")
            objects[obj_num] = {
                "dict": dict_bytes.decode("latin-1"),
                "stream": stream,
            }
            pos = endobj + len(b"endobj")
        else:
            objects[obj_num] = {
                "dict": data[body_start:endobj].decode("latin-1"),
                "stream": None,
            }
            pos = endobj + len(b"endobj")
    if not objects:
        raise PdfCheckError("not a valid PDF: no objects")
    return objects


def parse_box(dict_text, name):
    match = re.search(
        rf"/{name}\s*\[\s*([^\]]*)\]", dict_text, re.S
    )
    if not match:
        return None
    parts = match.group(1).split()
    if len(parts) != 4:
        return None
    try:
        return [float(part) for part in parts]
    except ValueError:
        return None


def boxes_equal(actual, expected):
    if actual is None or len(actual) != 4:
        return False
    return all(
        abs(a - b) <= BOX_TOLERANCE
        for a, b in zip(actual, expected)
    )


def box_text(box):
    if box is None:
        return "missing"
    return " ".join(fmt_pt(value) for value in box)


def page_ids_from_objects(objects):
    pages_obj = None
    for obj in objects.values():
        if re.search(r"/Type\s*/Pages\b", obj["dict"]):
            pages_obj = obj
            break
    if pages_obj is None:
        raise PdfCheckError("not a valid PDF: page tree is missing")
    kids_match = re.search(r"/Kids\s*\[([^\]]*)\]", pages_obj["dict"], re.S)
    if not kids_match:
        raise PdfCheckError("not a valid PDF: page tree kids are missing")
    page_ids = [
        int(value)
        for value in re.findall(
            r"(\d+)\s+0\s+R", kids_match.group(1)
        )
    ]
    count_match = re.search(r"/Count\s+(\d+)", pages_obj["dict"])
    if count_match and int(count_match.group(1)) != len(page_ids):
        raise PdfCheckError(
            "not a valid PDF: page count does not match page tree"
        )
    return page_ids


def content_text(objects, page_dict):
    match = re.search(r"/Contents\s+(\d+)\s+0\s+R", page_dict)
    if not match:
        return None
    obj = objects.get(int(match.group(1)))
    if obj is None or obj["stream"] is None:
        return None
    if "/FlateDecode" in obj["dict"]:
        try:
            import zlib

            return zlib.decompress(obj["stream"]).decode("latin-1")
        except Exception:
            return None
    return obj["stream"].decode("latin-1", errors="replace")


def expected_pages(root, issue, print_rules):
    try:
        plans = page_plan_check.load_issue_plans(root)
    except page_plan_check.PlanError as exc:
        raise PdfCheckError(str(exc)) from None
    plan = next((item for item in plans if item["issue"] == issue), None)
    if plan is None:
        raise PdfCheckError(f"script/{issue}/script.md is not found")
    source_rel = Path(plan["source"])
    page_count, _spreads, _fillers, error = spread_check.check_issue(
        root, issue, source_rel, print_rules
    )
    if error:
        message = (
            error[len("Error: "):] if error.startswith("Error: ") else error
        )
        raise PdfCheckError(message)
    numbers = [
        page.get("number")
        for page in plan["pages"]
        if isinstance(page.get("number"), int)
    ]
    if len(numbers) != page_count:
        raise PdfCheckError(
            f"{source_rel.as_posix()}: page plan count {len(numbers)} does "
            f"not match spread count {page_count}"
        )
    pages = []
    for number in numbers:
        try:
            image_rel = build_pdf.resolve_page_image(root, issue, number)
        except build_pdf.PdfBuildError as exc:
            raise PdfCheckError(str(exc)) from None
        try:
            build_pdf.check_image_limits(root, image_rel, print_rules)
        except build_pdf.PdfBuildError as exc:
            raise PdfCheckError(str(exc)) from None
        try:
            image = print_check.read_image(root, image_rel)
        except print_check.lfs_check.LfsPointerError as exc:
            raise PdfCheckError(str(exc)) from None
        except print_check.ImageError as exc:
            raise PdfCheckError(
                f"{image_rel.as_posix()}: {exc}"
            ) from None
        warnings = print_check.image_warnings(image, print_rules)
        for warning in warnings:
            if warning.startswith("page is above the size cap"):
                raise PdfCheckError(
                    f"{image_rel.as_posix()}: image is too large: {warning}"
                )
        refusal = print_check.geometry_refusal(image, print_rules)
        if refusal:
            raise PdfCheckError(f"{image_rel.as_posix()}: {refusal}")
        try:
            data = (root / image_rel).read_bytes()
        except OSError as exc:
            raise PdfCheckError(
                f"{image_rel.as_posix()}: cannot read: "
                f"{exc.strerror or 'cannot read'}"
            ) from None
        try:
            payload = build_pdf.image_payload_checked(image_rel, image, data)
        except build_pdf.PdfBuildError as exc:
            raise PdfCheckError(str(exc)) from None
        pages.append(
            {
                "number": number,
                "path": image_rel.as_posix(),
                "width": image["width"],
                "height": image["height"],
                "payload": payload,
            }
        )
    return pages


def check_one_pdf(root, pdf_rel, issue, print_rules):
    path = root / pdf_rel
    try:
        info = path.stat()
    except OSError as exc:
        raise PdfCheckError(
            f"{pdf_rel.as_posix()}: cannot read: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    if info.st_size > build_pdf.MAX_PDF_BYTES:
        raise PdfCheckError(
            f"{pdf_rel.as_posix()}: built PDF is too large: "
            f"{info.st_size} bytes; cap is "
            f"{build_pdf.format_byte_cap(build_pdf.MAX_PDF_BYTES)}"
        )
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PdfCheckError(
            f"{pdf_rel.as_posix()}: cannot read: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    if len(data) > build_pdf.MAX_PDF_BYTES:
        raise PdfCheckError(
            f"{pdf_rel.as_posix()}: built PDF is too large: "
            f"{len(data)} bytes; cap is "
            f"{build_pdf.format_byte_cap(build_pdf.MAX_PDF_BYTES)}"
        )
    expected = expected_pages(root, issue, print_rules)
    try:
        objects = parse_pdf(data)
        page_ids = page_ids_from_objects(objects)
    except PdfCheckError as exc:
        raise PdfCheckError(f"{pdf_rel.as_posix()}: {exc}") from None
    except (ValueError, IndexError, re.error):
        raise PdfCheckError(
            f"{pdf_rel.as_posix()}: not a valid PDF: cannot read structure"
        ) from None
    if len(page_ids) < len(expected):
        missing = len(page_ids) + 1
        raise PdfCheckError(
            f"{pdf_rel.as_posix()}: page {missing} is missing "
            f"(PDF has {len(page_ids)} pages, expected {len(expected)})"
        )
    if len(page_ids) > len(expected):
        extra = len(expected) + 1
        raise PdfCheckError(
            f"{pdf_rel.as_posix()}: page {extra} is extra "
            f"(PDF has {len(page_ids)} pages, expected {len(expected)})"
        )
    page_w, page_h, _bleed, trim = build_pdf.page_boxes(print_rules)
    expected_media = [0.0, 0.0, page_w, page_h]
    matched = 0
    for index, page_id in enumerate(page_ids, start=1):
        number = index
        page_obj = objects.get(page_id)
        if page_obj is None or "/Type /Page" not in page_obj["dict"]:
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} is missing"
            )
        page_dict = page_obj["dict"]
        media = parse_box(page_dict, "MediaBox")
        if not boxes_equal(media, expected_media):
            actual = media or [0.0, 0.0, 0.0, 0.0]
            width = actual[2] - actual[0]
            height = actual[3] - actual[1]
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} size is "
                f"{fmt_pt(width)} x {fmt_pt(height)} pt, expected "
                f"{fmt_pt(page_w)} x {fmt_pt(page_h)} pt"
            )
        trim_box = parse_box(page_dict, "TrimBox")
        if not boxes_equal(trim_box, trim):
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} trim box is "
                f"{box_text(trim_box)}, expected {box_text(trim)}"
            )
        bleed_box = parse_box(page_dict, "BleedBox")
        if not boxes_equal(bleed_box, expected_media):
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} bleed box is "
                f"{box_text(bleed_box)}, expected "
                f"{box_text(expected_media)}"
            )
        content = content_text(objects, page_dict)
        if content is None or "/Im0 Do" not in content:
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} image is missing"
            )
        image_match = re.search(r"/Im0\s+(\d+)\s+0\s+R", page_dict)
        if not image_match:
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} image is missing"
            )
        image_obj = objects.get(int(image_match.group(1)))
        if image_obj is None or image_obj["stream"] is None:
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} image is missing"
            )
        source = expected[index - 1]
        payload = source["payload"]
        width_match = re.search(r"/Width\s+(\d+)", image_obj["dict"])
        height_match = re.search(r"/Height\s+(\d+)", image_obj["dict"])
        if (
            not width_match
            or not height_match
            or int(width_match.group(1)) != source["width"]
            or int(height_match.group(1)) != source["height"]
        ):
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} image does not match "
                f"{source['path']}"
            )
        if image_obj["stream"] != payload["stream"]:
            raise PdfCheckError(
                f"{pdf_rel.as_posix()}: page {number} image does not match "
                f"{source['path']}"
            )
        if payload.get("smask") is not None:
            smask_match = re.search(
                r"/SMask\s+(\d+)\s+0\s+R", image_obj["dict"]
            )
            if not smask_match:
                raise PdfCheckError(
                    f"{pdf_rel.as_posix()}: page {number} image does not "
                    f"match {source['path']}"
                )
            smask_obj = objects.get(int(smask_match.group(1)))
            if (
                smask_obj is None
                or smask_obj["stream"] != payload["smask"]["stream"]
            ):
                raise PdfCheckError(
                    f"{pdf_rel.as_posix()}: page {number} image does not "
                    f"match {source['path']}"
                )
        matched += 1
    return len(page_ids), matched


def built_pdfs(root):
    pdf_dir_rel = Path("build") / "pdf"
    if panel_spec.has_symlink_component(root, pdf_dir_rel):
        raise PdfCheckError(
            "build/pdf: path is a symlink; refusing to read outside the repo"
        )
    pdf_dir = root / pdf_dir_rel
    if not pdf_dir.exists():
        return []
    if not pdf_dir.is_dir():
        raise PdfCheckError("build/pdf: not a folder")
    if panel_spec.is_unreadable_dir(pdf_dir):
        raise PdfCheckError(
            "build/pdf/: cannot read folder: permission denied"
        )
    try:
        entries = sorted(
            pdf_dir.iterdir(), key=lambda path: path.name
        )
    except OSError as exc:
        raise PdfCheckError(
            f"build/pdf/: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    pdfs = []
    for path in entries:
        if path.suffix.lower() != ".pdf":
            continue
        rel = pdf_dir_rel / path.name
        if path.is_symlink() or panel_spec.has_symlink_component(root, rel):
            raise PdfCheckError(
                f"{rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not path.is_file():
            raise PdfCheckError(f"{rel.as_posix()}: not a regular file")
        pdfs.append((rel, path.stem))
    return pdfs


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
            raise PdfCheckError(str(exc)) from None
        if args["path"] is not None:
            pdf_rel = resolve_pdf_path(root, args["path"])
            issue = args["issue"] or pdf_rel.stem
            targets = [(pdf_rel, issue)]
        elif args["issue"] is not None:
            pdf_rel = resolve_pdf_path(
                root, build_pdf.output_rel_for(args["issue"]).as_posix()
            )
            targets = [(pdf_rel, args["issue"])]
        else:
            targets = built_pdfs(root)
        if not targets:
            print("ok (0 pages, 0 matched pages, 0 problems)")
            return 0
        total_pages = 0
        total_matched = 0
        for pdf_rel, issue in targets:
            pages, matched = check_one_pdf(
                root, pdf_rel, issue, print_rules
            )
            total_pages += pages
            total_matched += matched
        print(
            f"ok ({total_pages} pages, {total_matched} matched pages, "
            "0 problems)"
        )
        return 0
    except PdfCheckError as exc:
        text = str(exc)
        for line in text.splitlines() or [""]:
            print(f"Error: {plain_text(line)}")
        return 1
    except (OSError, ValueError) as exc:
        print(
            "Error: "
            + plain_text(
                getattr(exc, "strerror", None) or str(exc) or "check failed"
            )
        )
        return 1
    except Exception as exc:  # never show a traceback
        print(f"Error: unexpected {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
