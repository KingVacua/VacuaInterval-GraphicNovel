# Book Status

This page is written by `scripts/write_status.py`. Do not edit it by hand.

## Canon entries
Canon entries: 0 characters, 0 factions exist. None yet.

## Book
Issues: 0 issues, 0 pages, 0 panels scripted. None yet.

## Proposals
- [AI workforce](proposals/AI-WORKFORCE.md): OPEN, waiting for Jermont.

## Checks
PASS: repo integrity, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, doc truth, tests
FAIL: none

## Next steps
1. Canon has no characters or factions: add a character file in `characters/` with a `Canon ID: CHR-NNN` line and a matching file name, or a faction file in `factions/`, record it in `CANON-CHANGELOG.md`, and open a pull request in KingVacua/VacuaInterval-Canon.
2. Roles are still empty in the book (writer, penciller, inker, colorist, letterer): add people with those roles under `members` in `roles.json`.
3. No issue exists: run `python scripts/new_issue.py issue-01`, then fill `script/issue-01/script.md` with `## Page N` and `### Panel N` entries.
