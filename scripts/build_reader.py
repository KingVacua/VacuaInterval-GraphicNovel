#!/usr/bin/env python3
"""Build one self-contained, phone-readable HTML reader at build/reader.html.

Usage:
  python scripts/build_reader.py

The reader contains a cover, every scripted page in reading order, the page
and issue breaks the scripts define, and an end page. Panel images are embedded
from the repository as data URLs. It shows one screen at a time on a phone with
inline JavaScript for tap, swipe and page-number jump controls, uses inline
styles, system fonts and no outside assets or links. Run it from the
repository root.
"""
import base64
import html
import os
import re
import stat
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_check  # noqa: E402
import safe_write  # noqa: E402
from panel_spec import (  # noqa: E402
    has_symlink_component,
    is_unreadable_dir,
    is_within,
)

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
STAGE_PREF = {"colors": 0, "inks": 1, "pencils": 2, "flats": 3}
ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_PAGE_FILE_BYTES = 8 * 1024 * 1024
MAX_LETTERING_FILE_BYTES = 1_000_000
MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_LINE_CHARS = 4000
MAX_OUTPUT_BYTES = 20_000_000
OUTPUT_REL = Path("build") / "reader.html"
VOID_HTML_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


def fail(message):
    print(f"Error: {message}")
    sys.exit(1)


def has_control(value):
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def first_text_problem(text, check_lines=True):
    """Return (line number, plain reason) for unsafe text, or (None, None)."""
    lines = text.split("\n")
    for line_no, raw_line in enumerate(lines, start=1):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        if line_no == 1 and line.startswith("\ufeff"):
            return line_no, "starts with a byte order mark"
        if check_lines and len(line) > MAX_LINE_CHARS:
            return (
                line_no,
                f"line is too long ({len(line)} characters; max {MAX_LINE_CHARS})",
            )
        for char in line:
            code = ord(char)
            if char == "\ufeff":
                return line_no, "contains a byte order mark"
            if code == 0:
                return line_no, "contains control characters (NUL)"
            if (code < 32 and char != "\t") or 127 <= code <= 159:
                return line_no, "contains control characters"
            if 0xD800 <= code <= 0xDFFF:
                return line_no, "contains a lone surrogate"
            if code in (0xFFFE, 0xFFFF):
                return line_no, "contains invalid XML characters"
    return None, None


def argument_problem(raw):
    if len(raw) > 4096:
        return "argument is too long"
    if has_control(raw):
        return "argument contains control characters"
    return None


