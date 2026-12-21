# Continuity Check Audit

This audit covers `scripts/continuity_check.py`, its gate wiring and its tests
under `tests/`. The check reads every `script/issue-NN/script.md` and builds
one table of named people, places and things from the script text. It catches
one name spelled two ways across issues and a name that has a role in one
issue but no role in another issue where it appears. It writes no files,
changes no script, names, story text, canon or art, and makes no network calls.

Run the check from the repository root with:

`python scripts/continuity_check.py`

A name is read from the script text as a proper name. A role can be given with
`- Role: <name> = <role>`, an inline `Name (role)` note in a field or summary,
a `- Character:`, `- Place:` or `- Thing:` line, or `Dialogue (Name):` as the
`speaker` role. Names that match a `Canon references` entry, including a small
spelling or hyphen difference, are left for the canon reference check.

When nothing is wrong the check prints one summary line and exits 0:

`ok (N names checked, 0 duplicates, 0 role gaps)`

When two spellings differ only by case, spacing, hyphen or one small spelling
edit, and both appear in script text, the check prints one plain `Error:` line
with the second spelling's file and line and exits 1:

`Error: <name> also appears as <other name> in <file>:<line>. Pick one spelling.`

When a name has a role in one issue and appears with no role in another, the
check prints one plain `Warning:` line and exits 0:

`Warning: <name> has no role in <file>. Other issues give it <role>.`

A missing or empty `script/` folder is the plain empty state and prints
`ok (0 names checked, 0 duplicates, 0 role gaps)` with exit 0. A symlink, a
missing or unreadable script or an invalid script input prints one plain `Error:`
line and exits 1, with no traceback. The check never decides which spelling is
right and never edits a script.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| One name is spelled two ways across issues | fixed | The check compares every name in the table. Case, spacing or hyphen variants and names one small edit apart print one `Error:` line with the other file and line. Same-looking names in one line or many lines are reported once. |
| A name has a role in one issue but not another | fixed | Roles are tracked per issue. When a name appears in an issue with no role while another issue gives it a role, the check prints one `Warning:` line naming the file and the role from the other issue. |
| A canon source name is reported as a misspelling | fixed | `Canon references` entries are collected and excluded from the duplicate and role comparisons, including small spelling variants. The canon reference check keeps that job. |
| Gate size and workflows | pass | `scripts/check_all.py` keeps its 15 checks. The existing `panel art` gate entry runs `scripts/continuity_check.py` beside the print rules check, spec drift, page plan and rehearsal break, so a normal gate run stays fast. `scripts/wiring_check.py` lists it as a helper script, and the existing test step discovers its tests. No workflow file changed. |
| Rehearsal break | fixed | `python scripts/book_rehearsal.py --break continuity` adds a second fake issue with a hyphen version of a name and a repeated name with no role. The continuity check step runs first and refuses it with both `Error:` and `Warning:` lines. The rehearsal prints `CAUGHT: break 'continuity' refused by continuity check` and exits 0 only when that step catches it. |
| Bad input is refused plainly | fixed | A symlinked script folder, issue folder or script, an unreadable or invalid UTF-8 script and bad arguments print one plain `Error:` line and exit 1. The check reads only `script/issue-NN/script.md` inside the repo. |
| Test coverage | pass | The tests cover a clean repo, a duplicate spelling, a case-only difference, a lowercase difference, a hyphen difference, a role gap, a dialogue speaker role, a canon name left alone, an empty repo with the zero summary line, both exit codes, a combined break with both lines, help and bad arguments. |

Run the full gate with `python scripts/check_all.py`.
