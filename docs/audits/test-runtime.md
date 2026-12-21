# Test Runtime Audit

This audit covers the full test suite runtime on two cores. The aim was to
bring the suite well under the `tests` rule's 900 s limit without removing a
test, skipping a test or weakening an assertion. The `tests` rule timeout and
the CI job timeouts did not change, and no workflow file changed.

## Measurement method

Both runs used the same command on the same machine pinned to two cores:

```text
taskset -c 0,1 python3 -B -m unittest discover -s tests -v
```

The timed run used a small unittest result wrapper around that discovery. It
recorded each test's start and stop time, then printed the total wall time,
the test count and the 30 slowest tests. The suite ran with the same test
methods both before and after: 597.

## Before

Total wall time on two cores: **986.223 s** (timed wrapper total 987.130 s).

The 30 slowest tests before:

```text
  283.242  test_check_audit.CheckAudit.test_each_check_fails_on_its_own_break
   64.196  test_book_rehearsal.TestBookRehearsal.test_each_break_is_caught_by_its_own_step
   28.544  test_ready_digest.TestReadyDigest.test_summary_picks_later_missing_item_as_closest
   22.900  test_ready_digest.TestReadyDigest.test_pages_short_and_missing_canon_name_are_carried_into_table
   18.404  test_status_summary.TestWriteStatusHardening.test_messy_tree_problems_stability_repeat_and_isolated_writes
   17.943  test_check_audit.CheckAudit.test_clean_fake_issue_passes_every_check
   17.705  test_first_issue_end_to_end.TestFirstIssueEndToEnd.test_walkthrough_passes_on_empty_copy
   15.216  test_ready_digest.TestReadyDigest.test_table_for_ready_and_not_ready_issue_with_summary
   12.918  test_ready_digest.TestReadyDigest.test_summary_names_closest_not_ready_issue
   12.645  test_ready_digest.TestReadyDigest.test_reports_art_pages_and_panels_without_script_id
   12.553  test_art_lettering.TestArtLetteringSpecFields.test_bad_spec_fields_report_field_name_in_all_tools
    9.115  test_write_status.TestWriteStatus.test_one_fake_issue_reports_counts
    9.056  test_write_status.TestWriteStatus.test_write_failure_exits_1
    9.003  test_write_status.TestWriteStatus.test_check_failure_is_listed_with_its_name
    8.886  test_book_rehearsal.TestBookRehearsal.test_epub_access_break_names_the_image_without_alt
    8.855  test_write_status.TestWriteStatus.test_empty_book_writes_zeros_and_three_next_steps
    8.647  test_issue_status.TestIssueStatus.test_output_truth_and_json_stability
    8.552  test_ready_digest.TestReadyDigest.test_write_flag_matches_stdout_and_stays_inside_repo
    8.386  test_check_audit.CheckAudit.test_missing_input_fails_loudly
    8.188  test_ready_digest.TestReadyDigest.test_table_for_unknown_issue_with_summary
    7.993  test_issue_ready.TestIssueReady.test_canon_name_missing_from_baseline_is_not_ready
    7.827  test_book_rehearsal.TestBookRehearsal.test_clean_issue_passes_every_step_and_removes_temp_folder
    7.647  test_book_rehearsal.TestBookRehearsal.test_spec_drift_break_is_caught_by_spec_drift_step
    7.609  test_book_rehearsal.TestBookRehearsal.test_continuity_break_names_duplicate_and_role_gap
    7.429  test_book_rehearsal.TestBookRehearsal.test_page_art_break_names_the_page_without_art
    7.203  test_book_rehearsal.TestBookRehearsal.test_break_not_caught_exits_nonzero
    6.937  test_issue_ready.TestIssueReady.test_all_names_first_missing_for_each_issue
    6.171  test_issue_ready.TestIssueReady.test_pages_folder_missing_or_empty_is_not_ready
    5.904  test_ready_digest.TestReadyDigest.test_missing_pages_folder_reports_empty_state
    5.155  test_status_backup_hardening.WriteStatusCase.test_bad_arguments_and_status_paths_fail_plainly_without_writes
```

