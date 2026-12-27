# Test Runtime Audit 5: C14 Two-Core Suite Under 700 Seconds

This audit covers C14. The goal was to bring the full book test suite back
under 700 seconds on two cores with the same test methods and assertions. No
test method was deleted, skipped, merged or weakened. No workflow file changed,
the 900 s rule did not change, and the gate stays at 15 checks with
`OK: all 15 checks passed`.

## Before and after

Both full runs used two pinned cores. The profile command ran first, before
any change, and its log is in
[docs/audits/test-runtime-5-profile.log](test-runtime-5-profile.log).

| Run | Command | Time | Result |
| --- | --- | --- | --- |
| Before (profile) | `taskset -c 0,1 python3 -m pytest --durations=30 -q` | 1148.37 s | 782 passed, 1 skipped, 925 subtests passed |
| Before (C13 two-core baseline) | `taskset -c 0,1 python3 -B -m unittest discover -s tests` | 850.8 s | 783 methods, OK |
| After | `taskset -c 0,1 python3 -B -m unittest discover -s tests` | 619.091 s | 783 methods, OK (skipped=1) |

The test method count stayed at 783. The shell elapsed time for the after run
was 620 s. The two-core suite is now 81.9 s below the 700 s budget.

## Top slow tests from the before profile

The full 30-line list is in the profile log. The top entries were:

| Seconds | Test |
| --- | --- |
| 148.70 | `test_check_audit::CheckAudit::test_each_check_fails_on_its_own_break` |
| 23.72 | `test_first_issue_end_to_end::TestFirstIssueEndToEnd::test_walkthrough_passes_on_empty_copy` |
| 22.81 | `test_book_rehearsal::TestBookRehearsal::test_each_break_is_caught_by_its_own_step` |
| 20.86 | `test_check_audit::CheckAudit::test_clean_fake_issue_passes_every_check` |
| 20.41 | `test_check_audit::CheckAudit::test_missing_input_fails_loudly` |
| 20.08 | `test_status_summary::TestWriteStatusHardening::test_messy_tree_problems_stability_repeat_and_isolated_writes` |
| 19.09 | `test_ready_digest::TestReadyDigest::test_pages_short_and_missing_canon_name_are_carried_into_table` |
| 14.07 | `test_build_epub::TestBuildEpub::test_current_pages_build_a_valid_epub_from_repo_source` |
| 13.14 | `test_book_rehearsal::TestBookRehearsal::test_clean_issue_passes_every_step_and_removes_temp_folder` |
| 12.63 | `test_readiness_canon_hardening::TestCanonRefHardening::test_broken_and_hostile_archives_fail_plainly` |

## Hot spots found

- Repeated interpreter starts: the check runner, status writer, ship report and
  many hardening tests started a new Python process for every small check or
  helper script. On two cores this spent a large part of the suite on imports,
  source compilation and process startup.
- Copied script roots: in-process test helpers purged modules and loaded the
  same copied scripts again for every temp fixture, so the same source was
  compiled over and over.
- Repeated audit fixture setup: `test_check_audit` copied the repository and
  rebuilt the fake issue and archives for every one of its 15 check cases.
- Sequential missing-input audit: `test_missing_input_fails_loudly` ran its 15
  cases one after another even though the break audit already used two workers.
- Repeated backup round trips: every readiness, publish and status flow ran
  `book_backup.py` and `book_restore.py` as four new child processes.

## What changed

- `scripts/check_all.py` now runs ordinary script rules in-process with the
  same cwd, argv, environment, captured stdout/stderr bytes, exit code, crash
  reporting and shared time limit. It still checks script paths, still copies
  the repo, still runs the tests rule as a subprocess, and falls back to a
  subprocess if the time limit is unavailable. Output lines, check order and
  failure messages are unchanged.
- `scripts/backup_roundtrip_check.py` now runs `book_backup.py` and
  `book_restore.py` in-process with the same isolated output files, timeout,
  crash and garbage-output checks, and keeps a subprocess fallback. The backup
  archives, restore comparison and all error lines are unchanged.
- `scripts/ship_status.py` now runs its check scripts in-process with the same
  captured output, exit code, timeout to `None` and error handling, and keeps a
  subprocess fallback.
- `scripts/write_status.py` now reuses the same in-process rule runner for its
  non-test check loop, with the same pass/fail names and fallback.
- The check audit test module builds one clean template repository per test
  process and copies it for each case. It still writes the same fake issue,
  archives and git state. `test_missing_input_fails_loudly` now uses the same
  core-aware worker limit as the break audit, and keeps every case and
  assertion.
- The shared test issue support module provides a test-only in-process script
  runner and a memory cache of compiled script code keyed by source bytes. It
  writes no `__pycache__` and no files in the repo. The readiness canon
  hardening, issue ready, panel layout wiring hardening, canon drift check,
  roles check and first issue end to end tests use it for ordinary runs.
  Hash-seed checks still use fresh subprocesses.

## Budget guard

No clean guard fits inside this pass. A test cannot time the suite that
contains it, and CI runs unittest discovery directly, so adding a wall-clock
limit there needs a workflow edit, which this pass did not touch. The 900 s
rule and workflows are unchanged. The profile log and this audit record the
measured two-core time for the next runtime pass.

## Checks

- Every existing unittest method and assertion is kept.
- The full two-core command ran 783 methods in 619.091 s and ended with `OK
  (skipped=1)`.
- The gate still has 15 checks.
- `scripts/ci_check.py`, `scripts/doc_truth_check.py`,
  `scripts/wiring_check.py` and `scripts/check_write_safety.py` pass.
