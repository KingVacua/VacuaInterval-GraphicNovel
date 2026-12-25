# Book Status

This page is written by `scripts/write_status.py`. Do not edit it by hand.

## Canon entries
Canon entries: 0 characters, 0 factions exist. None yet.

## Book
Issues: 3 issues, 32 pages, 128 panels scripted.

## Proposals
- [AI workforce](proposals/AI-WORKFORCE.md): OPEN, waiting for Jermont.

## Checks
PASS: repo integrity, wiring, issue scripts, canon references, canon sources, lettering, roles, preview build, book summary, readiness, issue status, backup roundtrip, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, roles, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, preview build, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, book summary, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, readiness, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, issue status, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, backup roundtrip, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, tests, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip, wiring, issue scripts, canon references, canon sources, lettering, panel art, roles, preview build, book summary, readiness, issue status, backup roundtrip
FAIL: panel art, doc truth, tests, doc truth, doc truth, wiring, doc truth, issue scripts, doc truth, canon references, doc truth, canon sources, doc truth, lettering, doc truth, panel art, doc truth, roles, doc truth, preview build, doc truth, book summary, doc truth, readiness, doc truth, issue status, doc truth, backup roundtrip, doc truth, doc truth, tests, doc truth

## Next steps
1. Canon has no characters or factions: add a character file in `characters/` with a `Canon ID: CHR-NNN` line and a matching file name, or a faction file in `factions/`, record it in `CANON-CHANGELOG.md`, and open a pull request in KingVacua/VacuaInterval-Canon.
2. Roles are still empty in the book (writer, penciller, inker, colorist, letterer): add people with those roles under `members` in `roles.json`.
3. issue-01 has 3 of 48 panels without lettering: add `## Page N` and `### Panel N` entries in `lettering/issue-01.md`.
