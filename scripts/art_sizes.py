#!/usr/bin/env python3
"""Write the exact art pixel sizes for each issue from the print rules.

Usage:
  python scripts/art_sizes.py
  python scripts/art_sizes.py issue-01
  python scripts/art_sizes.py --issue issue-01
  python scripts/art_sizes.py --help

For each issue this writes build/art-sizes/<issue>.md. Every page line and
every panel line gives the size with bleed, the size without bleed and the
safe-margin box in pixels. The numbers come from print_check and page_proof,
the same modules the print checks and page proofs use, so a change to the
print rules changes this file. It writes only under build/, follows no
symlinks and changes no book, gate or art file.
"""
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

REQUIRED_SCRIPTS = (
    "panel_spec.py",
    "publish_check.py",
    "build_pdf.py",
    "print_check.py",
    "page_proof.py",
    "page_plan_check.py",
    "spread_check.py",
    "layout_sheet.py",
    "lfs_check.py",
    "timeout_guard.py",
)


def _has_symlink_parent(base, path):
    try:
        if Path(base).is_symlink():
            return True
        current = Path(base)
        for part in Path(path).parts[len(Path(base).parts):]:
            current = current / part
            if current.is_symlink():
                return True
    except OSError:
        return True
    return False


def precheck_import_scripts():
    for name in REQUIRED_SCRIPTS:
        path = SCRIPT_DIR / name
        rel = f"scripts/{name}"
        if _has_symlink_parent(SCRIPT_DIR, path):
            print(
                f"Error: {rel}: path is a symlink; refusing to read outside "
                "the repo"
            )
            raise SystemExit(1)
        if not path.exists():
            print(f"Error: {rel} is not found")
            raise SystemExit(1)
        if not path.is_file():
            print(f"Error: {rel}: not a regular file")
            raise SystemExit(1)
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            print(
                f"Error: {rel}: cannot read: {exc.strerror or 'cannot read'}"
            )
            raise SystemExit(1) from None
        if (mode & 0o444) == 0:
            print(f"Error: {rel}: cannot read: permission denied")
            raise SystemExit(1)
        if (mode & 0o111) == 0:
            print(f"Error: {rel} is not executable")
            raise SystemExit(1)


precheck_import_scripts()

try:
    import page_proof  # noqa: E402
    import panel_spec  # noqa: E402
    import print_check  # noqa: E402
except ModuleNotFoundError as exc:
    missing = getattr(exc, "name", "") or "helper"
    print(f"Error: scripts/{missing}.py is not found")
    raise SystemExit(1) from None
except BaseException as exc:
    print("Error: scripts: cannot load helper: " + exc.__class__.__name__)
    raise SystemExit(1) from None

try:
    import publish_check  # noqa: E402
except BaseException:
    print("Error: scripts/publish_check.py: cannot load helper")
    raise SystemExit(1) from None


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


def fmt_number(value):
    text = f"{float(value):.12f}".rstrip("0").rstrip(".")
    return text or "0"


def parse_args(argv):
    raw_issue = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--help":
            print("Usage: python scripts/art_sizes.py [issue]")
            print("Options:")
            print("  --issue ISSUE  write sizes for one issue")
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


def preflight_rules(root):
    try:
        print_check.load_print_rules(root, include_values=True)
        page_proof.load_panel_rules(root, include_values=True)
    except print_check.PrintError as exc:
        raise Refusal(plain_text(exc)) from None
    except page_proof.ProofError as exc:
        raise Refusal(plain_text(exc)) from None


def art_folder_rel():
    return Path("build") / "art-sizes"


