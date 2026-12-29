"""Tests for scripts/art_intake.py, the safe drawn panel intake tool."""

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GUARD_SOURCE = '''\
import socket


def _blocked(*args, **kwargs):
    raise OSError("network use is blocked")


socket.getaddrinfo = _blocked
socket.create_connection = _blocked
_original_socket = socket.socket


class _BlockedSocket(_original_socket):
    def connect(self, *args, **kwargs):
        raise OSError("network use is blocked")

    def connect_ex(self, *args, **kwargs):
        raise OSError("network use is blocked")


socket.socket = _BlockedSocket
'''
SCRIPT = """# Issue 02: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 1
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. This is fake test text, not story text and not canon.

## Page 1
### Panel 1
- Shot / framing: Wide. TEST FIXTURE ONLY fake shot one.
- Action: TEST FIXTURE ONLY fake action one.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY.

### Panel 2
- Shot / framing: Wide. TEST FIXTURE ONLY fake shot two.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY.

## Continuity checks
- [ ] TEST FIXTURE ONLY.
"""
WIDTH = 1632
HEIGHT = 1224


def make_png(width, height, value=0):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    row = b"\x00" + bytes([value]) * width
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def make_brief(panel_id, action):
    return {
        "panel": panel_id,
        "essentials": (
            "Wide at high, 35mm lens. Location: Test deck at dawn. "
            f"Action: {action} Feeling: resolve, shown in jaw set."
        ),
        "essences": {
            "emotion": "resolve",
            "body_signal": "jaw set",
            "sensory": "cold deck wind",
        },
        "vibes": {
            "light": "one work lamp",
            "weather": "cold dawn",
            "palette": ["blue-grey", "wet green", "amber"],
            "texture": "damp concrete",
            "sound": "wind",
        },
        "depths": {
            "foreground": f"TEST FIXTURE ONLY {panel_id} foreground",
            "middle_ground": f"TEST FIXTURE ONLY {panel_id} middle ground",
            "background": f"TEST FIXTURE ONLY {panel_id} background",
        },
        "continuity_carry": "TEST FIXTURE ONLY carry.",
        "uniformity": 5,
        "world_state": {"condition": "Healthy", "pain": 1, "fatigue": 2},
    }