def issue_sort_key(name):
    match = re.fullmatch(r"issue-(\d+)", name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def is_empty_issue_dir(issue_dir):
    try:
        entries = [p for p in issue_dir.iterdir() if p.name != ".gitkeep"]
    except OSError:
        return False
    return not entries


def read_page_file(root, rel):
    """Read one issue script inside the repo or exit with one plain Error."""
    shown = rel.as_posix()
    if has_symlink_component(root, rel):
        fail(f"{shown}: path is a symlink; refusing to read outside the repo")
    if not is_within(root, rel):
        fail(f"{shown}: path is outside the repository")
    path = root / rel
    try:
        info = path.stat()
    except FileNotFoundError:
        fail(f"{shown} is not found")
    except OSError as exc:
        fail(f"{shown}: cannot read: {exc.strerror or 'cannot read'}")
    if not stat.S_ISREG(info.st_mode):
        fail(f"{shown}: not a regular file")
    if info.st_size == 0:
        fail(f"{shown}: page file is empty")
    if info.st_size > MAX_PAGE_FILE_BYTES:
        fail(f"{shown}: page file is too large ({info.st_size} bytes)")
    if (info.st_mode & 0o444) == 0:
        fail(f"{shown}: cannot read: permission denied")
    try:
        data = path.read_bytes()
    except OSError as exc:
        fail(f"{shown}: cannot read: {exc.strerror or 'cannot read'}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        fail(f"{shown}: not valid UTF-8")
    line_no, reason = first_text_problem(text)
    if reason:
        fail(f"{shown}: line {line_no}: {reason}")
    if not text.strip():
        fail(f"{shown}: page file is empty")
    return text


def parse_issue_text(shown, text):
    """Return the title and pages with panels in reading order."""
    title = ""
    pages = []
    page = None
    panel = None
    for line in text.splitlines():
        if not title and line.startswith("# ") and page is None:
            title = line[2:].strip()
            continue
        page_match = PAGE_RE.match(line)
        if page_match:
            number = int(page_match.group(1))
            if number < 1:
                fail(f"{shown}: page number must be 1 or more")
            page = {
                "number": number,
                "panels": [],
                "notes": [],
            }
            pages.append(page)
            panel = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match:
            if page is None:
                fail(f"{shown}: panel appears before any page heading")
            number = int(panel_match.group(1))
            if number < 1:
                fail(f"{shown}: panel number must be 1 or more")
            if any(old["number"] == number for old in page["panels"]):
                fail(
                    f"{shown}: duplicate panel id on page {page['number']}: "
                    f"Panel {number}"
                )
            panel = {"number": number, "lines": []}
            page["panels"].append(panel)
            continue
        if line.startswith("## "):
            page = None
            panel = None
            continue
        if line.startswith("#"):
            panel = None
            continue
        if not line.strip():
            continue
        if panel is not None:
            panel["lines"].append(line.rstrip())
        elif page is not None:
            page["notes"].append(line.rstrip())
    for page in pages:
        if not page["panels"] and not page["notes"]:
            fail(f"{shown}: page {page['number']} is empty")
    for expected, page in enumerate(pages, start=1):
        number = page["number"]
        if number > expected:
            fail(f"{shown}: page {expected} is missing")
        if number < expected:
            fail(f"{shown}: page {number} is repeated or out of order")
    return title, pages


def parse_lettering(shown, text):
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
        if key is not None and line.strip():
            buffer.append(line.rstrip())
    flush()
    return entries


def read_lettering(root, issue):
    rel = Path("lettering") / f"{issue}.md"
    shown = rel.as_posix()
    if has_symlink_component(root, rel):
        fail(f"{shown}: path is a symlink; refusing to read outside the repo")
    if not is_within(root, rel):
        fail(f"{shown}: path is outside the repository")
    path = root / rel
    lettering_root = root / "lettering"
    if lettering_root.exists() and not lettering_root.is_dir():
        fail("lettering: not a folder")
    if not path.exists():
        return {}
    try:
        info = path.stat()
    except OSError as exc:
        fail(f"{shown}: cannot read: {exc.strerror or 'cannot read'}")
    if not stat.S_ISREG(info.st_mode):
        fail(f"{shown}: not a regular file")
    if info.st_size == 0:
        fail(f"{shown}: lettering file is empty")
    if info.st_size > MAX_LETTERING_FILE_BYTES:
        fail(f"{shown}: lettering file is too large ({info.st_size} bytes)")
    if (info.st_mode & 0o444) == 0:
        fail(f"{shown}: cannot read: permission denied")
    try:
        data = path.read_bytes()
    except OSError as exc:
        fail(f"{shown}: cannot read: {exc.strerror or 'cannot read'}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        fail(f"{shown}: not valid UTF-8")
    line_no, reason = first_text_problem(text)
    if reason:
        fail(f"{shown}: line {line_no}: {reason}")
    return parse_lettering(shown, text)


def image_type(data):
    if data.startswith(PNG_SIGNATURE):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def draft_issue_without_art(root, issue, text):
    """True only for a script/outline draft with no art files at all."""
    if re.search(r"^Status:\s*(?:script|outline)\b", text, re.M | re.I) is None:
        return False
    return not art_check.art_files(root / "panels" / issue)


def find_panel_images(root, issue, panel_locations, allow_missing=False):
    """Return panel index -> embedded data URL, or exit on a bad image.

    Any image named for a scripted panel must be an allowed PNG or JPEG. A
    missing image for any scripted panel is refused unless allow_missing is
    true for a draft issue with no drawn panels or names the panel numbers
    whose art review record is still result unset.
    """
    if allow_missing is True:
        def missing_ok(number):
            return True
    elif allow_missing:
        def missing_ok(number):
            return number in allow_missing
    else:
        def missing_ok(number):
            return False
    panel_numbers = sorted(panel_locations)
    panels_dir = root / "panels" / issue
    images = {}
    bad = {}
    panels_root = root / "panels"
    if has_symlink_component(root, panels_root):
        fail("panels: folder is a symlink; refusing to read outside the repo")
    if panels_root.exists() and not panels_root.is_dir():
        fail("panels: not a folder")
    if panels_dir.is_symlink():
        fail(
            f"panels/{issue}: path is a symlink; refusing to read outside the repo"
        )
    if not panels_dir.exists() or not panels_dir.is_dir():
        if all(missing_ok(number) for number in panel_numbers):
            return images
        for number in sorted(panel_numbers):
            if not missing_ok(number):
                fail(
                    f"script/{issue}/script.md: {panel_locations[number]} "
                    "is missing its image"
                )
        return images
    if not is_within(root, panels_dir):
        fail(f"panels/{issue}: path is outside the repository")
    if is_unreadable_dir(panels_dir):
        fail(f"panels/{issue}: cannot read folder: permission denied")
    pattern = re.compile(
        rf"^{re.escape(issue)}_p(\d{{2,3}})_"
        r"(pencils|inks|colors|flats)\.([A-Za-z0-9]+)$"
    )
    try:
        paths = sorted(panels_dir.rglob("*"))
    except OSError as exc:
        fail(f"panels/{issue}: cannot read folder: {exc.strerror or 'cannot read'}")
    wanted = set(panel_numbers)
    for path in paths:
        match = pattern.match(path.name)
        if not match:
            continue
        number = int(match.group(1))
        if number not in wanted:
            continue
        shown = path.as_posix()
        if path.is_symlink() or has_symlink_component(root, path):
            fail(f"{shown}: path is a symlink; refusing to read outside the repo")
        if not is_within(root, path):
            fail(f"{shown}: path is outside the repository")
        if not path.is_file():
            fail(f"{shown}: not a regular file")
        try:
            info = path.stat()
        except OSError as exc:
            fail(f"{shown}: cannot read: {exc.strerror or 'cannot read'}")
        if info.st_size == 0:
            fail(f"{shown}: image file is empty")
        if info.st_size > MAX_IMAGE_BYTES:
            fail(f"{shown}: image file is too large ({info.st_size} bytes)")
        if (info.st_mode & 0o444) == 0:
            fail(f"{shown}: cannot read: permission denied")
        suffix = path.suffix.lower()
        if suffix not in ALLOWED_IMAGE_SUFFIXES:
            bad.setdefault(
                number,
                f"{shown}: {panel_locations[number]}: "
                "image is not an allowed type (PNG or JPEG only)",
            )
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            fail(f"{shown}: cannot read: {exc.strerror or 'cannot read'}")
        mime = image_type(data)
        if mime is None:
            bad.setdefault(
                number,
                f"{shown}: {panel_locations[number]}: "
                "image is not an allowed type (PNG or JPEG only)",
            )
            continue
        stage = match.group(2)
        candidate = (
            STAGE_PREF.get(stage, 9),
            shown,
            f"data:{mime};base64,"
            + base64.b64encode(data).decode("ascii"),
        )
        current = images.get(number)
        if current is None or candidate[:2] < current[:2]:
            images[number] = candidate
    for number in sorted(panel_numbers):
        if number in bad:
            fail(bad[number])
        if number not in images and not missing_ok(number):
            fail(
                f"script/{issue}/script.md: {panel_locations[number]} "
                "is missing its image"
            )
    return {number: images[number][2] for number in images}


def collect_issues(root):
    script_dir = root / "script"
    if has_symlink_component(root, script_dir):
        fail("script/: folder is a symlink; refusing to read outside the repo")
    if not script_dir.exists():
        fail("script/: folder is missing")
    if not script_dir.is_dir():
        fail("script/: not a folder")
    if is_unreadable_dir(script_dir):
        fail("script/: cannot read folder: permission denied")
    try:
        entries = sorted(
            (
                path
                for path in script_dir.iterdir()
                if path.name.startswith("issue-")
            ),
            key=lambda path: issue_sort_key(path.name),
        )
    except OSError as exc:
        fail(f"cannot read script/: {exc.strerror or 'cannot read'}")

    issues = []
    reader_page_number = 0
    for entry in entries:
        issue = entry.name
        if entry.is_symlink():
            fail(f"script/{issue}: path is a symlink; refusing to read outside the repo")
        if not entry.is_dir():
            fail(f"script/{issue}: not a folder")
        script_rel = Path("script") / issue / "script.md"
        if not entry.joinpath("script.md").exists():
            if is_empty_issue_dir(entry):
                continue
            fail(f"{script_rel.as_posix()} is not found")
        text = read_page_file(root, script_rel)
        title, pages = parse_issue_text(script_rel.as_posix(), text)
        lettering = read_lettering(root, issue)
        panel_locations = {}
        panel_index = 0
        for page in pages:
            reader_page_number += 1
            page["reader_number"] = reader_page_number
            for panel in page["panels"]:
                panel_index += 1
                panel["index"] = panel_index
                panel_locations[panel_index] = (
                    f"page {page['number']} panel {panel['number']}"
                )
                panel["lettering"] = lettering.get(
                    (page["number"], panel["number"])
                )
        if draft_issue_without_art(root, issue, text):
            allow_missing = True
        else:
            unreviewed = art_check.unreviewed_panels(root, issue)
            allow_missing = {
                number for number in panel_locations
                if f"p{number:02d}" in unreviewed
            }
        image_map = find_panel_images(
            root, issue, panel_locations, allow_missing=allow_missing
        )
        for page in pages:
            for panel in page["panels"]:
                panel["image"] = image_map.get(panel["index"])
        issues.append(
            {
                "name": issue,
                "title": title,
                "pages": pages,
            }
        )
    return issues


CSS = """
:root{color-scheme: light dark;font-size:18px;--bg:#f7f3ea;--ink:#14130f;--muted:#494437;--caption:#3c362c;--card:#fffdf7;--line:#8a8172;--shadow:rgba(20,19,15,.16);--btn:#1f4d3a;--btn-ink:#ffffff;--focus:#0b57d0}
@media (prefers-color-scheme: light){:root{color-scheme: light;--bg:#f7f3ea;--ink:#14130f;--muted:#494437;--caption:#3c362c;--card:#fffdf7;--line:#8a8172;--shadow:rgba(20,19,15,.16);--btn:#1f4d3a;--btn-ink:#ffffff;--focus:#0b57d0}}
@media (prefers-color-scheme: dark){:root{color-scheme: dark;--bg:#12110f;--ink:#f5f0e6;--muted:#d3cabd;--caption:#e2dacb;--card:#201e1a;--line:#6a6255;--shadow:rgba(0,0,0,.6);--btn:#9ad5b5;--btn-ink:#10120f;--focus:#a8c7ff}}
*{box-sizing:border-box}
html{width:100%;max-width:100%;overflow-x:hidden;background:var(--bg);-webkit-text-size-adjust:100%}
body{margin:0;padding:0;width:100%;max-width:100%;min-width:0;overflow-x:hidden;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,"Segoe UI",sans-serif;font-size:18px;line-height:1.55}
main{display:block;width:100%;max-width:100%;min-width:0;margin:0 auto;padding:0 0 2rem}
section{display:block;width:100%;max-width:100%;min-width:0}
.reader-bar{position:sticky;top:0;z-index:2;width:100%;max-width:100%;min-width:0;background:var(--card);border-bottom:1px solid var(--line);padding:clamp(.4rem,2vw,.75rem);display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;justify-content:space-between}
.reader-bar p{margin:0;font-size:.95rem;overflow-wrap:anywhere}
.reader-info{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;max-width:100%}
#page-position{color:var(--muted)}
.reader-nav{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;width:100%;max-width:100%;min-width:0}
button,select{font:inherit;min-height:48px;min-width:44px;max-width:100%;border:2px solid var(--line);border-radius:.5rem;background:var(--card);color:var(--ink);padding:.45rem .7rem}
button{background:var(--btn);color:var(--btn-ink);border-color:var(--btn);font-weight:700;cursor:pointer}
button:disabled{opacity:.55;cursor:default}
button:focus-visible,select:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.jump{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center;max-width:100%;min-width:0}
.jump label{font-size:.95rem;color:var(--caption)}
.cover,.end{min-height:60vh;display:flex;flex-direction:column;justify-content:center;text-align:center;padding:1.5rem 1rem;break-after:page}
.cover-label,.issue-label{font-size:.85rem;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);margin:0 0 .75rem}
.cover h1{font-size:2rem;line-height:1.2;margin:0;overflow-wrap:anywhere}
.cover-note,.end p{color:var(--caption);margin:1rem 0 0;overflow-wrap:anywhere}
.issue{width:100%;max-width:100%;min-width:0;padding:0}
.issue-title{font-size:1.35rem;line-height:1.3;margin:.75rem 0;padding:0 .75rem .5rem;border-bottom:2px solid var(--line);overflow-wrap:anywhere}
.page{width:100%;max-width:100%;min-width:0;background:var(--card);border:1px solid var(--line);border-radius:.75rem;box-shadow:0 .25rem 1rem var(--shadow);padding:clamp(.5rem,2vw,1rem);margin:0 0 1.5rem;break-inside:avoid;page-break-inside:avoid}
.page-title{font-size:1.1rem;margin:0 0 .75rem;color:var(--caption);font-weight:700;overflow-wrap:anywhere}
.panel{width:100%;max-width:100%;min-width:0;margin:0 0 1.25rem}
.panel:last-child{margin-bottom:0}
figure{width:100%;max-width:100%;min-width:0;margin:0 0 .5rem}
img{display:block;width:100%;max-width:100%;height:auto;border-radius:.35rem;background:#ddd}
.panel-text p,.page-note{margin:.35rem 0;overflow-wrap:anywhere}
.caption{color:var(--caption)}
.lettering{width:100%;max-width:100%;min-width:0;margin-top:.5rem;padding:.5rem .65rem;border-left:3px solid var(--line);color:var(--caption);overflow-wrap:anywhere}
.lettering p{margin:.35rem 0;white-space:pre-wrap;overflow-wrap:anywhere}
.end{min-height:50vh;text-align:center;padding:2rem 1rem}
.end h2{font-size:1.4rem;margin:0}
.paged .issue{display:none}
.paged .issue.has-active{display:block}
.paged .cover,.paged .page,.paged .end{display:none}
.paged .cover.is-active,.paged .page.is-active,.paged .end.is-active{display:block}
@media print{body{background:#fff;color:#000}.page,.issue{break-inside:avoid}.cover,.end{min-height:0}.reader-bar{display:none}}
""".strip()


JAVASCRIPT = """
(function(){
  var pages = Array.prototype.slice.call(document.querySelectorAll(".page"));
  var screens = Array.prototype.slice.call(document.querySelectorAll("[data-screen], .page"));
  var current = 0;
  var prev = document.getElementById("prev-page");
  var next = document.getElementById("next-page");
  var jump = document.getElementById("page-jump");
  var position = document.getElementById("page-position");
  var suppressClickUntil = 0;
  var touchX = null;
  var touchY = null;
  if (!screens.length) { return; }
  document.documentElement.classList.add("paged");
  function issueFor(screen) {
    var node = screen.parentNode;
    while (node && node !== document.body) {
      if (node.classList && node.classList.contains("issue")) { return node; }
      node = node.parentNode;
    }
    return null;
  }
  function show(index) {
    if (index < 0) { index = 0; }
    if (index >= screens.length) { index = screens.length - 1; }
    current = index;
    var screen = screens[index];
    var issues = document.querySelectorAll(".issue");
    var i;
    for (i = 0; i < screens.length; i += 1) {
      if (i === index) { screens[i].classList.add("is-active"); }
      else { screens[i].classList.remove("is-active"); }
    }
    for (i = 0; i < issues.length; i += 1) {
      issues[i].classList.remove("has-active");
    }
    var issue = issueFor(screen);
    if (issue) { issue.classList.add("has-active"); }
    if (prev) { prev.disabled = index === 0; }
    if (next) { next.disabled = index === screens.length - 1; }
    if (position) {
      if (screen.classList.contains("page")) {
        position.textContent = "Page " + screen.getAttribute("data-page") + " of " + pages.length;
      }
      else {
        position.textContent = screen.getAttribute("data-screen") === "end" ? "End" : "Cover";
      }
    }
    if (jump) {
      if (screen.classList.contains("page")) {
        jump.value = screen.getAttribute("data-page");
      }
      else {
        jump.selectedIndex = -1;
      }
    }
  }
  function interactiveTarget(target) {
    var node = target;
    while (node && node !== document.body) {
      if (node.tagName) {
        var tag = node.tagName.toLowerCase();
        if (tag === "button" || tag === "select" || tag === "option" || tag === "label" || tag === "input" || tag === "a") { return true; }
      }
      node = node.parentNode;
    }
    return false;
  }
  document.addEventListener("click", function(event){
    if (prev && (event.target === prev || prev.contains(event.target))) {
      show(current - 1);
      return;
    }
    if (next && (event.target === next || next.contains(event.target))) {
      show(current + 1);
      return;
    }
    if (Date.now() < suppressClickUntil) { return; }
    var screen = screens[current];
    if (!screen || !screen.classList.contains("page")) { return; }
    if (interactiveTarget(event.target)) { return; }
    var rect = screen.getBoundingClientRect();
    if (!rect || rect.width <= 0) { return; }
    var x = event.clientX;
    if (typeof x !== "number" || x <= 0) { x = event.pageX; }
    if (x - rect.left < rect.width / 2) { show(current - 1); }
    else { show(current + 1); }
  });
  if (jump) {
    jump.addEventListener("change", function(){
      var value = parseInt(jump.value, 10);
      if (!isNaN(value) && value >= 1 && value <= pages.length) { show(value); }
    });
  }
  document.addEventListener("touchstart", function(event){
    if (!event.touches || event.touches.length !== 1) { return; }
    touchX = event.touches[0].clientX;
    touchY = event.touches[0].clientY;
  }, {passive:true});
  document.addEventListener("touchend", function(event){
    if (touchX === null || !event.changedTouches || event.changedTouches.length !== 1) { return; }
    var dx = event.changedTouches[0].clientX - touchX;
    var dy = event.changedTouches[0].clientY - touchY;
    touchX = null;
    touchY = null;
    var screen = screens[current];
    if (!screen || !screen.classList.contains("page")) { return; }
    if (Math.abs(dx) < 36 || Math.abs(dx) < Math.abs(dy) * 1.2) { return; }
    suppressClickUntil = Date.now() + 500;
    if (dx < 0) { show(current + 1); }
    else { show(current - 1); }
  }, {passive:true});
  document.addEventListener("keydown", function(event){
    if (event.key === "ArrowRight") { show(current + 1); }
    if (event.key === "ArrowLeft") { show(current - 1); }
  });
  show(0);
})();
""".strip()


def shrink_reader_images(issues):
    '''Halve clean PNG panel images so the single file stays under 20 MB.'''
    import build_epub

    changed = False
    for issue in issues:
        for page in issue["pages"]:
            for panel in page["panels"]:
                image = panel.get("image")
                if not image:
                    continue
                match = re.fullmatch(
                    r"data:(image/png);base64,([A-Za-z0-9+/=]+)",
                    image,
                )
                if not match:
                    continue
                data = base64.b64decode(match.group(2))
                smaller = build_epub.shrink_png_fast(data)
                if smaller is None:
                    smaller = build_epub.shrink_png(data)
                if smaller is not None and len(smaller) < len(data):
                    panel["image"] = (
                        "data:image/png;base64,"
                        + base64.b64encode(smaller).decode("ascii")
                    )
                    changed = True
    return changed


def render_reader(issues):
    esc = lambda value: html.escape(str(value), quote=True)
    page_count = sum(len(issue["pages"]) for issue in issues)
    pages_word = "page" if page_count == 1 else "pages"
    out = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>The Book</title>",
        "<style>",
        CSS,
        "</style>",
        "</head>",
        "<body>",
        '<header class="reader-bar">',
        '<div class="reader-info">',
        f'<span id="page-count">{page_count} {pages_word}</span>',
        '<span id="page-position">Cover</span>',
        "</div>",
        '<nav class="reader-nav" aria-label="Reader controls">',
        '<button type="button" id="prev-page" aria-label="Previous page" disabled>Previous</button>',
        f'<button type="button" id="next-page" aria-label="Next page"'
        f'{"" if page_count else " disabled"}>Next</button>',
        '<div class="jump">',
        '<label for="page-jump">Jump to page</label>',
    ]
    if page_count == 0:
        out.append(
            '<select id="page-jump" disabled><option value="">No pages</option></select>'
        )
    else:
        out.append('<select id="page-jump" aria-label="Jump to page">')
        for number in range(1, page_count + 1):
            out.append(f'<option value="{number}">Page {number}</option>')
        out.append("</select>")
    out.extend(
        [
            "</div>",
            "</nav>",
            "</header>",
            "<main>",
            '<section class="cover" id="cover" data-screen="cover">',
            '<p class="cover-label">Cover</p>',
            "<h1>The Book</h1>",
        ]
    )
    if page_count == 0:
        out.append('<p class="cover-note">No pages yet.</p>')
    out.append("</section>")

    image_count = 0
    for issue in issues:
        if not issue["pages"]:
            continue
        out.append('<section class="issue">')
        if issue["title"]:
            out.append(f'<h2 class="issue-title">{esc(issue["title"])}</h2>')
        for page in issue["pages"]:
            number = page["reader_number"]
            out.append(f'<section class="page" data-page="{number}">')
            out.append(f'<h3 class="page-title">Page {number}</h3>')
            for note in page["notes"]:
                out.append(f'<p class="page-note">{esc(note)}</p>')
            for panel in page["panels"]:
                out.append('<article class="panel">')
                if panel.get("image"):
                    out.append("<figure>")
                    out.append(
                        f'<img src="{panel["image"]}" '
                        f'alt="Page {number} Panel {panel["number"]} art" '
                        'loading="lazy" decoding="async">'
                    )
                    image_count += 1
                    out.append("</figure>")
                else:
                    out.append(
                        '<p class="page-note">Panel art missing: '
                        'draft issue, image not drawn yet.</p>'
                    )
                if panel["lines"]:
                    out.append('<div class="panel-text">')
                    for line in panel["lines"]:
                        if re.match(r"^\s*-\s*Caption\b", line, re.I):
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
            out.append("</section>")
        out.append("</section>")

    out.extend(
        [
            '<section class="end" id="end" data-screen="end">',
            "<h2>End</h2>",
            "</section>",
            "</main>",
            "<script>",
            JAVASCRIPT,
            "</script>",
            "</body>",
            "</html>",
        ]
    )
    return "\n".join(out) + "\n", page_count, image_count


class _TagBalanceParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack = []
        self.problem = None

    def handle_starttag(self, tag, attrs):
        if self.problem or tag in VOID_HTML_TAGS:
            return
        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        return

    def handle_endtag(self, tag):
        if self.problem or tag in VOID_HTML_TAGS:
            return
        if not self.stack or self.stack[-1] != tag:
            self.problem = f"unexpected closing tag </{tag}>"
            return
        self.stack.pop()


def validate_html_document(text):
    """Return a plain fragment problem for generated HTML, or None."""
    _line_no, reason = first_text_problem(text, check_lines=False)
    if reason:
        return reason
    parser = _TagBalanceParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception:
        return "HTML parser failed"
    if parser.problem:
        return parser.problem
    if parser.stack:
        return f"unclosed tag <{parser.stack[-1]}>"
    return None


def write_output(root, output_path, data):
    if output_path.is_symlink() or has_symlink_component(root, output_path):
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
    if parent.is_symlink() or has_symlink_component(root, parent):
        raise OSError("parent folder is a symlink")
    if parent.exists():
        if not parent.is_dir():
            raise OSError("parent path is not a folder")
        if (parent.stat().st_mode & 0o222) == 0:
            raise PermissionError("folder is read-only")
    else:
        parent.mkdir(parents=True, exist_ok=True)
    safe_write.write_bytes(
        root, output_path, data, mode=mode, preserve_mode=False
    )


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = argument_problem(raw)
        if problem:
            fail(problem)
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/build_reader.py")
        return 0
    if argv:
        print(f"Error: unexpected argument '{argv[0][:80]}'")
        sys.exit(1)

    root = Path(".")
    issues = collect_issues(root)
    rendered, page_count, image_count = render_reader(issues)
    data = rendered.encode("utf-8")
    attempts = 0
    while len(data) > MAX_OUTPUT_BYTES and attempts < 4:
        if not shrink_reader_images(issues):
            break
        rendered, page_count, image_count = render_reader(issues)
        data = rendered.encode("utf-8")
        attempts += 1
    if len(data) > MAX_OUTPUT_BYTES:
        fail(
            f"build/reader.html would pass 20 MB "
            f"({len(data)} bytes)"
        )
    problem = validate_html_document(rendered)
    if problem:
        fail(f"build/reader.html is not valid HTML: {problem}")
    build_dir = root / "build"
    if build_dir.is_symlink() or has_symlink_component(root, build_dir):
        fail("cannot create build/ folder: build/ is a symlink")
    if build_dir.exists() and not build_dir.is_dir():
        fail("cannot create build/ folder: build is not a folder")
    try:
        write_output(root, OUTPUT_REL, data)
    except OSError as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        fail(f"cannot write build/reader.html: {reason or 'cannot write'}")
    pages_word = "page" if page_count == 1 else "pages"
    images_word = "image" if image_count == 1 else "images"
    print(
        f"Built build/reader.html: {page_count} {pages_word}, "
        f"{image_count} {images_word}, {len(data)} bytes"
    )


if __name__ == "__main__":
    main()