## Cost evidence from the slowest tests

The causes were measured, not guessed. The largest costs were:

- `scripts/check_all.py` took about 20.4 s per nested full run. The two main
  items were the `doc truth` check at 5.58 s and the `panel art` extra
  rehearsal with `--break lettering` at 9.25 s. The audit test runs full
  `check_all` once for each of 15 breaks, so those two costs repeated 15 times
  and drove the 283 s test.
- `doc truth` spent about 5.6 s running 31 unique documented `--help`
  commands one after another. Each subprocess took about 0.1 to 0.6 s.
- The rehearsal with `--break lettering` spent about 5.7 s in
  `scripts/issue_ready.py` and about 1.3 s in the print check. The clean chain
  and the break run also executed steps after the matching step had already
  failed.
- One `issue_ready.py` run cost about 4.9 s: the two print checks took about
  1.55 s each, the backup round trip took 0.91 s and the small tools took
  about 0.9 s.
- `scripts/ready_digest.py` called `issue_ready.py --all` for the rows and
  then `issue_ready.py --issue` again for every issue, duplicating about 4.5 s
  of work per issue.
- A `write_status.py` test ran the non-test checks sequentially for about
  9 s, including the `doc truth` check in each run.
- No fixed sleeps were found in the hot tests. The only sleeps or wait loops
  are in timeout and network hardening tests, where the wait is the point of
  the check.

## After

Total wall time on two cores: **655.908 s** (timed wrapper total 656.334 s).
That is **244.1 s under** the 900 s limit, about 27.1% headroom, with all test
methods passing (597).

The 30 slowest tests after:

```text
  103.175  test_check_audit.CheckAudit.test_each_check_fails_on_its_own_break
   30.151  test_book_rehearsal.TestBookRehearsal.test_each_break_is_caught_by_its_own_step
   15.992  test_ready_digest.TestReadyDigest.test_summary_picks_later_missing_item_as_closest
   15.114  test_ready_digest.TestReadyDigest.test_pages_short_and_missing_canon_name_are_carried_into_table
   14.704  test_status_summary.TestWriteStatusHardening.test_messy_tree_problems_stability_repeat_and_isolated_writes
   12.012  test_art_lettering.TestArtLetteringSpecFields.test_bad_spec_fields_report_field_name_in_all_tools
   11.500  test_first_issue_end_to_end.TestFirstIssueEndToEnd.test_walkthrough_passes_on_empty_copy
   10.386  test_check_audit.CheckAudit.test_clean_fake_issue_passes_every_check
    8.837  test_issue_status.TestIssueStatus.test_output_truth_and_json_stability
    8.608  test_ready_digest.TestReadyDigest.test_reports_art_pages_and_panels_without_script_id
    8.278  test_ready_digest.TestReadyDigest.test_table_for_ready_and_not_ready_issue_with_summary
    8.136  test_ready_digest.TestReadyDigest.test_summary_names_closest_not_ready_issue
    8.119  test_issue_ready.TestIssueReady.test_canon_name_missing_from_baseline_is_not_ready
    7.137  test_write_status.TestWriteStatus.test_check_failure_is_listed_with_its_name
    7.094  test_issue_ready.TestIssueReady.test_all_names_first_missing_for_each_issue
    7.071  test_book_rehearsal.TestBookRehearsal.test_clean_issue_passes_every_step_and_removes_temp_folder
    6.970  test_write_status.TestWriteStatus.test_one_fake_issue_reports_counts
    6.906  test_book_rehearsal.TestBookRehearsal.test_break_not_caught_exits_nonzero
    6.905  test_write_status.TestWriteStatus.test_empty_book_writes_zeros_and_three_next_steps
    6.878  test_write_status.TestWriteStatus.test_write_failure_exits_1
    6.347  test_check_audit.CheckAudit.test_missing_input_fails_loudly
    5.954  test_issue_ready.TestIssueReady.test_pages_folder_missing_or_empty_is_not_ready
    5.190  test_status_backup_hardening.WriteStatusCase.test_bad_arguments_and_status_paths_fail_plainly_without_writes
    4.534  test_issue_status.TestIssueStatus.test_bad_arguments_one_plain_error_line
    4.394  test_readiness_canon_hardening.TestCanonRefHardening.test_broken_and_hostile_archives_fail_plainly
    4.372  test_ready_digest.TestReadyDigest.test_write_flag_matches_stdout_and_stays_inside_repo
    4.306  test_panel_layout_wiring_hardening.TestBadScriptInputs.test_corrupt_headings_and_sizes_fail_plainly
    4.079  test_ready_digest.TestReadyDigest.test_table_for_unknown_issue_with_summary
    4.071  test_readiness_canon_hardening.TestReadinessHardening.test_bad_book_roles_json_fails_plainly
    3.968  test_issue_ready.TestIssueReady.test_all_exit_zero_when_every_issue_is_ready
```

