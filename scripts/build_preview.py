#!/usr/bin/env python3
"""Build a read-only HTML preview for one or all issues into build/.

Usage:
  python scripts/build_preview.py           build every issue under script/
  python scripts/build_preview.py 1         build issue-01 only
"""
import html
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

BUILD_DIR = Path("build")
PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
STAGE_PREF = {"colors": 0, "inks": 1, "pencils": 2, "flats": 3}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def issue_name(arg):
    raw = arg.strip()
    match = re.fullmatch(r"(?:issue-)?(\d+)", raw)
    if not match:
        fail(f"issue number '{raw}' is not a whole number")
    number = int(match.group(1))
    if number < 1:
        fail(f"issue number '{raw}' must be a whole number of 1 or more")
    return f"issue-{number:02d}"


def issue_sort_key(name):
    match = re.fullmatch(r"issue-(\d+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def is_within(root, path):
    try:
        root_resolved = root.resolve()
        path_resolved = path.resolve(strict=False)
        path_resolved.relative_to(root_resolved)
        return True
    except (OSError, ValueError):
        return False


def has_symlink_component(root, path):
    root_resolved = root.resolve()
    candidate = path if path.is_absolute() else root_resolved / path
    current = candidate
    while True:
        if current.is_symlink():
            return True
        if current == root_resolved or current == current.parent:
            break
        current = current.parent
    return False


def is_empty_issue_dir(issue_dir):
    try:
        entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
    except OSError:
        return False
    return not entries


def read_text(path, root=None):
    if path.is_symlink():
        fail(f"{path} is a symlink")
    if root is not None and not is_within(root, path):
        fail(f"{path} is outside the repo")
    try:
        info = path.stat()
        if (info.st_mode & 0o444) == 0:
            raise PermissionError("permission denied")
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        fail(f"cannot read {path}: {exc}")


def parse_script(path, root=None):
    title = ""
    pages = []
    page = None
    panel = None
    text = read_text(path, root)
    for line in text.splitlines():
        if not title and line.startswith("# ") and page is None:
            title = line[2:].strip()
            continue
        page_match = PAGE_RE.match(line)
        if page_match:
            page = {"number": int(page_match.group(1)), "panels": []}
            pages.append(page)
            panel = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            if page is None:
                fail(f"{path}: panel appears before any page heading")
            panel = {"number": int(panel_match.group(1)), "lines": []}
            page["panels"].append(panel)
            continue
        if line.startswith("#"):
            panel = None
            continue
        if panel is not None and line.strip():
            panel["lines"].append(line)
    return title, pages


def parse_lettering(path, root=None):
    entries = {}
    page = None
    key = None
    buffer = []

    def flush():
        nonlocal key, buffer
        if key is not None:
            entries[key] = "\n".join(buffer).strip()
        key = None
        buffer = []

    text = read_text(path, root)
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            flush()
            page = int(page_match.group(1))
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            flush()
            key = (page, int(panel_match.group(1)))
            continue
        if line.startswith("#"):
            flush()
            continue
        if key is not None:
            buffer.append(line)
    flush()
    return entries


def displayable_image(path):
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return False
    try:
        info = path.stat()
        if info.st_size <= 0 or (info.st_mode & 0o444) == 0:
            return False
        with path.open("rb") as handle:
            head = handle.read(12)
    except OSError:
        return False
    return head.startswith(PNG_SIGNATURE) or head.startswith(b"\xff\xd8\xff")


def find_image(root, issue, panel_index):
    panels_dir = root / "panels" / issue
    if (
        panels_dir.is_symlink()
        or not panels_dir.is_dir()
        or not is_within(root, panels_dir)
    ):
        return None
    pattern = re.compile(
        rf"^{re.escape(issue)}_p(\d{{2,3}})_(pencils|inks|colors|flats)\.[a-z]+$"
    )
    candidates = []
    try:
        paths = sorted(panels_dir.rglob("*"))
    except OSError:
        return None
    for path in paths:
        if path.is_symlink() or not is_within(root, path):
            continue
        if not path.is_file():
            continue
        match = pattern.match(path.name)
        if match and int(match.group(1)) == panel_index:
            if not displayable_image(path):
                continue
            candidates.append((STAGE_PREF.get(match.group(2), 9), str(path), path))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][2]


