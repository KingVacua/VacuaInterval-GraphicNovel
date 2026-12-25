"""Shared support-file writer for throwaway issue fixtures in tests."""

import json
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import panel_spec  # noqa: E402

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
