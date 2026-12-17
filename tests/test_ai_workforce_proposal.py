"""Tests for docs/proposals/AI-WORKFORCE.md, the OPEN AI workforce proposal."""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROPOSAL = REPO / "docs" / "proposals" / "AI-WORKFORCE.md"
STATUS_DOC = REPO / "docs" / "STATUS.md"
CROSS_CHECK = REPO / "docs" / "CROSS-CHECK.md"

CANON_ID_RE = re.compile(r"\b(?:CHR|FAC)-\d{3}\b")
PATCH_ID_RE = re.compile(r"\bBOOK-VACUA-\d+\b")


class TestAIWorkforceProposal(unittest.TestCase):
    def read(self):
        self.assertTrue(
            PROPOSAL.is_file(),
            "docs/proposals/AI-WORKFORCE.md is missing",
        )
        return PROPOSAL.read_text(encoding="utf-8")

    def test_file_exists(self):
        self.assertTrue(PROPOSAL.is_file(), "docs/proposals/AI-WORKFORCE.md is missing")

    def test_stays_marked_open_at_the_end(self):
        text = self.read()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        self.assertTrue(lines, "docs/proposals/AI-WORKFORCE.md is empty")
        self.assertEqual(
            lines[-1],
            "Status: OPEN, waiting for Jermont. "
            "Accepted parts go to VacuaInterval-Canon through the phone form.",
        )

    def test_has_no_canon_entry_ids(self):
        text = self.read()
        self.assertEqual(CANON_ID_RE.findall(text), [])
        self.assertEqual(PATCH_ID_RE.findall(text), [])

    def test_is_linked_from_status_and_check_audit(self):
        self.assertIn(
            "(proposals/AI-WORKFORCE.md)",
            STATUS_DOC.read_text(encoding="utf-8"),
        )
        self.assertIn(
            "(proposals/AI-WORKFORCE.md)",
            CROSS_CHECK.read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
