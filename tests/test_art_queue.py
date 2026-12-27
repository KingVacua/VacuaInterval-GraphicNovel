"""Tests for scripts/art_queue.py, the draw-ready missing panel queue."""

import importlib.util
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
from unittest import mock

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
WAITING = {
    ("issue-03", "p06"),
    ("issue-03", "p21"),
    ("issue-03", "p34"),
    ("issue-03", "p36"),
}
JSON_REL = Path("docs/art-review/draw-queue.json")
MD_REL = Path("docs/art-review/draw-queue.md")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_script(issue):
    number = issue.split("-")[1]
    lines = [
        f"# Issue {number}: TEST FIXTURE ONLY - NOT STORY TEXT",
        "",
        "Status: script",
        "Page count: 10",
        "Canon references (character and faction IDs): none",
        "Game tie-in (class, ability, level), if any:",
        "",
        "## Summary",
        "TEST FIXTURE ONLY. This is fake test text, not story text and not canon.",
        "",
    ]
    for page in range(1, 11):
        lines.extend([f"## Page {page}", ""])
        for panel in range(1, 5):
            lines.extend(
                [
                    f"### Panel {panel}",
                    "- Shot / framing: TEST FIXTURE ONLY fake shot.",
                    "- Action: TEST FIXTURE ONLY fake action.",
                    "",
                ]
            )
    lines.extend(["## Continuity checks", "- [ ] TEST FIXTURE ONLY.", ""])
    return "\n".join(lines)


def make_scene(issue):
    briefs = []
    for index in range(1, 41):
        panel_id = f"p{index:02d}"
        briefs.append(
            {
                "panel": panel_id,
                "essentials": f"TEST FIXTURE ONLY {issue} {panel_id} essentials.",
                "essences": {
                    "emotion": "quiet",
                    "body_signal": f"TEST FIXTURE ONLY {panel_id} body signal.",
                    "sensory": f"TEST FIXTURE ONLY {panel_id} sensory.",
                },
                "vibes": {
                    "light": "one practical lamp",
                    "weather": "cold night air",
                    "palette": ["cold blue-grey", "wet green", "warm amber"],
                    "texture": "worn cloth",
                    "sound": "quiet hum",
                },
                "depths": {
                    "foreground": f"TEST FIXTURE ONLY {panel_id} foreground.",
                    "middle_ground": f"TEST FIXTURE ONLY {panel_id} middle ground.",
                    "background": f"TEST FIXTURE ONLY {panel_id} background.",
                },
                "continuity_carry": f"TEST FIXTURE ONLY {panel_id} carry.",
            }
        )
    return {"issue": issue, "rules": "scene-engine.md", "briefs": briefs}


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


def make_review(issue):
    records = []
    for index in range(1, 41):
        page = (index - 1) // 4 + 1
        panel = (index - 1) % 4 + 1
        records.append(
            {
                "panel": f"p{index:02d}",
                "page": page,
                "script_shot": "TEST FIXTURE ONLY fake shot.",
                "shot": "wide",
                "angle": "high",
                "lens": "35mm",
                "staging": "TEST FIXTURE ONLY staging.",
            }
        )
    return {"issue": issue, "rules": "cinematic-rules.md", "records": records}


