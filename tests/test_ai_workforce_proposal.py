"""Tests for docs/proposals/AI-WORKFORCE.md, the OPEN AI workforce proposal."""

import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROPOSAL = REPO / "docs" / "proposals" / "AI-WORKFORCE.md"
STATUS_DOC = REPO / "docs" / "STATUS.md"
CROSS_CHECK = REPO / "docs" / "CROSS-CHECK.md"

CANON_ID_RE = re.compile(r"\b(?:CHR|FAC)-\d{3}\b")
PATCH_ID_RE = re.compile(r"\bBOOK-VACUA-\d+\b")
EXPECTED_STATUS = (
    "Status: OPEN, waiting for Jermont. "
    "Accepted parts go to VacuaInterval-Canon through the phone form."
)


def proposal_problems(text):
    problems = []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    actual = lines[-1] if lines else "(no status line)"
    if actual != EXPECTED_STATUS:
        problems.append(
            f"proposal status line is '{actual}', needs '{EXPECTED_STATUS}'"
        )
    ids = sorted(set(CANON_ID_RE.findall(text) + PATCH_ID_RE.findall(text)))
    if ids:
        problems.append("proposal has canon-entry IDs: " + ", ".join(ids))
    return problems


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
        self.assertEqual(proposal_problems(self.read()), [])

    def test_temp_copy_with_wrong_status_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "AI-WORKFORCE.md"
            copy.write_text(
                self.read().replace(
                    EXPECTED_STATUS,
                    "Status: ACCEPTED, waiting for Jermont. "
                    "Accepted parts go to VacuaInterval-Canon through the phone form.",
                ),
                encoding="utf-8",
            )
            problems = proposal_problems(copy.read_text(encoding="utf-8"))
            self.assertTrue(problems)
            self.assertIn("proposal status line is 'Status: ACCEPTED", problems[0])
            self.assertIn("needs 'Status: OPEN, waiting for Jermont.", problems[0])

    def test_temp_copy_with_canon_id_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "AI-WORKFORCE.md"
            copy.write_text(
                self.read().replace(
                    "# AI Workforce Proposal",
                    "# AI Workforce Proposal\n\nCHR-001",
                ),
                encoding="utf-8",
            )
            problems = proposal_problems(copy.read_text(encoding="utf-8"))
            self.assertTrue(problems)
            self.assertIn("CHR-001", problems[-1])

    def test_has_no_canon_entry_ids(self):
        text = self.read()
        self.assertEqual(CANON_ID_RE.findall(text), [])
        self.assertEqual(PATCH_ID_RE.findall(text), [])
        self.assertEqual(proposal_problems(text), [])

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
