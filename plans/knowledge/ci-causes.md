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

## Cause: some checks had no direct proof they fail on their own break

`tests/test_check_audit.py` broke each check through `scripts/check_all.py`,
but some check test files proved only the passing path. `scripts/book_summary.py`
had no direct test for a bad `Page count` line. `scripts/build_preview.py` had
no direct test for a `build` path that is not a folder. `scripts/readiness.py`
had no direct test for a bad Canon `roles.json`. `scripts/doc_truth_check.py`
had no direct test for a broken Markdown link or stale check table. The proposal
doc test did not show a wrong status failing in a temp copy. The `tests` check
had no small direct test that a failing test file makes it fail.

- Prevention rule: every check in `scripts/check_all.py` must have a direct
  failure test in its own test file. That test must use a temp folder, break one
  rule the check exists to catch, run that one check, and assert the exit code
  and a clear line that names the problem.
- Prevention rule: keep the direct failure tests fast. Use small fixtures or a
  copy in a temp folder, local files, and fake archive URLs. Do not use the
  network or long builds.
- Prevention rule: keep the check audit (`tests/test_check_audit.py`). It proves
  the checks fail by name through `scripts/check_all.py`. The direct tests
  prove each check fails alone with a clear message. Keep both.
- Prevention rule: when a check gains a new rule, add or extend a direct
  failure test for that rule and a break in the check audit in the same pull
  request.

## Cause: checks trusted hostile inputs and skipped broken files

The readiness and canon checks followed symlinks outside the repo, accepted
empty or invalid UTF-8 files as empty text, read oversized archives into
memory, and accepted duplicate or wrong-type JSON fields. A broken issue file
could stop checks on other issues, and bad flags printed usage dumps. The
shared helpers in `scripts/panel_spec.py` already refused some of these, but
the five readiness and canon checks did not apply them to every input.

- Prevention rule: reuse `scripts/panel_spec.py` safe reads and path helpers,
  and set `sys.dont_write_bytecode = True` before local imports, so checks stay
  read-only and never write bytecode into the book.
- Prevention rule: a check must refuse missing, empty, unreadable, invalid
  UTF-8, wrong-type, oversized and symlinked inputs with one plain line naming
  the path, and must keep checking other files. Never weaken a check or skip a
  broken input to make a case pass.
- Prevention rule: validate JSON with duplicate-key detection, known fields,
  exact types and bounded names, titles, permissions, IDs and lines. Allow
  unicode in story prose but reject it in metadata, IDs and archive entry
  names as the schema requires.
- Prevention rule: validate archives before use: entry count, per-entry and
  total size caps, safe paths, no duplicate or symlink entries, strict UTF-8
  entry text and a valid roles file. Refuse bad arguments with one plain
  `Error:` line and exit 1, with no usage dump.
- Prevention rule: every hardened check must give byte-identical sorted
  output under two `PYTHONHASHSEED` values, and its tests must prove broken,
  symlinked, oversized, unreadable, invalid-byte and malformed-field inputs
  fail without a traceback while a valid book and real canon pass.
- Prevention rule: canon and story text are owned by Jermont, who alone sets
  LOCKED. Report canon faults as findings and do not edit canon or story files
  to make a check green.

## Cause: check runner trusted rule output and inputs

`scripts/check_all.py` passed through child tracebacks and garbage, had no
per-rule timeout, and copied the repo without handling unreadable files.
`scripts/ci_check.py`, `scripts/doc_truth_check.py`,
`scripts/issue_script_check.py` and `scripts/roles_check.py` could crash or
turn bad arguments, symlinked paths, oversized files, invalid UTF-8, bad JSON
or broken rule scripts into tracebacks, usage dumps or silent passes.
`scripts/doc_truth_check.py` ran documented commands without validating the
script first and without stopping bytecode writes.

- Prevention rule: a rule that crashes, times out, prints garbage or exits
  nonzero without a finding must produce one plain `Error:` line naming the
  rule, with no traceback, and the remaining rules must still run. Missing or
  syntax-broken rule scripts must fail the same plain way before launch.
- Prevention rule: validate every input path for traversal, symlinks, missing
  or wrong-type entries, unreadable mode, size caps and strict UTF-8 before
  reading it. Refuse bad arguments with one plain `Error:` line and exit 1,
  with no usage dump. Keep checking other files and rules after a bad input.
