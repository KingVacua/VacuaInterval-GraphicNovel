# Check Audit

`tests/test_check_audit.py` runs `scripts/check_all.py` on a throwaway copy of
the repo with one fake issue that passes every check. For each check it breaks
one rule and asserts that the check fails by name. It also checks that each
check fails loudly when its input is missing or invalid.

Each check also has a direct failure test in its own test file. That test uses
a small fixture or a temp copy, breaks one rule for that check, runs that one
check, and asserts the exit code and a clear error line.

`scripts/doc_truth_check.py` keeps the check table below in step with
`scripts/check_all.py`. If a check is added, renamed, removed or reordered, this
page must change in the same pull request.

Run every check and all tests with `python scripts/check_all.py`.

## Check table

| Check | What break it catches |
| --- | --- |
| repo integrity | An unresolved merge conflict marker in a tracked file. |
| wiring | A check script exists but no workflow runs it. |
| issue scripts | An issue script is missing a required section. |
| canon references | An issue script names a canon reference that does not exist. |
| canon sources | A path named in docs/CANON-SOURCES.md is missing from its source repo. |
| lettering | A scripted panel with speech, caption or SFX has no lettering entry, or its lettering does not fit its panel box at the minimum allowed font size after the fit pass. |
| panel art | A panel image is missing, below minimum, the wrong pixel size, or not a valid PNG or JPEG; the print rules file is invalid; the panel and print rule files disagree; the page plan has a repeated or skipped number, a missing or shared script id, or a panel size over the print page cap; the continuity check reports a duplicate spelling or role gap; the page proof has a missing page, missing panel or panel with no size; the proof sheet has an unknown issue, missing script, page with no size or page count over its limit; the spread check has a page count short of a multiple of 4, a chapter start on a left page, a mismatched spread tag or an unnamed filler page; the PDF build has a missing page image, wrong page size or shape, a page count not a multiple of 4, a missing pages folder for a named issue, an unwritable output folder, a path outside the repo, a symlink input or an image too large; the PDF check has a missing page, wrong page size, wrong trim box, wrong page order or an image that does not match; the handoff build or check has a path outside the repo, a symlink, an unwritable path, a folder over the 300 MB cap, a missing or wrong note or checklist line, an empty or malformed checklist, a missing or malformed PDF, a missing named file, an unnamed file or a stale temp entry; the book rehearsal break is not refused by the matching step; the ship status or art size helper has a bad issue name, a symlinked or unwritable build path or invalid print rules; the print preflight has a page that breaks a rule or a missing art list; the draw queue report is missing, stale or has a panel size that does not match the panel box; the art drift report is missing, stale, unreadable or refused because an input file is missing, unreadable or a panel id repeats; the art intake check finds a drawn panel with a missing or unset record, a wrong-size image, or a draw queue that is stale against disk; the art record fault scan catches a fault claim that asserts nothing. |
| roles | A person with the wrong role changes an issue script. |
| preview build | The preview builder cannot create its output folder. |
| book summary | The Page count line disagrees with the scripted pages. |
| readiness | The Canon roles.json is missing or not valid JSON. |
| issue status | A malformed issue folder under script/ is not a folder. |
| backup roundtrip | A restored file differs by one byte from its source. |
| doc truth | The check table in docs/CROSS-CHECK.md is stale. |
| tests | A test in the test suite fails. |

## Missing input

The audit test also runs each check on a copy where its input is missing or
invalid: a missing `roles.json` or workflow file, a missing `script/` folder, a
missing issue script, lettering file or panel image, a missing canon source
path, a malformed Canon `roles.json`, a malformed issue folder under `script/`,
a missing `docs/CROSS-CHECK.md`, and a missing `tests/` folder. Each check must exit 1 with a plain message that names
what is missing or wrong. It must not pass.

## Proposals

Proposals are open working material, not canon. Only Jermont can accept a
proposal. Accepted parts go to KingVacua/VacuaInterval-Canon through the phone
form.

- [AI workforce](proposals/AI-WORKFORCE.md): OPEN, waiting for Jermont.