class TestArtIntake(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="art-intake-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        shutil.copytree(
            REPO / "scripts",
            self.repo / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO / "spec", self.repo / "spec")
        (self.repo / "docs" / "art-review").mkdir(parents=True)
        shutil.copy2(
            REPO / "docs" / "SERIES-BIBLE.md",
            self.repo / "docs" / "SERIES-BIBLE.md",
        )
        issue_dir = self.repo / "script" / "issue-02"
        issue_dir.mkdir(parents=True)
        (issue_dir / "script.md").write_text(SCRIPT, encoding="utf-8")
        (self.repo / "panels" / "issue-02").mkdir(parents=True)
        (self.repo / "scenes").mkdir()
        (self.repo / "poses").mkdir()
        (self.repo / "scenes" / "issue-02.json").write_text(
            json.dumps(
                {
                    "issue": "issue-02",
                    "rules": "scene-engine.md",
                    "briefs": [
                        make_brief("p01", "The crew rakes the pour."),
                        make_brief("p02", "The crew lifts the beam."),
                    ],
                }
            ),
            encoding="utf-8",
        )
        reviews = []
        poses = []
        for panel_id, page in (("p01", 1), ("p02", 1)):
            reviews.append(
                {
                    "panel": panel_id,
                    "page": page,
                    "script_shot": "Wide. TEST FIXTURE ONLY.",
                    "shot": "wide",
                    "angle": "high",
                    "lens": "35mm",
                    "proportions": "unset",
                    "anatomy_notes": (
                        "unset: panel art not drawn; proportion and anatomy "
                        "review pending?"
                    ),
                    "camera_notes": "Wide high 35mm.",
                    "reviewer": "unset",
                    "date": "unset",
                    "result": "unset",
                    "staging": "Wide at high on the test deck at dawn.",
                    "redraw": False,
                }
            )
            poses.append(
                {
                    "panel": panel_id,
                    "figures": [],
                    "action": "panel action",
                    "result": "unset",
                    "note": "Action: panel action.",
                    "reviewer": "unset",
                    "date": "unset",
                }
            )
        self.review_path = self.repo / "docs" / "art-review" / "issue-02.json"
        self.pose_path = self.repo / "poses" / "issue-02.json"
        self.review_path.write_text(
            json.dumps(
                {
                    "issue": "issue-02",
                    "rules": "cinematic-rules.md",
                    "records": reviews,
                },
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )
        self.pose_path.write_text(
            json.dumps(
                {
                    "issue": "issue-02",
                    "rules": "body-pose-rules.md",
                    "records": poses,
                },
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
        )
        self.sidecar_path = self.base / "panel.json"
        self.image_path = self.base / "drawn.png"
        self.target = (
            self.repo / "panels" / "issue-02" / "issue-02_p01_inks.png"
        )

    def env(self):
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(self.guard) + (os.pathsep + existing if existing else "")
        )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run_tool(self, *args):
        return subprocess.run(
            [
                sys.executable,
                str(self.repo / "scripts" / "art_intake.py"),
                *args,
            ],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )

    def sidecar_data(self):
        return {
            "shot": "wide",
            "angle": "high",
            "lens": "35mm",
            "figures": [
                {
                    "who": "Vacua",
                    "posture": "stand",
                    "support": "both feet on deck",
                    "joints": {"elbow_flex_r": 25},
                    "hands": {
                        "right": "grip on string",
                        "left": "grip on string",
                    },
                    "contact": ["feet on concrete"],
                    "gaze": "down the string line",
                }
            ],
            "proportions_note": "body scale true",
            "anatomy_note": "hands and wrists true",
            "camera_note": "matches declared wide / high / 35mm",
            "reviewer": "Tester",
            "date": "2026-12-28",
        }

    def write_sidecar(self, data=None):
        if data is None:
            data = self.sidecar_data()
        self.sidecar_path.write_text(
            json.dumps(data, indent=1) + "\n", encoding="utf-8"
        )
        return self.sidecar_path

    def write_image(self, width=WIDTH, height=HEIGHT, value=0, path=None):
        path = path or self.image_path
        path.write_bytes(make_png(width, height, value))
        return path

    def land(self, image=None, sidecar=None):
        image = image or self.image_path
        sidecar = sidecar or self.sidecar_path
        return self.run_tool(
            str(image),
            "--issue",
            "issue-02",
            "--panel",
            "p01",
            "--sidecar",
            str(sidecar),
        )

    def assert_plain_refusal(self, result, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertNotIn("Traceback", text)
        for needle in needles:
            self.assertIn(needle, text)

    def load(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def test_clean_record_passes_intake_with_stated_light(self):
        data = self.sidecar_data()
        data["camera_note"] = "wide view under one work lamp"
        self.write_sidecar(data)
        self.write_image()
        result = self.land()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        review = self.load(self.review_path)
        record = next(r for r in review["records"] if r["panel"] == "p01")
        self.assertEqual(record["camera_notes"], "wide view under one work lamp")
        self.assertEqual(record["result"], "pass")

    def test_record_with_light_disagreeing_with_brief_is_refused(self):
        data = self.sidecar_data()
        data["camera_note"] = "a bright flashlight beam cuts the dark"
        self.write_sidecar(data)
        self.write_image()
        result = self.land()
        self.assert_plain_refusal(
            result,
            "issue-02 p01",
            "record refused",
            "light",
            "camera_notes",
            "one work lamp",
        )
        self.assertFalse(self.target.exists())
        review = self.load(self.review_path)
        record = next(r for r in review["records"] if r["panel"] == "p01")
        self.assertEqual(record["result"], "unset")

    def test_happy_path_writes_image_both_records_queue_and_progress(self):
        self.write_sidecar()
        self.write_image()
        result = self.land()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.splitlines()[-1],
            "issue-02 missing 1 ready 1 drawn 1 waiting 0",
        )
        data = self.image_path.read_bytes()
        self.assertEqual(self.target.read_bytes(), data)
        digest = hashlib.sha256(data).hexdigest()
        review = self.load(self.review_path)
        record = next(r for r in review["records"] if r["panel"] == "p01")
        self.assertEqual(record["result"], "pass")
        self.assertEqual(record["shot"], "wide")
        self.assertEqual(record["angle"], "high")
        self.assertEqual(record["lens"], "35mm")
        self.assertEqual(record["proportions"], "pass")
        self.assertEqual(record["proportions_notes"], "body scale true")
        self.assertEqual(record["anatomy_notes"], "hands and wrists true")
        self.assertEqual(
            record["camera_notes"], "matches declared wide / high / 35mm"
        )
        self.assertEqual(record["reviewer"], "Tester")
        self.assertEqual(record["date"], "2026-12-28")
        self.assertEqual(record["image_sha256"], digest)
        pose = self.load(self.pose_path)
        pose_record = next(
            r for r in pose["records"] if r["panel"] == "p01"
        )
        self.assertEqual(pose_record["result"], "pass")
        self.assertEqual(pose_record["figures"], self.sidecar_data()["figures"])
        self.assertEqual(pose_record["reviewer"], "Tester")
        self.assertEqual(pose_record["date"], "2026-12-28")
        self.assertEqual(pose_record["image_sha256"], digest)
        self.assertIn("resolve", pose_record["note"])
        self.assertIn("jaw set", pose_record["note"])
        queue = self.load(
            self.repo / "docs" / "art-review" / "draw-queue.json"
        )
        self.assertEqual(queue["issues"][0]["drawn"], 1)
        self.assertEqual(queue["issues"][0]["ready"], 1)
        md = (
            self.repo / "docs" / "art-review" / "draw-queue.md"
        ).read_text(encoding="utf-8")
        self.assertIn("- issue-02 missing 1 ready 1 drawn 1 waiting 0", md)
        leftovers = [
            path.name
            for path in (self.repo / "docs" / "art-review").iterdir()
            if path.name.endswith(".tmp") or path.name.startswith(".")
        ]
        self.assertEqual(leftovers, [])
        check = self.run_tool("--check")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertEqual(
            check.stdout.strip(),
            "OK: art intake check passed: 1 drawn panels, 0 problems",
        )

    def test_missing_required_sidecar_field_refuses_and_writes_nothing(self):
        data = self.sidecar_data()
        del data["camera_note"]
        self.write_sidecar(data)
        self.write_image()
        result = self.land()
        self.assert_plain_refusal(
            result,
            "sidecar is missing required field: camera_note",
        )
        self.assertFalse(self.target.exists())
        review = self.load(self.review_path)
        record = next(r for r in review["records"] if r["panel"] == "p01")
        self.assertEqual(record["result"], "unset")

    def test_non_png_image_refuses(self):
        self.write_sidecar()
        self.image_path.write_bytes(b"not a png file")
        result = self.land()
        self.assert_plain_refusal(result, "is not a valid PNG")
        self.assertFalse(self.target.exists())

    def test_lfs_pointer_image_refuses(self):
        self.write_sidecar()
        self.image_path.write_text(
            "version https://git-lfs.github.com/spec/v1\n"
            "oid sha256:0000000000000000000000000000000000000000000000000000"
            "000000000000\n"
            "size 1234\n",
            encoding="utf-8",
        )
        result = self.land()
        self.assert_plain_refusal(
            result, "is an LFS pointer file, not a PNG"
        )
        self.assertFalse(self.target.exists())

    def test_wrong_pixel_size_refuses_and_names_declared_box(self):
        self.write_sidecar()
        self.write_image(width=100, height=100)
        result = self.land()
        self.assert_plain_refusal(
            result,
            "image is 100 x 100 pixels",
            f"panel p01 declared box is {WIDTH} x {HEIGHT} pixels",
        )
        self.assertFalse(self.target.exists())

    def test_pass_record_for_different_image_refuses_with_old_hash(self):
        self.write_sidecar()
        self.write_image(value=0)
        first = self.land()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        old_hash = hashlib.sha256(self.image_path.read_bytes()).hexdigest()
        old_bytes = self.target.read_bytes()
        second_image = self.base / "drawn-second.png"
        self.write_image(value=255, path=second_image)
        result = self.land(image=second_image)
        self.assert_plain_refusal(
            result,
            "already has a pass record for a different image",
            old_hash,
        )
        self.assertEqual(self.target.read_bytes(), old_bytes)

    def test_self_break_panel_without_records_fails_check(self):
        self.target.write_bytes(make_png(WIDTH, HEIGHT))
        for path, key in (
            (self.review_path, "review"),
            (self.pose_path, "pose"),
        ):
            data = self.load(path)
            data["records"] = [
                r for r in data["records"] if r["panel"] != "p01"
            ]
            path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        result = self.run_tool("--check")
        self.assert_plain_refusal(
            result,
            "issue-02 p01",
            "missing or unset review record",
            "no record for panel p01",
        )

    def test_check_refuses_unset_record(self):
        self.target.write_bytes(make_png(WIDTH, HEIGHT))
        result = self.run_tool("--check")
        self.assert_plain_refusal(
            result,
            "issue-02 p01",
            "missing or unset review record",
            "result is 'unset', not pass",
        )

    def test_check_refuses_wrong_size_image(self):
        self.write_sidecar()
        self.write_image()
        self.assertEqual(self.land().returncode, 0)
        self.target.write_bytes(make_png(1600, 1200))
        result = self.run_tool("--check")
        self.assert_plain_refusal(
            result,
            "issue-02 p01",
            "is 1600 x 1200 pixels",
            f"panel declared box is {WIDTH} x {HEIGHT} pixels",
        )

    def test_check_refuses_stale_queue(self):
        self.write_sidecar()
        self.write_image()
        self.assertEqual(self.land().returncode, 0)
        md_path = self.repo / "docs" / "art-review" / "draw-queue.md"
        md_path.write_text(
            md_path.read_text(encoding="utf-8") + "\n", encoding="utf-8"
        )
        result = self.run_tool("--check")
        self.assert_plain_refusal(
            result,
            "draw-queue.md is stale against disk",
        )

    def test_socket_guard_blocks_network_and_help_still_runs(self):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import socket\n"
                "socket.getaddrinfo('example.invalid', 80)\n",
            ],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("network use is blocked", result.stderr)
        result = self.run_tool("--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Usage: python scripts/art_intake.py", result.stdout)


if __name__ == "__main__":
    unittest.main()
