#!/usr/bin/env python3
"""Check that every scripted panel has art and every art file belongs to one.

Naming follows panels/README.md and scripts/ci_check.py:
issue-NN_pPP_<stage>.<ext> (for example issue-01_p03_inks.png).
PP is the panel number in reading order across the issue (1-based:
Page 1 Panel 1 = p01, Page 1 Panel 2 = p02, Page 2 Panel 1 = p03).
Stage is pencils, inks, colors or flats. Any one image per panel is enough.
When a script says "Status: final", every panel also needs a colors image.
"""
import re
import sys
from pathlib import Path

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
PANEL_FILE_RE = re.compile(
    r"^issue-(\d{2})_p(\d{2,3})_(pencils|inks|colors|flats)\.[a-z]+$"
)
PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+(\d+)\s*$")
STATUS_FINAL_RE = re.compile(r"^Status:\s*final\b", re.M | re.I)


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