- Prevention rule: run checks on a temp copy with `PYTHONDONTWRITEBYTECODE=1`
  and set `sys.dont_write_bytecode = True` before local imports. Tests must
  snapshot the repo before and after and compare output under two
  `PYTHONHASHSEED` values. A real fault must still fail by name; never weaken
  a check or hide a broken input to make a case pass.

## Cause: stale-run concurrency group keyed on the commit id cancelled nothing

`ci.yml`, `pre-push-audit.yml` and `book-backup.yml` set
`group: ${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}` with
`cancel-in-progress: true`. Each new commit made a new group, so an old run for
the same branch kept running after a new push and kept burning minutes. No test
failed: P74 requires the commit id only when `cancel-in-progress` is true, and
the old shape passed both P13 and P74.

- Prevention rule: cancel stale pull request runs with
  `group: ${{ github.workflow }}-${{ github.ref }}` and
  `cancel-in-progress: ${{ github.event_name == 'pull_request' }}` on a
  read-only job. Never put `github.sha` in the group together with
  `cancel-in-progress: true`, and never cancel a required check on `main`.
- Prevention rule: keep every job, step and required check unchanged when a
  concurrency block changes, and never edit the shared workflow copies checked
  by the canonical shared-files table (for example `alert-guard.yml`); leave
  `status.yml` alone unless its task names it.

## Cause: checks job asked for contents write only to seed LFS objects

`ci.yml` gave the `checks` job `contents: write` and pushed panel art to LFS
storage from the `c0-panels` branch on every run. All 48 panel objects were
already in LFS storage, so the write scope was not needed. The workflow
checker failed with P73 and P79: the job granted `contents: write` but its
steps only read repository content.

- Prevention rule: materialize LFS files with a read-only `git lfs pull`
  after `git lfs install --local`, and keep `lfs: false` on checkout so the
  step runs once. Never grant a write scope to a job that only reads content.
- Prevention rule: upload new LFS objects when the branch is pushed with
  `git lfs push` (or a normal git push with LFS enabled), never through a
  file API that leaves objects missing. Run the workflow checker locally
  before pushing a workflow change.

## Cause: status workflow pushed straight to protected main

The `.github/workflows/status.yml` workflow committed `docs/STATUS.md` and
`docs/layout-sample.html` on `main` and ran `git push` with no branch. `main` is
protected, so a push with the built-in token is refused, and process rule P88 in
`KingVacua/pre-push-audit` reports the workflow as a direct writer to a protected
branch.

- Prevention rule: a push-triggered or manual writer commits to a short-lived
  branch and opens or updates a pull request; never push directly to `main` and
  never weaken the process guard or add a bypass. On a pull request, update the
  pull request branch, not `main`.
- Prevention rule: keep the workflow triggers, timeout and written payload the
  same when a writer moves to a pull request. Use the built-in `github.token` only
  where the repository already uses a token, keep the top-level `permissions: {}`,
  and grant only the job scopes the job needs (`contents: write` for the branch
  push and `pull-requests: write` for the pull request).
- Prevention rule: run the process guard from `KingVacua/pre-push-audit` after a
  workflow change and check the merged `main` run, not only the pull request run.

## Cause: panel art list could drift from the art folder

`docs/art-review/missing-panels.md` started as a hand-ticked fill-in list. Art
arrives from outside the repo, so a hand-ticked Status column goes stale and no
check notices. A wrong-size or wrong-format image would also look present if
the list only checked that a file name existed.

- Prevention rule: generate the panel art list from the scripts and the art
  folder with `python scripts/art_review.py --write`, and never edit it by hand.
  Each row gets `present` only when the image passes the size and format gate,
  `bad size` or `bad format` when it fails, and `missing` when there is no file.
- Prevention rule: keep a `--check` mode that rebuilds the list in memory and
  exits 1 with a plain line when the committed file is out of date. Wire it into
  the `Panel art checks` CI step and the `panel art` gate entry, and keep the
  gate at 15 checks by using `EXTRA_RULES` in `scripts/check_all.py`.
- Prevention rule: add a direct test for each status and for stale-list failure,
  and refresh the generated list in temp-repo test fixtures before check_all
  runs.
