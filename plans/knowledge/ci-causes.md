# CI Failure Causes and Prevention Rules

This page records causes found while adding the check audit
(`tests/test_check_audit.py`). Each cause has a prevention rule so the same
gap does not come back.

## Cause: report checks passed on missing or broken input

`scripts/readiness.py` printed an unknown line and exited 0 when the Canon
`roles.json` was missing or not valid JSON. `scripts/book_summary.py` printed
zeros and exited 0 when the `script/` folder was missing or an issue folder
held files but no script file. `scripts/build_preview.py` printed
`OK: no issues to preview` for a missing `script/` folder. `scripts/canon_ref_check.py`
passed when the `script/` folder was missing.

- Prevention rule: a check must exit 1 with a plain `Error:` line that names
  the missing or invalid input. It must not turn missing input into a green
  pass.
- Prevention rule: add one break to `tests/test_check_audit.py` for each check
  in `scripts/check_all.py`, and one missing-input case for each check. A new
  check is not done until it has both.

## Cause: reporting check could not fail on a broken rule

`scripts/book_summary.py` never failed on any input, so `scripts/check_all.py`
could report `PASS book summary` for a script whose `Page count` line
disagreed with its pages.

- Prevention rule: every check in `scripts/check_all.py` must have at least one
  broken rule that makes it fail by name. A report-only check still fails
  loudly when the book it reads is missing, unreadable or inconsistent.
- Prevention rule: keep the check table in `docs/CROSS-CHECK.md` in step with
  `scripts/check_all.py`. `scripts/doc_truth_check.py` fails when a row is
  missing, extra, renamed or out of order.

## Cause: panel art check proved only that a file existed

`scripts/art_check.py` passed any file with a panel image name, even a text
placeholder or a 1x1 pixel image. Tests and the audit fixture used 1x1 PNG
bytes, so they could not show that an image was a real PNG or JPEG at the
size the page layout needs. The layout sheet also held its page numbers only
inside CSS text, so a panel spec could drift from it.

- Prevention rule: a stage image must be a valid PNG or JPEG, at least the set
  minimum size, and the exact pixel size for its panel. Refuse a wrong size
  with one line that names the panel and the size it needs.
- Prevention rule: read the page layout values from one place
  (`scripts/layout_sheet.py`) in both the layout sheet and `scripts/panel_spec.py`.
  Keep the panel sizes in `docs/PANEL-ART-SPEC.md` in step with them.
- Prevention rule: art test fixtures must be real PNG or JPEG images at the
  spec size, not shared placeholder bytes. When an image rule changes, update
  every fixture (unit tests, the audit fixture and the end-to-end test) in the
  same pull request, and add a break that fails the new rule.
- Prevention rule: a helper script under `scripts/` that is not a check must
  be listed in `NON_CHECK_SCRIPTS` in `scripts/wiring_check.py` and covered by
  tests. Do not leave it for the wiring check to find.