## What changed

- `scripts/doc_truth_check.py`: unique documented scripts now run their
  `--help` check through a small thread pool (up to four workers) and fill the
  same result cache. Output and error order stay deterministic because the doc
  scan still reports in document order. Every documented command still runs as
  a real subprocess and must exit 0.
- `scripts/book_rehearsal.py`: a `--break` run stops after the first failed
  step, because the matching refusal and the exit code are already proven.
  A clean run still executes all 12 steps. Every break still breaks the real
  input and checks the exact refusal wording.
- The book rehearsal tests: the class reuses the real rehearsal result for a
  break name across tests that check different lines of the same output. The
  first test still runs the real command. The two tests that mutate the copied
  repo or expect an uncaught break bypass the cache. Break results are shared
  only after the real subprocess run and cleanup check.
- `scripts/ready_digest.py`: each scripted issue is read with one
  `issue_ready.py --issue` call instead of `--all` plus a second `--issue`
  call. The printed table, page counts, canon state, first missing item, image
  names and summary are unchanged. The missing-script and empty fallbacks are
  kept.
- The check audit test: the 15 independent break cases run in a thread pool
  bounded to the available cores (two on this machine, up to four on CI).
  Each case still builds its own throwaway repo, applies its one break and
  runs a full `check_all`; the test still asserts that only that check failed.

## Left alone and why

- `TestBookRehearsal.test_clean_issue_passes_every_step_and_removes_temp_folder`
  and `test_break_not_caught_exits_nonzero`: a clean run must execute all 12
  steps end to end, and the not-caught case must run the chain without the
  matching refusal. Both are real end-to-end proofs.
- `TestWriteStatusHardening.test_messy_tree_problems_stability_repeat_and_isolated_writes`
  and the four `TestWriteStatus` tests: each runs the real non-test checks on
  a copied repo to prove the status table, repeatability and write failures.
  They were left as full checks; they already benefit from the faster `doc
  truth` check.
- `TestIssueStatus.test_output_truth_and_json_stability`: it runs many real
  status commands to prove exact plain and JSON output, stability and no
  writes. Combining runs would remove cases.
- `TestArtLetteringSpecFields.test_bad_spec_fields_report_field_name_in_all_tools`:
  it must run 31 malformed fixtures through three real tools to prove the
  field name is reported in all of them. The loop is left intact so each
  subtest keeps its exact failure attribution.
- `TestReadyDigest` tests: each builds a different readiness state and runs
  the real digest. The duplicate issue work was removed in the tool; merging
  fixtures would drop distinct expected tables.
- Hardening tests that wait on a timeout or a local server: the wait is the
  condition being tested, so no fixed sleep was replaced there.

## Headroom

The timed suite finished at 655.9 s (wrapper total 656.3 s), which leaves
**244.1 s** under the 900 s `tests` rule, about 27.1% of the limit. The gate
still runs its own rules
before the tests, and those rules now also finish faster because `doc truth`
and the rehearsal break run faster. To run the fast local test pass on two
cores, see the short command in the README.
