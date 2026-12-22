#!/usr/bin/env python3
"""Write one plain shipping report for every issue.

Usage:
  python scripts/ship_status.py
  python scripts/ship_status.py issue-01
  python scripts/ship_status.py --issue issue-01
  python scripts/ship_status.py --help

For every issue this runs the existing checks: page plan, panel spec, page
images and print sizes, spreads, PDF, print handoff and publish. It writes
build/ship-status.md with one line per issue: "SHIP: issue-01 ready" or
"SHIP: issue-01 not ready". Each blocker line starts with the issue name,
names the exact file and gives the exact number needed. When the repository
has no issues the report is one line: "SHIP: no issues".

It writes only under build/, follows no symlinks and changes no book, gate,
script, canon or art file.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402
import publish_check  # noqa: E402

ITEM_RE = re.compile(
    r"^(?:script|panel spec|dialogue budget|page images|pages|print rules|"
    r"lettering|canon references|canon|backup): (?:not ready|unknown): (.*)$"
)
PAGE_RE = re.compile(r"^pages/(?P<issue>issue-[0-9]+)/(?P<name>[^/:]+): (?P<rest>.*)$")
NO_BLEED_RE = re.compile(
    r"^no bleed area: image is ([0-9]+) x ([0-9]+) pixels, needs at least "
    r"([0-9]+) x ([0-9]+) pixels for ([0-9.]+) in bleed on each side at "
    r"([0-9.]+) ppi$"
)
PIXEL_RE = re.compile(
    r"^pixel size does not reach the required ([0-9.]+) pixels per inch "
    r"\(ppi\) at the page size: image is ([0-9]+) x ([0-9]+) pixels, needs "
    r"at least ([0-9]+) x ([0-9]+) pixels for ([0-9.]+) x ([0-9.]+) in$"
)
SHAPE_RE = re.compile(
    r"^sides do not match the page shape: image is ([0-9]+) x ([0-9]+) "
    r"pixels, page shape is ([0-9.]+) x ([0-9.]+) in$"
)


class Refusal(Exception):
    """One plain refusal line."""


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


def parse_args(argv):
    raw_issue = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--help":
            print("Usage: python scripts/ship_status.py [issue]")
            print("Options:")
            print("  --issue ISSUE  write the report for one issue")
            print("  --help         show this help")
            raise SystemExit(0)
        if arg == "--issue":
            if index + 1 >= len(argv):
                raise Refusal("--issue needs an issue name")
            if raw_issue is not None:
                raise Refusal("give an issue name only once")
            raw_issue = argv[index + 1]
            index += 2
            continue
        if arg.startswith("--issue="):
            if raw_issue is not None:
                raise Refusal("give an issue name only once")
            raw_issue = arg.split("=", 1)[1]
            index += 1
            continue
        if arg.startswith("-"):
            raise Refusal(f"unknown option '{arg}'")
        if raw_issue is not None:
            raise Refusal("give an issue name only once")
        raw_issue = arg
        index += 1
    return raw_issue


def check_folder(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise Refusal(f"cannot write {shown}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_dir():
            raise Refusal(f"cannot write {shown}: path is not a folder")
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise Refusal(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise Refusal(f"cannot write {shown}: folder is read-only")
        return
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            raise Refusal(
                f"cannot write {shown}: parent path is not a folder"
            )
        try:
            mode = parent.stat().st_mode
        except OSError as exc:
            raise Refusal(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise Refusal(f"cannot write {shown}: folder is read-only")
        return
    try:
        mode = root.stat().st_mode
    except OSError:
        mode = 0
    if (mode & 0o222) == 0:
        raise Refusal(f"cannot write {shown}: folder is read-only")


def check_file(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            f"cannot write {shown}: path is a symlink; refusing to write "
            "through it"
        )
    if not panel_spec.is_within(root, root / rel):
        raise Refusal(f"cannot write {shown}: path is outside the repository")
    path = root / rel
    if path.exists():
        if not path.is_file():
            raise Refusal(f"cannot write {shown}: path is not a regular file")
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise Refusal(
                f"cannot write {shown}: {exc.strerror or 'cannot stat'}"
            ) from None
        if (mode & 0o222) == 0:
            raise Refusal(f"cannot write {shown}: file is read-only")
    check_folder(root, rel.parent)


def write_text_atomic(root, rel, text):
    check_file(root, rel)
    path = root / rel
    parent = path.parent
    temp_path = None
    try:
        parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        )
        temp_path = Path(handle.name)
        try:
            handle.write(text)
        finally:
            handle.close()
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        raise Refusal(
            f"cannot write {rel.as_posix()}: {exc.strerror or 'write failed'}"
        ) from None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def discover_issue_names(root):
    rel = Path("script")
    if panel_spec.has_symlink_component(root, rel):
        raise Refusal(
            "script: path is a symlink; refusing to read outside the repo"
        )
    script_dir = root / rel
    if not script_dir.exists():
        return []
    if not script_dir.is_dir():
        raise Refusal("script/: not a folder")
    try:
        entries = sorted(script_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise Refusal(
            f"script/: cannot read folder: {exc.strerror or 'cannot read'}"
        ) from None
    issues = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            raise Refusal(
                f"script/{entry.name}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not entry.is_dir():
            continue
        script_rel = Path("script") / entry.name / "script.md"
        if panel_spec.has_symlink_component(root, script_rel):
            raise Refusal(
                f"{script_rel.as_posix()}: path is a symlink; refusing to "
                "read outside the repo"
            )
        if (root / script_rel).is_file():
            issues.append(entry.name)
    return sorted(issues, key=publish_check.issue_sort_key)


def run_tool(root, script, args, timeout=180):
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, str(root / "scripts" / script), *args]
    try:
        return subprocess.run(
            command,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return None


def output_lines(result, prefixes):
    if result is None:
        return []
    lines = []
    for raw in result.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(line.startswith(prefix) for prefix in prefixes):
            lines.append(line)
    return lines


def belongs_to_issue(issue, line):
    found = re.findall(r"issue-[0-9]+", line)
    return not found or issue in found


def blocker_from_raw(issue, raw):
    line = plain_text(raw)
    if not line:
        return None
    changed = True
    while changed:
        changed = False
        for prefix in ("Error: ", "Warning: ", "FAIL: "):
            if line.startswith(prefix):
                line = line[len(prefix):].strip()
                changed = True
    if ": FAIL: " in line:
        line = line.split(": FAIL: ", 1)[1].strip()
    match = ITEM_RE.match(line)
    if match:
        line = match.group(1).strip()
    if not line:
        return None
    if line.startswith("Result:"):
        return None
    page = PAGE_RE.match(line)
    if page:
        page_issue = page.group("issue")
        name = page.group("name")
        rest = page.group("rest").strip()
        bleed = NO_BLEED_RE.match(rest)
        if bleed:
            width, height, need_w, need_h, bleed_in, ppi = bleed.groups()
            return (
                f"{page_issue}: {name} is {width} x {height} pixels; needs at "
                f"least {need_w} x {need_h} pixels for {bleed_in} in bleed at "
                f"{ppi} ppi"
            )
        pixel = PIXEL_RE.match(rest)
        if pixel:
            ppi, width, height, need_w, need_h, trim_w, trim_h = (
                pixel.groups()
            )
            return (
                f"{page_issue}: {name} is {width} x {height} pixels; needs at "
                f"least {need_w} x {need_h} pixels for {trim_w} x {trim_h} in "
                f"at {ppi} ppi"
            )
        shape = SHAPE_RE.match(rest)
        if shape:
            width, height, trim_w, trim_h = shape.groups()
            return (
                f"{page_issue}: {name} is {width} x {height} pixels; page "
                f"shape is {trim_w} x {trim_h} in"
            )
        return f"{page_issue}: {name}: {plain_text(rest)}"
    if line.startswith(f"{issue}:"):
        return line
    return f"{issue}: {line}"


def is_missing_pages_line(issue, line):
    if f"pages/{issue}" not in line:
        return False
    return "is not found" in line or "folder is missing" in line


def collect_blockers(issue, raws):
    blockers = []
    seen = set()
    for raw in raws:
        line = blocker_from_raw(issue, raw)
        if not line:
            continue
        if line in seen:
            continue
        seen.add(line)
        blockers.append(line)
    missing = [
        line for line in blockers if is_missing_pages_line(issue, line)
    ]
    if len(missing) > 1:
        best = next(
            (
                line
                for line in missing
                if re.search(r"[0-9]+/[0-9]+ page images", line)
            ),
            missing[0],
        )
        result = []
        placed = False
        for line in blockers:
            if is_missing_pages_line(issue, line):
                if not placed:
                    result.append(best)
                    placed = True
                continue
            result.append(line)
        blockers = result
    return blockers


def run_issue_checks(root, issue, global_raw):
    raws = [line for line in global_raw if belongs_to_issue(issue, line)]
    panel_result = run_tool(root, "panel_spec.py", ["--sheet", issue])
    panel_ok = panel_result is not None and panel_result.returncode == 0
    if not panel_ok:
        if panel_result is None:
            raws.append(f"Error: scripts/panel_spec.py did not finish")
        else:
            raws.extend(output_lines(panel_result, ("Error:",)))
            if panel_result.returncode != 0 and not output_lines(
                panel_result, ("Error:",)
            ):
                raws.append(
                    f"Error: scripts/panel_spec.py exited "
                    f"{panel_result.returncode}"
                )
    print_args = ["--sheet", issue] if panel_ok else []
    print_args.append(f"pages/{issue}")
    print_result = run_tool(root, "print_check.py", print_args)
    if print_result is None:
        raws.append("Error: scripts/print_check.py did not finish")
    else:
        for line in output_lines(print_result, ("Error:", "Warning:")):
            if f"pages/{issue}/" in line:
                raws.append(line)
        if print_result.returncode != 0 and not any(
            f"pages/{issue}/" in line for line in raws
        ):
            fallback = output_lines(print_result, ("Error:",))
            if fallback:
                raws.extend(fallback)
            else:
                raws.append(
                    f"Error: scripts/print_check.py exited "
                    f"{print_result.returncode}"
                )
    pdf_result = run_tool(root, "build_pdf.py", ["--issue", issue])
    if pdf_result is None:
        raws.append("Error: scripts/build_pdf.py did not finish")
    elif pdf_result.returncode != 0:
        lines = output_lines(pdf_result, ("Error:",))
        raws.extend(
            lines
            or [f"Error: scripts/build_pdf.py exited {pdf_result.returncode}"]
        )
    else:
        pdf_check = run_tool(root, "pdf_check.py", ["--issue", issue])
        if pdf_check is None:
            raws.append("Error: scripts/pdf_check.py did not finish")
        elif pdf_check.returncode != 0:
            lines = output_lines(pdf_check, ("Error:", "FAIL:"))
            raws.extend(
                lines
                or [f"Error: scripts/pdf_check.py exited {pdf_check.returncode}"]
            )
    handoff_result = run_tool(
        root, "print_handoff.py", ["--issue", issue]
    )
    if handoff_result is None:
        raws.append("Error: scripts/print_handoff.py did not finish")
    elif handoff_result.returncode != 0:
        lines = output_lines(handoff_result, ("Error:",))
        raws.extend(
            lines
            or [
                "Error: scripts/print_handoff.py exited "
                f"{handoff_result.returncode}"
            ]
        )
    else:
        handoff_check = run_tool(
            root, "handoff_check.py", ["--issue", issue]
        )
        if handoff_check is None:
            raws.append("Error: scripts/handoff_check.py did not finish")
        elif handoff_check.returncode != 0:
            lines = output_lines(handoff_check, ("Error:", "FAIL:"))
            raws.extend(
                lines
                or [
                    "Error: scripts/handoff_check.py exited "
                    f"{handoff_check.returncode}"
                ]
            )
    publish_result = run_tool(root, "publish_check.py", [issue])
    if publish_result is None:
        raws.append("Error: scripts/publish_check.py did not finish")
    else:
        for raw in publish_result.stdout.splitlines():
            line = raw.strip()
            if not line:
                continue
            if ": FAIL: " in line or line.startswith("Error:"):
                raws.append(line)
        if publish_result.returncode != 0 and not any(
            line.startswith("Error:") or ": FAIL: " in line
            for line in publish_result.stdout.splitlines()
        ):
            raws.append(
                f"Error: scripts/publish_check.py exited "
                f"{publish_result.returncode}"
            )
    return collect_blockers(issue, raws)


def build_report(root, issues):
    if not issues:
        return "SHIP: no issues\n"
    global_raw = []
    plan_result = run_tool(root, "page_plan_check.py", [])
    if plan_result is None:
        global_raw.append("Error: scripts/page_plan_check.py did not finish")
    else:
        global_raw.extend(
            output_lines(plan_result, ("FAIL:", "Error:"))
        )
        if plan_result.returncode != 0 and not output_lines(
            plan_result, ("FAIL:", "Error:")
        ):
            global_raw.append(
                f"Error: scripts/page_plan_check.py exited "
                f"{plan_result.returncode}"
            )
    spread_result = run_tool(root, "spread_check.py", [])
    if spread_result is None:
        global_raw.append("Error: scripts/spread_check.py did not finish")
    else:
        global_raw.extend(
            output_lines(spread_result, ("FAIL:", "Error:"))
        )
        if spread_result.returncode != 0 and not output_lines(
            spread_result, ("FAIL:", "Error:")
        ):
            global_raw.append(
                f"Error: scripts/spread_check.py exited "
                f"{spread_result.returncode}"
            )
    lines = []
    for issue in issues:
        blockers = run_issue_checks(root, issue, global_raw)
        if blockers:
            lines.append(f"SHIP: {issue} not ready")
            lines.extend(blockers)
        else:
            lines.append(f"SHIP: {issue} ready")
    return "\n".join(lines) + "\n"


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        raw_issue = parse_args(args)
        root = Path.cwd()
        if raw_issue is None:
            issues = discover_issue_names(root)
        else:
            try:
                issues = publish_check.select_issues(root, raw_issue)
            except publish_check.PublishError as exc:
                raise Refusal(plain_text(exc)) from None
        publish_check.validate_build_guard(root)
        rel = Path("build") / "ship-status.md"
        check_file(root, rel)
        report = build_report(root, issues)
        write_text_atomic(root, rel, report)
        print("Wrote build/ship-status.md")
        return 0
    except Refusal as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except SystemExit:
        raise
    except Exception as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
