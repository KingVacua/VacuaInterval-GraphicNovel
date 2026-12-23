# Ship status print pack coverage audit

This audit covers the B81 extension of `scripts/ship_status.py`. The helper
stays read-only except for its one report file, `build/ship-status.md`. It
runs inside the existing `panel art` gate entry, so the gate stays at 15
checks and still prints `OK: all 15 checks passed`. It changes no workflow and
does not raise the 900 s test timeout. The current tree still prints the one
line `SHIP: no issues`.

## What changed

Before this extension, `ship_status.py` found an issue only when
`script/issue-NN/script.md` existed. A page folder under `pages/issue-NN/`
with no matching script was ignored. An issue folder under `script/` with
other files but no `script.md` was also ignored. Those files are part of the
print pack, so the report did not cover them.

`discover_issue_names` now scans both `script/` and `pages/`:

- An issue folder under `script/` is covered when it has `script.md` or any
  other non-hidden file.
- An issue folder under `pages/` is covered when it has any non-hidden page
  file or folder.

The two lists are joined and sorted in the same natural issue order. Hidden
entries and `.gitkeep` are still ignored. A symlinked `script/`, `pages/`,
issue folder or `script.md` is still refused with one plain `Error:` line.
An empty tree with only the template and README files still has no issues
and prints `SHIP: no issues`.

## Facts reported for every page and script

For an issue with a script, the existing checks run as before: page plan,
spread check, panel spec, print check on `pages/<issue>`, PDF build and check,
print handoff build and check, and publish check. Every blocker line keeps the
same shape: it starts with the issue name, names the file and gives the
number needed.

For an issue with pages but no `script.md`, the report now says:

```
SHIP: issue-01 not ready
issue-01: script/issue-01/script.md is not found
issue-01: page-01.png is 1988 x 3057 pixels; needs at least 2063 x 3132 pixels for 0.125 in bleed at 300 ppi
```

The missing script is reported once. Every page image in `pages/<issue>/` is
read by `scripts/print_check.py` without a layout sheet, so the report includes
the same pixel, bleed and shape blockers for every bad page in that folder.
An issue folder under `script/` with other files but no `script.md` is reported
as not ready with the same missing script line. Global page plan lines that
only repeat the missing script are removed so the report has one clear blocker
for that fact.

The ready line `SHIP: issue-01 ready`, the not-ready line
`SHIP: issue-01 not ready`, the empty state `SHIP: no issues`, and the blocker
line shape are unchanged.

## Tests and checks

The ship status test module under `tests/` adds one test for the new coverage
path. It removes the issue script, leaves page images under `pages/issue-01/`,
adds a `script/issue-02/` folder with another file and no `script.md`, and checks
that the report marks both issues not ready. It also checks that the bad page
blocker has the same file and number shape as before and that the report does
not say `SHIP: no issues`. The stale report test now removes the page folder
as well, because a page folder is part of the print pack and is no longer
treated as a removed issue.

The full two-core suite command is unchanged:
`taskset -c 0,1 python3 -B -m unittest discover -s tests`. The gate command is
unchanged: `python scripts/check_all.py`.

## Left for Jermont

Nothing is needed from Jermont. Run `python scripts/ship_status.py` as before.
It now also reports page folders that have no script and issue folders that
have files but no `script.md`.
