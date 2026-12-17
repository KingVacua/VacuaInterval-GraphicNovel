"""Tests for scripts/doc_truth_check.py, the doc truth check."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "doc_truth_check.py"


class TestDocTruthCheck(unittest.TestCase):
    def make_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "docs").mkdir()
        (root / "scripts").mkdir()
        (root / "tests").mkdir()
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / "docs" / "GUIDE.md").write_text("# Guide\n", encoding="utf-8")
        (root / "scripts" / "tool.py").write_text(
            "import sys\n"
            "if '--help' in sys.argv:\n"
            "    print('usage: tool')\n"
            "    raise SystemExit(0)\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        (root / "scripts" / "broken.py").write_text(
            "import sys\nsys.exit(1)\n", encoding="utf-8"
        )
        (root / "scripts" / "check_all.py").write_text(
            "def build_checks():\n"
            "    return [('one', []), ('two', []), ('three', [])]\n",
            encoding="utf-8",
        )
        (root / "tests" / "test_sample.py").write_text(
            "import unittest\n\n"
            "class TestSample(unittest.TestCase):\n"
            "    def test_a(self):\n"
            "        pass\n"
            "    def test_b(self):\n"
            "        pass\n",
            encoding="utf-8",
        )
        (root / ".github" / "workflows" / "ci.yml").write_text(
            "name: ci\n", encoding="utf-8"
        )
        return root

    @staticmethod
    def write_readme(root, text):
        (root / "README.md").write_text(text, encoding="utf-8")

    @staticmethod
    def run_check(root):
        return subprocess.run(
            [sys.executable, str(CHECK)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_true_doc_passes(self):
        root = self.make_repo()
        self.write_readme(
            root,
            "# Test Repo\n\n"
            "See `docs/GUIDE.md`.\n\n"
            "Run `python scripts/tool.py`.\n\n"
            "This repo has 2 tests and runs 3 checks. "
            "See `.github/workflows/ci.yml`.\n",
        )
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK: doc truth passed all checks", result.stdout)

    def test_wrong_test_count_fails(self):
        root = self.make_repo()
        self.write_readme(root, "This repo has 90 tests.\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("README.md:1", result.stdout)
        self.assertIn("90 tests", result.stdout)
        self.assertIn("2 tests now", result.stdout)

    def test_wrong_check_count_fails(self):
        root = self.make_repo()
        self.write_readme(root, "This repo runs 80 checks.\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("README.md:1", result.stdout)
        self.assertIn("80 checks", result.stdout)
        self.assertIn("3 checks now", result.stdout)

    def test_small_test_count_difference_is_allowed(self):
        root = self.make_repo()
        self.write_readme(root, "This repo has 4 tests.\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_file_fails(self):
        root = self.make_repo()
        self.write_readme(root, "See `docs/MISSING.md`.\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("README.md:1", result.stdout)
        self.assertIn("docs/MISSING.md", result.stdout)
        self.assertIn("does not exist now", result.stdout)

    def test_bad_command_fails(self):
        root = self.make_repo()
        self.write_readme(root, "Run `python scripts/broken.py`.\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("README.md:1", result.stdout)
        self.assertIn("scripts/broken.py", result.stdout)
        self.assertIn("exit 1", result.stdout)

    def test_missing_workflow_fails(self):
        root = self.make_repo()
        self.write_readme(root, "See `.github/workflows/nope.yml`.\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("README.md:1", result.stdout)
        self.assertIn("nope.yml", result.stdout)
        self.assertIn("does not exist now", result.stdout)

    def test_broken_markdown_link_fails(self):
        root = self.make_repo()
        self.write_readme(root, "See [the missing guide](docs/MISSING.md).\n")
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("README.md:1", result.stdout)
        self.assertIn("docs/MISSING.md", result.stdout)
        self.assertIn("does not exist now", result.stdout)

    def test_stale_check_table_fails(self):
        root = self.make_repo()
        (root / "docs" / "CROSS-CHECK.md").write_text(
            "# Check Audit\n\n"
            "| Check | What break it catches |\n"
            "| --- | --- |\n"
            "| one | breaks one. |\n"
            "| two | breaks two. |\n"
            "| wrong | breaks three. |\n",
            encoding="utf-8",
        )
        result = self.run_check(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("docs/CROSS-CHECK.md", result.stdout)
        self.assertIn("missing check(s)", result.stdout)
        self.assertIn("three", result.stdout)


if __name__ == "__main__":
    unittest.main()
