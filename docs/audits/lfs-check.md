# LFS Check Audit

This audit covers `scripts/lfs_check.py`, its print check hook and its tests
under `tests/`. The check catches a Git LFS pointer file that was never
really fetched. The repo tracks `panels/` art with Git LFS, so a page or panel
file can arrive as a small pointer text file instead of a picture. It writes
no files, changes no story text, names, canon or art, and makes no network
calls.

Run the check from the repository root with:

`python scripts/lfs_check.py`

It walks `panels/`, `pages/` and `lettering/` (including tracked fonts), reads
only the first 200 bytes of each file and skips `.gitkeep`, hidden files and
`README.md`. A file that starts with
`version https://git-lfs.github.com/spec/v1` is an unresolved pointer. The
check refuses it with one plain line and exits 1:

`Error: <path> is an LFS pointer, not a picture. Run git lfs pull.`

When every file is a real file, the summary line gives files checked, pointers
found and picture types not covered. The clean real repo today prints:

`ok (0 files checked, 0 pointers found, 0 types not covered)`

Empty or missing `panels/`, `pages/` or `lettering/` folders print that same
zero summary and exit 0. Bad input, a missing or invalid `.gitattributes`, a
missing or invalid `spec/print_rules.json`, an unreadable file or folder, or a
symlink prints one plain `Error:` line and exits 1, with no traceback.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page image is an unresolved LFS pointer | fixed | The check reads only the first 200 bytes of each file and compares the start with the Git LFS pointer line. A pointer prints `Error: <path> is an LFS pointer, not a picture. Run git lfs pull.` and exits 1. |
| A picture type has no LFS rule | fixed | `.gitattributes` had rules for `*.png` and `*.jpg` but not `*.jpeg`. The check requires LFS rules for `.png`, `.jpg` and `.jpeg`, plus any picture type already listed. `*.jpeg filter=lfs diff=lfs merge=lfs -text` was added to `.gitattributes`. A type that is still not covered prints `Warning: picture type <ext> is not covered by .gitattributes.` and the run exits 0. It counts in types not covered. |
| An uncovered large picture has no LFS rule | fixed | A picture file with no matching LFS rule and a size over `size_cap.file_mb` in `spec/print_rules.json` prints `Warning: <path> has no LFS rule and is <size> MB, over the <cap> MB cap.` and the run exits 0. |
| The print check hides the real reason | fixed | `scripts/print_check.py` calls the LFS helper when it opens a page file. A pointer now prints only the LFS line and exits 1. It no longer prints `not a readable image`. All existing refusal and warning wording stays the same. |
| Gate size and workflows | pass | `scripts/lfs_check.py` is a helper, not a 16th gate check. `scripts/check_all.py` keeps its 15 checks. `scripts/wiring_check.py` lists it as a helper script, and the existing test step runs the new test file under `tests/`. No workflow file changed. |
| Rehearsal break | fixed | `python scripts/book_rehearsal.py --break lfs` plants one pointer file at `pages/issue-01/page-01.png`. The rehearsal runs the LFS check step before the print check step, so the LFS step prints the exact pointer line and the rehearsal prints `CAUGHT: break 'lfs' refused by lfs check`. Normal runs stay fast. |
| Test coverage | pass | The tests cover the exact pointer refusal line, a real picture passing, an uncovered type warning, an oversized uncovered picture warning, empty and missing folders with zero counts, a symlink and an unreadable file each failing with one line, the print check showing the LFS line for a pointer, the rehearsal break caught by the LFS step, the gate staying at 15 checks, and a socket guard proving no network is called. |

Run the full gate with `python scripts/check_all.py`.
