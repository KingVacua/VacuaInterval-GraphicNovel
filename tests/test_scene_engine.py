"""Tests for scripts/scene_engine.py."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "scene_engine.py"


def brief_record():
    return {
        "panel": "p01",
        "essentials": "A lamp on the desk.",
        "essences": {
            "emotion": "dread",
            "body_signal": "hand still",
            "sensory": "cool air",
        },
        "vibes": {
            "light": "one lamp",
            "weather": "rain",
            "palette": ["grey", "blue", "amber"],
            "texture": "worn wood",
            "sound": "rain hiss",
        },
        "depths": {
            "foreground": "desk close to the lens",
            "middle_ground": "lamp at mid distance",
            "background": "wall behind in the dark",
        },
        "continuity_carry": "Carry the lamp.",
        "uniformity": 5,
        "world_state": {"condition": "Healthy", "pain": 0, "fatigue": 0},
    }


class TestSceneEngine(unittest.TestCase):
    def make_repo(self, brief=None):
        temp = tempfile.TemporaryDirectory(prefix="scene-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        folder = root / "script" / "issue-01"
        folder.mkdir(parents=True)
        (folder / "script.md").write_text(
            "## Page 1\n### Panel 1\n"
            "- Shot / framing: Wide. A lamp on the wall.\n"
            "- Action: A hand rests on the desk.\n"
            "- Caption: TEST FIXTURE ONLY caption.\n"
            "- Art notes: TEST FIXTURE ONLY.\n",
            encoding="utf-8",
        )
        (root / "docs" / "art-review").mkdir(parents=True)
        (root / "docs" / "art-review" / "issue-01.json").write_text(
            json.dumps(
                {
                    "issue": "issue-01",
                    "records": [
                        {
                            "panel": "p01",
                            "page": 1,
                            "shot": "wide",
                            "angle": "eye level",
                            "lens": "35mm",
                            "reviewer": "Buffy",
                            "date": "2026-12-24",
                            "result": "pass",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (root / "scenes").mkdir()
        (root / "scenes" / "issue-01.json").write_text(
            json.dumps(
                {"issue": "issue-01", "briefs": [brief or brief_record()]}
            ),
            encoding="utf-8",
        )
        return root

    @staticmethod
    def run_check(root, args=()):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_clean_fixture_passes_and_writes_prompts(self):
        root = self.make_repo()
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "ok (1 panels, 1 briefs)\n")
        prompts = root / "scenes" / "issue-01-prompts.md"
        self.assertTrue(prompts.is_file())
        self.assertIn("## p01", prompts.read_text(encoding="utf-8"))

    def test_empty_layer_is_refused(self):
        brief = brief_record()
        brief["depths"]["foreground"] = ""
        root = self.make_repo(brief)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: p01: depths.foreground is empty", result.stdout
        )

    def test_caption_word_as_emotion_is_refused(self):
        brief = brief_record()
        brief["essences"]["emotion"] = "caption"
        root = self.make_repo(brief)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Error: p01: essence emotion 'caption' is already printed in the caption",
            result.stdout,
        )

    def test_empty_repo_prints_ok_line(self):
        temp = tempfile.TemporaryDirectory(prefix="scene-empty-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "ok (0 panels, 0 briefs)\n")


if __name__ == "__main__":
    unittest.main()