def report_children(root):
    folder_rel = art_folder_rel()
    if panel_spec.has_symlink_component(root, folder_rel):
        raise Refusal(
            "cannot write build/art-sizes: path is a symlink; refusing to "
            "write through it"
        )
    folder = root / folder_rel
    if not folder.exists():
        return []
    if not folder.is_dir():
        raise Refusal("cannot write build/art-sizes: path is not a folder")
    if panel_spec.is_unreadable_dir(folder):
        raise Refusal(
            "cannot write build/art-sizes: cannot read folder: permission "
            "denied"
        )
    try:
        return sorted(folder.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise Refusal(
            f"cannot write build/art-sizes: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        ) from None


def clean_stale_temps(root):
    folder_rel = art_folder_rel()
    for child in report_children(root):
        if not (child.name.startswith(".") and child.name.endswith(".tmp")):
            continue
        shown = (folder_rel / child.name).as_posix()
        if child.is_symlink() or not child.is_file():
            raise Refusal(
                f"cannot clean stale temp {shown}: not a regular file"
            )
        try:
            child.unlink()
        except OSError as exc:
            raise Refusal(
                f"cannot clean stale temp {shown}: "
                f"{exc.strerror or 'cannot remove'}"
            ) from None


def remove_report_files(root, keep=()):
    folder_rel = art_folder_rel()
    keep_names = set(keep)
    folder = root / folder_rel
    removed = False
    for child in report_children(root):
        if not child.name.endswith(".md"):
            continue
        if child.name in keep_names:
            continue
        shown = (folder_rel / child.name).as_posix()
        if child.is_symlink():
            raise Refusal(
                f"cannot write {shown}: path is a symlink; refusing to "
                "write through it"
            )
        if not child.is_file():
            raise Refusal(
                f"cannot write {shown}: path is not a regular file"
            )
        try:
            child.unlink()
            removed = True
        except OSError as exc:
            raise Refusal(
                f"cannot remove stale report {shown}: "
                f"{exc.strerror or 'cannot remove'}"
            ) from None
    if removed and folder.exists():
        try:
            if not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass


def stage_and_swap_reports(root, items):
    items = list(items)
    for rel, _text in items:
        check_file(root, rel)
    clean_stale_temps(root)
    staged = []
    backups = {}
    replaced = []
    current_rel = items[0][0] if items else None
    try:
        for rel, text in items:
            current_rel = rel
            path = root / rel
            parent = path.parent
            parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path not in backups:
                try:
                    backups[path] = path.read_bytes()
                except OSError:
                    backups[path] = None
            else:
                backups.setdefault(path, None)
            handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            )
            temp_path = Path(handle.name)
            staged.append((temp_path, path, rel))
            try:
                handle.write(text)
            finally:
                handle.close()
            os.chmod(temp_path, 0o644)
        for index, (temp_path, path, rel) in enumerate(staged):
            current_rel = rel
            os.replace(temp_path, path)
            staged[index] = (None, path, rel)
            replaced.append((path, backups.get(path)))
    except OSError as exc:
        for path, old in reversed(replaced):
            try:
                if old is None:
                    if path.exists():
                        path.unlink()
                else:
                    path.write_bytes(old)
            except OSError:
                pass
        shown = current_rel.as_posix() if current_rel else "build/art-sizes"
        raise Refusal(
            f"cannot write {shown}: {exc.strerror or 'write failed'}"
        ) from None
    finally:
        for temp_path, _path, _rel in staged:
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


def format_sizes(issue):
    root = Path.cwd()
    try:
        print_rules = print_check.load_print_rules(root, include_values=True)
        panel_rules = page_proof.load_panel_rules(
            root, include_values=True
        )
    except (print_check.PrintError, page_proof.ProofError) as exc:
        raise Refusal(plain_text(exc)) from None
    limits = print_check.image_limits(print_rules)
    ppi = limits["ppi"]
    full_w = limits["full_w_px"]
    full_h = limits["full_h_px"]
    trim_w = limits["trim_w_px"]
    trim_h = limits["trim_h_px"]
    margin_in = page_proof.margin_inches(panel_rules, limits["trim_w_in"])
    margin_px = print_check.required_pixels(margin_in, ppi)
    safe_w = max(0, trim_w - 2 * margin_px)
    safe_h = max(0, trim_h - 2 * margin_px)
    page_line = (
        f"with bleed {full_w} x {full_h} pixels; "
        f"without bleed {trim_w} x {trim_h} pixels; "
        f"safe-margin box {safe_w} x {safe_h} pixels"
    )
    lines = [
        f"# Art sizes: {issue}",
        "",
        f"Rules: spec/print_rules.json at {fmt_number(ppi)} ppi with "
        f"{fmt_number(limits['bleed_in'])} in bleed; "
        f"spec/panel_rules.json safe margin is {fmt_number(margin_in)} in "
        f"({margin_px} pixels on each side).",
        f"Page: {page_line}.",
    ]
    try:
        shown, _plan_pages, proof_pages, _print_rules, _panel_rules = (
            page_proof.build_model(root, issue)
        )
    except page_proof.ProofError as exc:
        raise Refusal(plain_text(exc)) from None
    if not proof_pages:
        lines.append(
            f"No pages or panels in {shown}: nothing to size for this issue."
        )
        return "\n".join(lines) + "\n"
    for page in proof_pages:
        number = page["number"]
        lines.append(f"Page {number}: {page_line}.")
        for panel in page["panels"]:
            panel_number = panel["panel"]
            panel_id = panel.get("script_id") or f"p{panel_number:02d}"
            width_px = panel.get("width_px")
            height_px = panel.get("height_px")
            if width_px is None or height_px is None:
                lines.append(
                    f"Panel {panel_number} ({panel_id}): "
                    f"{shown}: Page {number} Panel {panel_number} has no "
                    "pixel size."
                )
                continue
            lines.append(
                f"Panel {panel_number} ({panel_id}): panel image "
                f"{int(width_px)} x {int(height_px)} pixels; page {page_line}."
            )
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
        folder_rel = art_folder_rel()
        check_folder(root, folder_rel)
        current_names = {f"{issue}.md" for issue in issues}
        if raw_issue is None:
            keep_names = current_names
        else:
            keep_names = {
                f"{name}.md" for name in discover_issue_names(root)
            }
        report_children(root)
        for issue in issues:
            rel = folder_rel / f"{issue}.md"
            check_file(root, rel)
        clean_stale_temps(root)
        try:
            preflight_rules(root)
            if not issues:
                remove_report_files(root)
                print("OK: no issues to size")
                return 0
            items = []
            for issue in issues:
                text = format_sizes(issue)
                rel = folder_rel / f"{issue}.md"
                items.append((rel, text))
        except Refusal:
            remove_report_files(root)
            raise
        stage_and_swap_reports(root, items)
        remove_report_files(root, keep=keep_names)
        for issue in issues:
            print(f"Wrote build/art-sizes/{issue}.md")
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