class TestArtQueue(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="c15-art-queue-")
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
        (self.repo / "scenes").mkdir()
        for issue in ("issue-02", "issue-03"):
            issue_dir = self.repo / "script" / issue
            issue_dir.mkdir(parents=True)
            (issue_dir / "script.md").write_text(
                make_script(issue), encoding="utf-8"
            )
            (self.repo / "scenes" / f"{issue}.json").write_text(
                json.dumps(make_scene(issue)), encoding="utf-8"
            )
            (self.repo / "docs" / "art-review" / f"{issue}.json").write_text(
                json.dumps(make_review(issue)), encoding="utf-8"
            )
        (self.repo / "panels").mkdir()
        self.guard = self.base / "guard"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(
            GUARD_SOURCE, encoding="utf-8"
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
            [sys.executable, str(self.repo / "scripts" / "art_queue.py"), *args],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )

    def write_queue(self):
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return result

    def add_image(
        self,
        issue,
        index,
        stage="inks",
        width=1048,
        height=786,
        value=0,
        name=None,
    ):
        panels = self.repo / "panels" / issue
        panels.mkdir(parents=True, exist_ok=True)
        filename = name or f"{issue}_p{index:02d}_{stage}.png"
        path = panels / filename
        path.write_bytes(make_png(width, height, value))
        return path

    def assert_plain_refusal(self, result, *needles):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertNotIn("Traceback", text)
        for needle in needles:
            self.assertIn(needle, text)

    def test_writes_full_queue_with_ready_and_waiting_counts(self):
        result = self.write_queue()
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "OK: issue-02 missing 40 ready 40 drawn 0 waiting 0; "
                "issue-03 missing 40 ready 36 drawn 0 waiting 4"
            ],
        )
        data = json.loads((self.repo / JSON_REL).read_text(encoding="utf-8"))
        self.assertEqual(
            data["issues"],
            [
                {
                    "issue": "issue-02",
                    "missing": 40,
                    "ready": 40,
                    "drawn": 0,
                    "waiting": 0,
                },
                {
                    "issue": "issue-03",
                    "missing": 40,
                    "ready": 36,
                    "drawn": 0,
                    "waiting": 4,
                },
            ],
        )
        self.assertEqual(len(data["ready"]), 76)
        self.assertEqual(data["drawn"], [])
        self.assertEqual(len(data["waiting"]), 4)
        self.assertEqual(
            {(r["issue"], r["panel"]) for r in data["waiting"]}, WAITING
        )
        self.assertFalse(
            {(r["issue"], r["panel"]) for r in data["ready"]} & WAITING
        )
        for record in data["waiting"]:
            self.assertEqual(record["status"], "waiting")
            self.assertEqual(record["waiting_on"], "Jermont decision")
        for record in data["ready"] + data["waiting"]:
            self.assertEqual(record["width"], 1048)
            self.assertEqual(record["height"], 786)
            self.assertIs(record["drawn"], False)
            self.assertIsNone(record["drawn_width"])
            self.assertIsNone(record["drawn_height"])
            self.assertIsNone(record["actual_width"])
            self.assertIsNone(record["actual_height"])
            self.assertIsNone(record["drawn_file"])
            self.assertEqual(record["shot"], "wide")
            self.assertEqual(record["angle"], "high")
            self.assertEqual(record["lens"], "35mm")
            self.assertEqual(
                set(record["scene"]),
                {
                    "essentials",
                    "essences",
                    "vibes",
                    "depths",
                    "continuity_carry",
                },
            )
            self.assertEqual(
                set(record["scene"]["depths"]),
                {"foreground", "middle_ground", "background"},
            )
            self.assertIn(
                "Look and light: photo-real, eerie, forever",
                record["photo_real_look"]["heading"],
            )
            self.assertIn(
                "photo-realistic, always",
                " ".join(record["photo_real_look"]["rules"]),
            )
        md = (self.repo / MD_REL).read_text(encoding="utf-8")
        ready_part, waiting_part = md.split("## Waiting on Jermont decision", 1)
        self.assertIn("### issue-02 page 1 panel p01", ready_part)
        self.assertIn("### issue-03 page 2 panel p06", waiting_part)
        self.assertNotIn("### issue-03 page 2 panel p06", ready_part)
        self.assertIn("- Status: waiting on Jermont's decision", waiting_part)
        self.assertIn("- issue-02 missing 40 ready 40 drawn 0 waiting 0", md)
        self.assertIn("- issue-03 missing 40 ready 36 drawn 0 waiting 4", md)
        self.assertIn("No drawn panels.", md)
        self.assertIn("- Drawn: no", md)
        self.assertIn("1048 x 786 pixels", md)
        self.assertIn("The Unacceptable graphic novel is photo-realistic, always", md)
        self.assertNotIn("TEST FIXTURE ONLY", result.stdout)
        leftovers = [
            path.name
            for path in (self.repo / "docs" / "art-review").iterdir()
            if path.name.endswith(".tmp") or path.name.startswith(".")
        ]
        self.assertEqual(leftovers, [])

    def test_check_passes_then_fails_when_stale_and_size_wrong(self):
        self.write_queue()
        result = self.run_tool("--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "issue-02 missing 40 ready 40 drawn 0 waiting 0",
                "issue-03 missing 40 ready 36 drawn 0 waiting 4",
            ],
        )
        json_path = self.repo / JSON_REL
        original_json = json_path.read_text(encoding="utf-8")
        data = json.loads(original_json)
        data["ready"][0]["width"] = 999
        json_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        result = self.run_tool("--check")
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p01",
            "does not match the panel box",
            "1048 x 786",
        )
        json_path.write_text(original_json, encoding="utf-8")
        md_path = self.repo / MD_REL
        original_md = md_path.read_text(encoding="utf-8")
        md_path.write_text(original_md + "\n", encoding="utf-8")
        result = self.run_tool("--check")
        self.assert_plain_refusal(result, "draw-queue.md", "is out of date")

    def test_missing_scene_brief_refuses_named_panel(self):
        scene_path = self.repo / "scenes" / "issue-02.json"
        scene = json.loads(scene_path.read_text(encoding="utf-8"))
        scene["briefs"] = [
            brief for brief in scene["briefs"] if brief["panel"] != "p02"
        ]
        scene_path.write_text(json.dumps(scene), encoding="utf-8")
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p02",
            "no scene brief",
            "scenes/issue-02.json",
        )
        self.assertFalse((self.repo / JSON_REL).exists())

    def test_missing_shot_or_lens_refuses_named_panel(self):
        review_path = self.repo / "docs" / "art-review" / "issue-02.json"
        original = review_path.read_text(encoding="utf-8")
        for field, panel_id, page in (("shot", "p02", 1), ("lens", "p03", 1)):
            review = json.loads(original)
            for record in review["records"]:
                if record["panel"] == panel_id:
                    record[field] = ""
            review_path.write_text(json.dumps(review), encoding="utf-8")
            with self.subTest(field=field):
                result = self.run_tool()
                self.assert_plain_refusal(
                    result,
                    f"issue-02 page {page} panel {panel_id}",
                    "no shot or lens",
                )

    def test_duplicate_panel_id_refuses_named_panel(self):
        scene_path = self.repo / "scenes" / "issue-02.json"
        scene = json.loads(scene_path.read_text(encoding="utf-8"))
        duplicate = dict(scene["briefs"][3])
        scene["briefs"].append(duplicate)
        scene_path.write_text(json.dumps(scene), encoding="utf-8")
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p04",
            "duplicate panel id",
            "scenes/issue-02.json",
        )
        scene["briefs"].pop()
        scene_path.write_text(json.dumps(scene), encoding="utf-8")
        review_path = self.repo / "docs" / "art-review" / "issue-02.json"
        review = json.loads(review_path.read_text(encoding="utf-8"))
        review["records"].append(dict(review["records"][2]))
        review_path.write_text(json.dumps(review), encoding="utf-8")
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p03",
            "duplicate panel id",
            "docs/art-review/issue-02.json",
        )

    def test_missing_or_unreadable_scene_file_refuses_named_panel(self):
        scene_path = self.repo / "scenes" / "issue-03.json"
        scene_path.unlink()
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-03 page 1 panel p01",
            "scenes/issue-03.json",
            "is not found",
        )
        scene_path.write_bytes(b"\xff\xfe\x00bad")
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-03 page 1 panel p01",
            "scenes/issue-03.json",
            "not valid UTF-8",
        )

    def test_unwritable_or_symlinked_report_path_refuses_named_panel(self):
        self.write_queue()
        md_path = self.repo / MD_REL
        old_text = md_path.read_text(encoding="utf-8")
        md_path.chmod(0o444)
        self.addCleanup(lambda: md_path.chmod(0o644) if md_path.exists() else None)
        result = self.run_tool()
        self.assert_plain_refusal(result, "issue-02 page 1 panel p01", "cannot write")
        self.assertEqual(md_path.read_text(encoding="utf-8"), old_text)
        md_path.chmod(0o644)
        md_path.unlink()
        outside = self.base / "outside.md"
        outside.write_text("keep\n", encoding="utf-8")
        md_path.symlink_to(outside)
        result = self.run_tool()
        self.assert_plain_refusal(
            result, "issue-02 page 1 panel p01", "draw-queue.md", "symlink"
        )
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep\n")

    def test_panel_size_mismatch_between_rules_refuses_named_panel(self):
        module = load_module(
            "art_queue_size_test", REPO / "scripts" / "art_queue.py"
        )
        real_build = module.page_proof.build_model

        def wrong_build(root, issue):
            shown, plan, pages, print_rules, panel_rules = real_build(root, issue)
            for page in pages:
                for panel in page["panels"]:
                    panel["width_px"] = 999
            return shown, plan, pages, print_rules, panel_rules

        with mock.patch.object(
            module.page_proof, "build_model", side_effect=wrong_build
        ):
            with self.assertRaises(module.QueueError) as raised:
                module.build_queue(self.repo)
        message = str(raised.exception)
        self.assertIn("issue-02 page 1 panel p01", message)
        self.assertIn("does not match the panel box", message)
        self.assertIn("999", message)

    def test_drawn_image_rules_refuse_wrong_size_and_no_queue_record(self):
        wrong = self.add_image("issue-02", 1, width=100, height=100)
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p01",
            "drawn image",
            "does not match the declared box size",
            "1048 x 786",
        )
        wrong.unlink()
        extra = self.add_image("issue-02", 41)
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 11 panel p41",
            "has no queue record",
            "issue-02_p41_inks.png",
        )
        self.assertTrue(extra.exists())

    def test_two_differing_images_symlink_and_unreadable_refuse_named_panel(self):
        inks = self.add_image("issue-02", 2, "inks", value=0)
        colors = self.add_image("issue-02", 2, "colors", value=255)
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p02",
            "same panel has two image files that differ",
            "issue-02_p02_colors.png",
            "issue-02_p02_inks.png",
        )
        inks.unlink()
        colors.unlink()
        outside = self.base / "outside.png"
        outside.write_bytes(make_png(1048, 786))
        panels = self.repo / "panels" / "issue-02"
        link = panels / "issue-02_p03_inks.png"
        link.symlink_to(outside)
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p03",
            "issue-02_p03_inks.png",
            "symlink",
        )
        link.unlink()
        unreadable = self.add_image("issue-02", 4)
        unreadable.chmod(0)
        self.addCleanup(
            lambda: unreadable.chmod(0o644) if unreadable.exists() else None
        )
        result = self.run_tool()
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p04",
            "issue-02_p04_inks.png",
            "cannot read",
        )

    def test_drawn_progress_is_live_and_drawn_panel_needs_review_fields(self):
        image = self.add_image("issue-02", 1)
        result = self.write_queue()
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "OK: issue-02 missing 39 ready 39 drawn 1 waiting 0; "
                "issue-03 missing 40 ready 36 drawn 0 waiting 4"
            ],
        )
        data = json.loads((self.repo / JSON_REL).read_text(encoding="utf-8"))
        self.assertEqual(
            data["issues"][0],
            {
                "issue": "issue-02",
                "missing": 39,
                "ready": 39,
                "drawn": 1,
                "waiting": 0,
            },
        )
        self.assertEqual(len(data["drawn"]), 1)
        record = data["drawn"][0]
        self.assertEqual((record["page"], record["panel"]), (1, "p01"))
        self.assertEqual(record["status"], "drawn")
        self.assertIs(record["drawn"], True)
        self.assertEqual(record["drawn_width"], 1048)
        self.assertEqual(record["drawn_height"], 786)
        self.assertEqual(record["actual_width"], 1048)
        self.assertEqual(record["actual_height"], 786)
        self.assertEqual(
            record["drawn_file"], "panels/issue-02/issue-02_p01_inks.png"
        )
        self.assertFalse(
            any(
                r["issue"] == "issue-02" and r["panel"] == "p01"
                for r in data["ready"]
            )
        )
        self.assertIs(data["ready"][0]["drawn"], False)
        md = (self.repo / MD_REL).read_text(encoding="utf-8")
        self.assertIn("- issue-02 missing 39 ready 39 drawn 1 waiting 0", md)
        self.assertIn("- Drawn: yes", md)
        self.assertIn("- Drawn size: 1048 x 786 pixels", md)
        result = self.run_tool("--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "issue-02 missing 39 ready 39 drawn 1 waiting 0",
                "issue-03 missing 40 ready 36 drawn 0 waiting 4",
            ],
        )
        review_path = self.repo / "docs" / "art-review" / "issue-02.json"
        original = review_path.read_text(encoding="utf-8")
        for field in ("shot", "angle", "lens"):
            review = json.loads(original)
            for entry in review["records"]:
                if entry["panel"] == "p01":
                    entry[field] = ""
            review_path.write_text(json.dumps(review), encoding="utf-8")
            with self.subTest(field=field):
                result = self.run_tool()
                self.assert_plain_refusal(
                    result,
                    "issue-02 page 1 panel p01",
                    "drawn panel review record is missing its shot, angle or lens",
                    field,
                )
        review_path.write_text(original, encoding="utf-8")
        image.unlink()
        result = self.run_tool("--check")
        self.assert_plain_refusal(
            result,
            "issue-02 page 1 panel p01",
            "draw-queue.json is out of date",
        )

    def test_socket_guard_blocks_network_and_tool_still_runs(self):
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
        self.assertIn("Usage: python scripts/art_queue.py", result.stdout)


if __name__ == "__main__":
    unittest.main()
