# Ship status and art sizes audit

This audit covers two read-only report helpers for the art step:
`scripts/ship_status.py` and `scripts/art_sizes.py`. Neither changes the book,
the gate count or any workflow. Both are wired as read-only helpers inside the
existing `panel art` gate entry, so the gate still has 15 checks and prints
`OK: all 15 checks passed`.

## Ship status

`python scripts/ship_status.py` runs the existing checks for every issue in
the repository: page plan, panel spec, page images and print sizes, spreads,
PDF build and check, print handoff and check, and publish. It writes one file,
`build/ship-status.md`.

The file has one plain first line for each issue, then one line per blocker.
Each blocker line starts with the issue name, names the exact file and gives
the exact number needed. There is no advice that cannot be followed.

When an issue is ready:

```
SHIP: issue-01 ready
```

When an issue is not ready, for example with a page image that has no bleed
and lettering that needs more lines than its box holds:

```
SHIP: issue-01 not ready
issue-01: page-01.png is 1988 x 3057 pixels; needs at least 2063 x 3132 pixels for 0.125 in bleed at 300 ppi
issue-01: lettering/issue-01.md: issue-01 page 1 panel 2: Balloons text needs 9 lines; the box holds 8 lines at 22 characters per line
```

When the repository has no issues, the whole file is one line:

```
SHIP: no issues
```

A bad issue name, a symlinked build path or an unwritable build folder prints
one plain `Error:` line and exits 1 before writing. A not-ready issue is a
normal report, so it exits 0 and still writes the file.

## Art sizes

`python scripts/art_sizes.py` writes `build/art-sizes/<issue>.md` from the
print rules. Each page line and each panel line gives the exact size with
bleed, the size without bleed and the safe-margin box in pixels. The numbers
come from `scripts/print_check.py` and `scripts/page_proof.py`, the same
modules the print checks and page proofs use. There is no second copy of the
numbers, so a change to `spec/print_rules.json` or `spec/panel_rules.json`
changes the file.

The file for the current rules starts like this:

```
# Art sizes: issue-01

Rules: spec/print_rules.json at 300 ppi with 0.125 in bleed; spec/panel_rules.json safe margin is 0.118303571429 in (36 pixels on each side).
Page: with bleed 2063 x 3132 pixels; without bleed 1988 x 3057 pixels; safe-margin box 1916 x 2985 pixels.
Page 1: with bleed 2063 x 3132 pixels; without bleed 1988 x 3057 pixels; safe-margin box 1916 x 2985 pixels.
Panel 1 (p01): panel image 1632 x 1224 pixels; page with bleed 2063 x 3132 pixels; without bleed 1988 x 3057 pixels; safe-margin box 1916 x 2985 pixels.
Panel 2 (p02): panel image 1632 x 1224 pixels; page with bleed 2063 x 3132 pixels; without bleed 1988 x 3057 pixels; safe-margin box 1916 x 2985 pixels.
```

A bad issue name, a symlinked build path or an unwritable build folder prints
one plain `Error:` line and exits 1 before writing. With no issues in the
repository it prints `OK: no issues to size` and writes no file.

## Read-only guards

Both tools write only under `build/`. They refuse a symlink at `build/`, at
their output folder or at the output file, refuse a read-only folder or file,
and write through a temp file in the same folder with one atomic rename. On
refusal or failure they print one plain line, leave no temp file and exit 1.

## Tests and truth check

The new test module under `tests/` runs every tool in a throwaway copy under a
socket guard. It covers ready, not-ready with several blockers, the empty
state `SHIP: no issues`, bad issue names, read-only build folders and files,
and a change to the print rules that must show up in both files. A truth test
loads `scripts/print_check.py` and `scripts/page_proof.py` and compares their
limits and safe margin to the numbers in both reports, so a hardcoded number
in either helper fails the test. It also asserts that both helpers are wired
into the existing 15 gate checks.

## Left for Jermont

Nothing is needed from Jermont. Run `python scripts/ship_status.py` to see what
stands between each issue and shipping, and `python scripts/art_sizes.py` to
get the exact pixel sizes for each page and panel.
