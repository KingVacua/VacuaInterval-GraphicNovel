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
