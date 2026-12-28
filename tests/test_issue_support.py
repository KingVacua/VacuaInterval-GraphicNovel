"""Shared support-file writer for throwaway issue fixtures in tests."""

import json
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import panel_spec  # noqa: E402


def _install_script_code_cache():
    """Reuse compiled code for copied scripts across temp fixtures in this process."""
    builtins_module = __import__("builtins")
    if getattr(builtins_module, "_vacua_test_code_cache", None) is not None:
        return
    import importlib.abc
    import importlib.util

    state = {"cache": {}}
    builtins_module._vacua_test_code_cache = state

    class _Loader(importlib.abc.Loader):
        def __init__(self, path, rel):
            self.path = path
            self.rel = rel

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            data = self.path.read_bytes()
            key = (self.rel, data)
            code = state["cache"].get(key)
            if code is None:
                code = compile(data, self.rel, "exec")
                state["cache"][key] = code
            module.__file__ = str(self.path)
            exec(code, module.__dict__)

    class _Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if "." in fullname or path is not None:
                return None
            for entry in sys.path:
                if not entry:
                    continue
                folder = Path(entry)
                if folder.name != "scripts":
                    continue
                candidate = folder / f"{fullname}.py"
                if not candidate.is_file():
                    continue
                loader = _Loader(candidate, f"scripts/{fullname}.py")
                return importlib.util.spec_from_loader(
                    fullname, loader, origin=str(candidate)
                )
            return None

    sys.meta_path.insert(0, _Finder())


_install_script_code_cache()


class ScriptResult:
    def __init__(self, args, returncode, stdout, stderr):
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def run_python_script(script, cwd, args=(), env=None):
    """Run a real script with the cwd, argv, env and output a child would see."""
    import contextlib
    import io
    import os
    import runpy
    import traceback

    script = Path(script)
    out = io.StringIO()
    err = io.StringIO()
    code = 0
    old_cwd = os.getcwd()
    old_argv = sys.argv
    old_path = list(sys.path)
    old_dont_write = sys.dont_write_bytecode
    old_env = os.environ.copy()

    def purge_scripts_modules():
        for name, module in list(sys.modules.items()):
            filename = getattr(module, "__file__", None)
            if not filename:
                continue
            try:
                parent = Path(filename).resolve().parent
            except (OSError, RuntimeError):
                continue
            if parent.name == "scripts":
                sys.modules.pop(name, None)

    purge_scripts_modules()
    try:
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        os.chdir(str(cwd))
        sys.argv = [str(script), *args]
        sys.path.insert(0, str(script.resolve().parent))
        sys.dont_write_bytecode = True
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                runpy.run_path(str(script), run_name="__main__")
            except SystemExit as exc:
                if exc.code is None:
                    code = 0
                elif isinstance(exc.code, int):
                    code = exc.code
                else:
                    err.write(f"{exc.code}\n")
                    code = 1
            except BaseException:
                traceback.print_exc(file=err)
                code = 1
    finally:
        purge_scripts_modules()
        os.environ.clear()
        os.environ.update(old_env)
        sys.argv = old_argv
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_dont_write
        try:
            os.chdir(old_cwd)
        except OSError:
            pass
    return ScriptResult(
        [str(script), *args], code, out.getvalue(), err.getvalue()
    )

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")
WORD_RE = re.compile(r"[A-Za-z]+")
SHOTS = ("wide", "close", "medium")
ANGLES = "eye level"
LENSES = {"wide": "24mm", "close": "85mm", "medium": "50mm"}


def parse_panels(script):
    panels = []
    current = None
    for line in script.splitlines():
        if PAGE_RE.match(line):
            current = None
            continue
        if PANEL_RE.match(line):
            current = {
                "id": f"p{len(panels) + 1:02d}",
                "fields": {},
            }
            panels.append(current)
            continue
        if current is not None:
            match = FIELD_RE.match(line)
            if match:
                label = match.group(1).strip().lower()
                current["fields"].setdefault(label, []).append(
                    match.group(2).strip()
                )
    return panels


def frame_word(panel, index):
    for values in panel["fields"].values():
        for word in WORD_RE.findall(" ".join(values).lower()):
            if len(word) >= 3 and word not in {
                "the", "and", "for", "with", "from", "that", "this",
                "test", "only", "fake", "panel", "page", "shot", "action",
                "notes", "art", "caption", "dialogue", "framing",
            }:
                return word
    return f"fixture{index}"


def make_png(width, height):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    raw = (b"\x00" + b"\x00" * width) * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def write_support(root, issue, script_text):
    root = Path(root)
    panels = parse_panels(script_text)
    try:
        specs = panel_spec.issue_panels_text(script_text)
    except ValueError:
        specs = []
    if specs:
        panel_dir = root / "panels" / issue
        panel_dir.mkdir(parents=True, exist_ok=True)
        for spec in specs:
            index = spec["index"]
            (panel_dir / f"{issue}_p{index:02d}_inks.png").write_bytes(
                make_png(spec["width"], spec["height"])
            )
    poses_records = []
    briefs = []
    reviews = []
    for index, panel in enumerate(panels, start=1):
        panel_id = panel["id"]
        action = " ".join(panel["fields"].get("action", [])) or "fixture"
        word = frame_word(panel, index)
        shot = SHOTS[(index - 1) % len(SHOTS)]
        poses_records.append(
            {
                "panel": panel_id,
                "action": action,
                "figures": [],
                "result": "pass",
                "reviewer": "Fixture Reviewer",
                "date": "2026-12-25",
                "note": "Fixture review pass.",
            }
        )
        briefs.append(
            {
                "panel": panel_id,
                "essentials": action,
                "essences": {
                    "emotion": "steady",
                    "body_signal": "still",
                    "sensory": "quiet",
                },
                "vibes": {
                    "light": "daylight",
                    "weather": "clear",
                    "palette": ["grey", "blue", "white"],
                    "texture": "flat",
                    "sound": "quiet",
                },
                "depths": {
                    "foreground": f"{word} foreground {panel_id}",
                    "middle_ground": f"{word} middle {panel_id}",
                    "background": f"{word} background {panel_id}",
                },
                "continuity_carry": "fixture carry",
                "uniformity": 5,
                "world_state": {
                    "condition": "Healthy",
                    "pain": 0,
                    "fatigue": 0,
                },
            }
        )
        reviews.append(
            {
                "panel": panel_id,
                "shot": shot,
                "angle": ANGLES,
                "lens": LENSES[shot],
                "proportions": "pass",
                "anatomy_notes": "Fixture proportions and anatomy pass.",
                "camera_notes": "Fixture camera pass.",
                "result": "pass",
                "reviewer": "Fixture Reviewer",
                "date": "2026-12-25",
            }
        )
    poses_path = root / "poses" / f"{issue}.json"
    scenes_path = root / "scenes" / f"{issue}.json"
    review_path = root / "docs" / "art-review" / f"{issue}.json"
    poses_path.parent.mkdir(parents=True, exist_ok=True)
    scenes_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.parent.mkdir(parents=True, exist_ok=True)
    poses_path.write_text(
        json.dumps({"issue": issue, "records": poses_records}, indent=2) + "\n",
        encoding="utf-8",
    )
    scenes_path.write_text(
        json.dumps({"issue": issue, "briefs": briefs}, indent=2) + "\n",
        encoding="utf-8",
    )
    review_path.write_text(
        json.dumps(
            {
                "issue": issue,
                "direction_rules": "cinematic-direction.md",
                "records": reviews,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