def render_issue(root, issue, output_path, allow_empty=False):
    script_file = root / "script" / issue / "script.md"
    if allow_empty and not script_file.exists() and not script_file.is_symlink():
        title, pages = "", []
    else:
        title, pages = parse_script(script_file, root)
    lettering_file = root / "lettering" / f"{issue}.md"
    entries = {}
    if (
        lettering_file.is_file()
        and not lettering_file.is_symlink()
        and is_within(root, lettering_file)
    ):
        entries = parse_lettering(lettering_file, root)

    esc = lambda value: html.escape(str(value), quote=True)
    out = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{esc(title or issue)}</title>",
        "<style>",
        "body{font-family:system-ui,sans-serif;margin:2rem;max-width:80rem;line-height:1.4}",
        ".page{border-top:2px solid #333;margin-top:2rem;padding-top:0.5rem}",
        ".panel{border:1px solid #bbb;margin:1rem 0;padding:1rem}",
        "pre{white-space:pre-wrap;background:#f6f6f6;padding:0.5rem}",
        ".missing{color:#a00;font-weight:bold}",
        "img{max-width:100%;height:auto}",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{esc(title or issue)}</h1>",
        f'<p class="issue">Issue: {esc(issue)}</p>',
    ]

    if not pages:
        out.append("<p>No pages yet.</p>")

    panel_index = 0
    for page in pages:
        out.append('<section class="page">')
        out.append(f"<h2>Page {page['number']}</h2>")
        if not page["panels"]:
            out.append("<p>No panels on this page.</p>")
        for panel in page["panels"]:
            panel_index += 1
            page_number = page["number"]
            panel_number = panel["number"]
            out.append('<article class="panel">')
            out.append(f"<h3>Page {page_number} Panel {panel_number}</h3>")
            script_text = "\n".join(panel["lines"])
            out.append(f"<h4>Script</h4><pre>{esc(script_text)}</pre>")
            image = find_image(root, issue, panel_index)
            if image is not None:
                rel = os.path.relpath(image.resolve(), output_path.parent.resolve())
                rel = rel.replace(os.sep, "/")
                out.append(
                    f'<figure><img src="{esc(rel)}" '
                    f'alt="Page {page_number} Panel {panel_number} art"></figure>'
                )
            else:
                out.append('<p class="missing">missing</p>')
            entry = entries.get((page_number, panel_number))
            out.append("<h4>Lettering</h4>")
            if entry is not None:
                out.append(f"<pre>{esc(entry)}</pre>")
            else:
                out.append("<p>No lettering entry.</p>")
            out.append("</article>")
        out.append("</section>")

    out.append("</body>")
    out.append("</html>")
    return "\n".join(out) + "\n"


def write_output(root, output_path, content):
    if output_path.is_symlink():
        raise OSError("path is a symlink; refusing to write through it")
    if not is_within(root, output_path):
        raise OSError("path is outside the repo")
    if output_path.exists():
        if not output_path.is_file():
            raise OSError("path is not a regular file")
        info = output_path.stat()
        if (info.st_mode & 0o222) == 0:
            raise PermissionError("file is read-only")
        mode = stat.S_IMODE(info.st_mode)
    else:
        mode = 0o644
    parent = output_path.parent
    if parent.exists():
        if parent.is_symlink():
            raise OSError("parent folder is a symlink")
        if not parent.is_dir():
            raise OSError("parent path is not a folder")
        if (parent.stat().st_mode & 0o222) == 0:
            raise PermissionError("folder is read-only")
    else:
        parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.", suffix=".tmp", dir=str(parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fdatasync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, output_path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def main():
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        print("Usage: python scripts/build_preview.py [issue-number]")
        return
    root = Path(".")
    script_dir = root / "script"
    if script_dir.is_symlink():
        fail("script/: folder is a symlink")
    if not script_dir.is_dir():
        fail("script/: folder is missing")
    auto = not args
    targets = []
    failed = False
    if args:
        for arg in args:
            issue = issue_name(arg)
            issue_dir = script_dir / issue
            if issue_dir.is_symlink():
                fail(f"script/{issue} is a symlink")
            if not issue_dir.is_dir():
                fail(f"script/{issue}/script.md is not found")
            script_file = issue_dir / "script.md"
            if script_file.is_symlink():
                fail(f"script/{issue}/script.md is a symlink")
            if not script_file.is_file():
                if is_empty_issue_dir(issue_dir):
                    targets.append((issue, True))
                    continue
                fail(f"script/{issue}/script.md is not found")
            if not is_within(root, script_file):
                fail(f"script/{issue}/script.md is outside the repo")
            targets.append((issue, False))
    else:
        try:
            issue_dirs = sorted(
                (p for p in script_dir.iterdir() if p.name.startswith("issue-")),
                key=lambda p: issue_sort_key(p.name),
            )
        except OSError as exc:
            fail(f"cannot read script/: {exc}")
        for issue_dir in issue_dirs:
            if issue_dir.is_symlink():
                print(f"Error: script/{issue_dir.name} is a symlink")
                failed = True
                continue
            if not issue_dir.is_dir():
                continue
            script_file = issue_dir / "script.md"
            if script_file.is_symlink():
                print(f"Error: script/{issue_dir.name}/script.md is a symlink")
                failed = True
                continue
            if not script_file.is_file():
                if is_empty_issue_dir(issue_dir):
                    targets.append((issue_dir.name, True))
                    continue
                print(f"Error: script/{issue_dir.name}/script.md is not found")
                failed = True
                continue
            if not is_within(root, script_file):
                print(f"Error: script/{issue_dir.name}/script.md is outside the repo")
                failed = True
                continue
            targets.append((issue_dir.name, False))
        if not targets:
            if failed:
                sys.exit(1)
            print("OK: no issues to preview")
            return

    build_dir = root / BUILD_DIR
    if build_dir.is_symlink():
        fail("cannot create build/ folder: build/ is a symlink")
    if build_dir.exists() and not build_dir.is_dir():
        fail("cannot create build/ folder: build is not a folder")
    try:
        build_dir.mkdir(exist_ok=True)
    except OSError as exc:
        fail(f"cannot create build/ folder: {exc}")
    if not is_within(root, build_dir):
        fail("cannot create build/ folder: build/ is outside the repo")

    for issue, allow_empty in targets:
        output_path = build_dir / f"{issue}.html"
        try:
            content = render_issue(
                root, issue, output_path, allow_empty=allow_empty
            )
        except SystemExit:
            if auto:
                failed = True
                continue
            raise
        try:
            write_output(root, output_path, content)
        except OSError as exc:
            fail(f"cannot write {output_path}: {exc}")
        print(f"Built build/{issue}.html")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
