"""Tests for docs/FIRST-ISSUE.md, the first-issue walkthrough."""

import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "docs" / "FIRST-ISSUE.md"

LOCAL_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])"
    r"((?:scripts|tests|docs|script|panels|lettering)/[A-Za-z0-9_./-]+)"
)
COMMAND_RE = re.compile(r"python\s+(scripts/[A-Za-z0-9_./-]+\.py)")
ROOT_FILES = ("roles.json", "README.md")
EXTERNAL_PATHS = {"CANON-CHANGELOG.md"}
EXAMPLE_PREFIXES = (
    "script/issue-",
    "panels/issue-",
    "lettering/issue-",
    "build/",
)


def missing_refs(text, root):
    missing = []
    for raw in sorted(set(LOCAL_PATH_RE.findall(text))):
        path = raw.rstrip(".,;:)")
        if path in EXTERNAL_PATHS or path.startswith(EXAMPLE_PREFIXES):
            continue
        if not (root / path).exists():
            missing.append(path)
    for name in ROOT_FILES:
        pattern = (
            r"(?<![A-Za-z0-9_./-])"
            + re.escape(name)
            + r"(?![A-Za-z0-9_./-])"
        )
        if re.search(pattern, text) and not (root / name).is_file():
            missing.append(name)
    for command in sorted(set(COMMAND_RE.findall(text))):
        if not (root / command).is_file():
            missing.append(command)
    return sorted(set(missing))


class TestFirstIssueDoc(unittest.TestCase):
    def test_page_refs_exist(self):
        self.assertTrue(PAGE.is_file(), "docs/FIRST-ISSUE.md is missing")
        missing = missing_refs(PAGE.read_text(encoding="utf-8"), REPO)
        self.assertEqual(
            missing,
            [],
            "docs/FIRST-ISSUE.md names missing paths: " + ", ".join(missing),
        )

    def test_missing_command_or_file_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = missing_refs(
                "Run `python scripts/gone.py` and open `docs/gone.md`.",
                root,
            )
            self.assertIn("scripts/gone.py", missing)
            self.assertIn("docs/gone.md", missing)


if __name__ == "__main__":
    unittest.main()
