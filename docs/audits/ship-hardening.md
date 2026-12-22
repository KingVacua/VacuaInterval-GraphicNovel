# Ship report hardening audit

This audit covers the B80 hardening of `scripts/ship_status.py` and
`scripts/art_sizes.py`, and the shared readers they call. It adds no
dependency, changes no workflow, keeps the gate at 15 checks with
`OK: all 15 checks passed`, keeps the 900 s rule, keeps the empty state
`SHIP: no issues`, keeps both report shapes and keeps the rehearsal breaks.
It changes no story text, names, canon or art.

## What was hardened

1. **Paths.** A symlinked `build/`, `build/ship-status.md`,
   `build/art-sizes` or `build/art-sizes/<issue>.md` is refused with one
   plain `Error:` line and exit 1. An issue name with `..`, a slash or an
   absolute path is refused before any write. An unknown issue is refused
   by name. Nothing outside the repository is written or removed.
2. **Leftovers.** `ship_status.py` always replaces the whole
   `build/ship-status.md` file, so an old `SHIP: issue-01 ready` line is
   gone after the issue is removed or the rules change. `art_sizes.py`
   removes old `build/art-sizes/<issue>.md` files for issues that no
   longer exist, and removes old report files when a fresh run refuses
   bad rules, so stale pixel sizes cannot stay behind. A successful run
   swaps in fresh report files in one step per file. Stale `.tmp` files
   in the report folders are cleaned before writing.
3. **Read errors.** Both tools check their helper script files before
   importing or running them. A missing, unreadable, non-regular or
   symlinked helper prints one plain `Error:` line naming
   `scripts/<file>.py`, with no stack trace. Both tools load and validate
   `spec/print_rules.json` and `spec/panel_rules.json` before running
   checks. A malformed, empty, unreadable or invalid rule file prints one
   line naming the file and the bad value, for example
   `Error: spec/print_rules.json: required_ppi must be a number above 0 and
   at most 2400 (got 0)`. Zero, negative and non-number rule values are
   refused plainly.
4. **Unwritable or full `build/`.** Both tools write each report to a temp
   file in the output folder and swap it into place with one replace.
   `art_sizes.py` stages all issue files before the swap. A read-only
   folder or file, a wrong-type path, a full disk or a failed replace
   prints one plain line, removes its temp files and leaves no
   half-written report. On a replace failure the earlier report file is
   kept whole.
5. **Honesty.** The per-issue `SHIP:` line says `ready` only when every
   step ran and every step returned success. A failed late step prints a
   blocker and a skipped dependent step is named as skipped, for example
   `issue-01: scripts/pdf_check.py was skipped because
   scripts/build_pdf.py failed`. A broken `publish_check.py` import does
   not crash the report; it becomes a failed step blocker. A
   `publish_check.py` run that exits 0 without its ready line is also a
   blocker.
6. **One source for the numbers.** `art_sizes.py` still reads the size
   numbers from `scripts/print_check.py` and `scripts/page_proof.py`, the
   same modules the print checks and page proofs use. The truth test
   compares both report files with those modules. Tests cover a ppi
   change and a bleed change; both files follow the new rule values.

## Refusal lines added or kept

| Case | Exact line |
| --- | --- |
| Symlinked `build/` | `Error: cannot write build/: path is a symlink; refusing to write through it` |
| Symlinked ship report | `Error: cannot write build/ship-status.md: path is a symlink; refusing to write through it` |
| Symlinked art folder | `Error: cannot write build/art-sizes: path is a symlink; refusing to write through it` |
| Symlinked art file | `Error: cannot write build/art-sizes/issue-01.md: path is a symlink; refusing to write through it` |
| Bad issue path | `Error: issue-01/sub: path is outside the repository` |
| Unknown issue | `Error: unknown issue 'issue-99': script/issue-99/script.md is not found` |
| Missing helper | `Error: scripts/print_check.py is not found` |
| Missing helper | `Error: scripts/page_plan_check.py is not found` |
| Broken helper load in art sizes | `Error: scripts/publish_check.py: cannot load helper` |
| Unreadable print rules | `Error: spec/print_rules.json: cannot read: permission denied` |
| Malformed print rules | `Error: spec/print_rules.json: invalid JSON: ... (near "{ not json")` |
| Zero ppi | `Error: spec/print_rules.json: required_ppi must be a number above 0 and at most 2400 (got 0)` |
| Negative ppi | `Error: spec/print_rules.json: required_ppi must be a number above 0 and at most 2400 (got -5)` |
| Non-number ppi | `Error: spec/print_rules.json: required_ppi must be a number above 0 and at most 2400 (got "fast")` |
| Zero bleed | `Error: spec/print_rules.json: bleed in must be a positive number (got 0)` |
| Bad panel rule value | `Error: spec/panel_rules.json: safe_margin value must be a number (got "wide")` |
| Read-only build folder | `Error: cannot write build/: folder is read-only` |
| Full disk on ship report | `Error: cannot write build/ship-status.md: No space left on device` |
| Full disk on art file | `Error: cannot write build/art-sizes/issue-01.md: No space left on device` |
| Stale temp not regular | `Error: cannot clean stale temp build/art-sizes/.issue-01.md.stale.tmp: not a regular file` |
| Stale report cannot be removed | `Error: cannot remove stale report build/art-sizes/issue-01.md: Permission denied` |

Inside `build/ship-status.md`, a skipped dependent step adds a blocker such
as:

```
issue-01: scripts/pdf_check.py was skipped because scripts/build_pdf.py failed
```

## Rules kept

- The gate stays at 15 checks and prints `OK: all 15 checks passed`.
- The empty repository state is still the one line `SHIP: no issues`.
- The ready line is still `SHIP: issue-01 ready` and the not-ready shape
  and blocker line shape are unchanged.
- `art_sizes.py` still writes `build/art-sizes/<issue>.md` with with-bleed,
  without-bleed and safe-margin pixel sizes for every page and panel.
- No workflow file changed and no new dependency was added.
- The 900 s rule is unchanged.
- The existing rehearsal breaks are unchanged.

## Tests

The ship status test module under `tests/` runs every tool in a throwaway
copy under a socket guard. It keeps the ready, several-blockers, empty-state, bad-name,
read-only and truth checks, and adds cases for symlinked output paths,
stale reports after an issue is removed, bad and malformed rule files,
missing helper scripts, a failed full-disk swap with temp cleanup, a late
failed step, a skipped dependent step, and a bleed rule change that changes
both report files. The truth test compares the report numbers with
`scripts/print_check.py` and `scripts/page_proof.py`, so a hardcoded number
fails.

## Left for Jermont

Nothing is needed from Jermont. Run `python scripts/ship_status.py` and
`python scripts/art_sizes.py` as before. Bad paths, broken rules and broken
helpers now stop with one plain line instead of a stack trace or a stale
report.
