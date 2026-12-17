#!/usr/bin/env python3
"""Build a read-only HTML preview for one or all issues into build/.

Usage:
  python scripts/build_preview.py           build every issue under script/
  python scripts/build_preview.py 1         build issue-01 only
"""
import html
import os
import re
import sys
from pathlib import Path

BUILD_DIR = Path("build")
PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
STAGE_PREF = {"colors": 0, "inks": 1, "pencils": 2, "flats": 3}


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


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        fail(f"cannot read {path}: {exc}")


def parse_script(path):
    title = ""
    pages = []
    page = None
    panel = None
    text = read_text(path)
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


def parse_lettering(path):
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

    text = read_text(path)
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


def find_image(root, issue, panel_index):
    panels_dir = root / "panels" / issue
    if not panels_dir.is_dir():
        return None
    pattern = re.compile(
        rf"^{re.escape(issue)}_p(\d{{2,3}})_(pencils|inks|colors|flats)\.[a-z]+$"
    )
    candidates = []
    for path in sorted(panels_dir.rglob("*")):
        if not path.is_file():
            continue
        match = pattern.match(path.name)
        if match and int(match.group(1)) == panel_index:
            candidates.append((STAGE_PREF.get(match.group(2), 9), str(path), path))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][2]


def render_issue(root, issue, output_path):
    script_file = root / "script" / issue / "script.md"
    title, pages = parse_script(script_file)
    lettering_file = root / "lettering" / f"{issue}.md"
    entries = parse_lettering(lettering_file) if lettering_file.is_file() else {}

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


def main():
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print("Usage: python scripts/build_preview.py [issue-number]")
        return
    root = Path(".")
    script_dir = root / "script"
    if not script_dir.is_dir():
        fail("script/: folder is missing")
    if len(sys.argv) > 1:
        targets = []
        for arg in sys.argv[1:]:
            issue = issue_name(arg)
            if not (script_dir / issue / "script.md").is_file():
                fail(f"script/{issue}/script.md is not found")
            targets.append(issue)
    else:
        targets = []
        for issue_dir in sorted(p for p in script_dir.iterdir() if p.is_dir()):
            if not issue_dir.name.startswith("issue-"):
                continue
            entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
            if not entries:
                continue
            if not (issue_dir / "script.md").is_file():
                fail(f"script/{issue_dir.name}/script.md is not found")
            targets.append(issue_dir.name)
        if not targets:
            print("OK: no issues to preview")
            return

    build_dir = root / BUILD_DIR
    try:
        build_dir.mkdir(exist_ok=True)
    except OSError as exc:
        fail(f"cannot create build/ folder: {exc}")

    for issue in targets:
        output_path = build_dir / f"{issue}.html"
        content = render_issue(root, issue, output_path)
        try:
            output_path.write_text(content, encoding="utf-8")
        except OSError as exc:
            fail(f"cannot write {output_path}: {exc}")
        print(f"Built build/{issue}.html")


if __name__ == "__main__":
    main()
