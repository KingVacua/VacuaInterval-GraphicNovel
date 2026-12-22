# Test Runtime Audit 2

This audit covers the second pass on full test suite runtime on two cores. The
aim was to bring the suite well under the `tests` rule's 900 s limit, targeting
700 s or less on two cores, without removing a test, skipping a test or
weakening an assertion. The `tests` rule timeout and the CI job timeouts did not change, and no workflow file changed. All 653 methods and all
assertions remain.

## Measurement method

Both runs used the same command on the same machine pinned to two cores:

```text
taskset -c 0,1 python3 -B -m unittest discover -s tests -v
```

The timed run used the same small unittest result wrapper as the first audit.
It recorded each test's start and stop time, then printed the total wall time,
the test count and the 30 slowest tests. The before and after runs both ran
the same 653 unittest methods.

## Before

Total wall time on two cores: **729.912 s** (timed wrapper total 729.912 s).
B74 measured 873.4 s for the same 653 methods on its slower runner.

The five slowest tests before:

```text
  111.861  test_check_audit.CheckAudit.test_each_check_fails_on_its_own_break
   34.456  test_book_rehearsal.TestBookRehearsal.test_each_break_is_caught_by_its_own_step
   16.897  test_ready_digest.TestReadyDigest.test_summary_picks_later_missing_item_as_closest
   15.640  test_status_summary.TestWriteStatusHardening.test_messy_tree_problems_stability_repeat_and_isolated_writes
   13.258  test_ready_digest.TestReadyDigest.test_pages_short_and_missing_canon_name_are_carried_into_table
```

## Cost evidence from the slowest tests

The causes were measured, not guessed. The largest costs were:

- `scripts/check_all.py` took about 12.2 s per nested full run in a fixture
  repo. `doc truth` took about 3.6 s of that because 35 documented `--help`
  commands each started a fresh Python process. The `panel art` extra rehearsal
  with `--break lettering` took 2.5 s and `print_check.py --rules-only` took
  1.6 s.
- One clean `scripts/issue_ready.py` report took 4.34 s: its checker calls were
  all new Python processes. The two print checks took 2.9 s together, backup
  round trip took 0.71 s and the small tools took about 0.5 s.
- `scripts/print_check.py --rules-only` took 1.57 s in its own process call
  chain: page proof, proof sheet, spreads, PDF build and check, and handoff
  build and check each started a new Python process even when the caller was
  already a Python process.
- A clean `scripts/book_rehearsal.py` run took 9.31 s and `--break lettering`
  took 2.58 s. Each step started a new Python process for every chain script.
- `scripts/ready_digest.py` called `issue_ready.py` as a new process for each
  issue, and `issue_ready.py` itself started new processes for every checker.
- `scripts/doc_truth_check.py` spent about 3.2 s waiting on 35 `--help`
  subprocesses on two cores; its test count scan took about 0.5 s.
- No fixed sleeps were found in the hot tests. The only sleeps or wait loops
  are in timeout and network hardening tests, where the wait is the point of
  the check.

## After

Total wall time on two cores: **497.745 s** (timed wrapper total 497.745 s).
That is **402.3 s under** the 900 s limit (about 44.7% headroom) and **202.3 s
under** the 700 s target, with all 653 methods passing.

The five slowest tests after:

```text
   47.978  test_check_audit.CheckAudit.test_each_check_fails_on_its_own_break
   12.300  test_art_lettering.TestArtLetteringSpecFields.test_bad_spec_fields_report_field_name_in_all_tools
   10.007  test_book_rehearsal.TestBookRehearsal.test_each_break_is_caught_by_its_own_step
    9.145  test_status_summary.TestWriteStatusHardening.test_messy_tree_problems_stability_repeat_and_isolated_writes
    8.889  test_issue_status.TestIssueStatus.test_output_truth_and_json_stability
```

Measured fixtures after the changes:

- Full `check_all.py` fixture run: 12.2 s before, **6.10 s** after.
- `doc truth` fixture run: about 3.6 s before, **0.69 s** after.
- Clean `issue_ready.py` report: 4.34 s before, **1.48 s** after.
- `print_check.py --rules-only` chain: 1.57 s before, **0.81 s** after.
- `book_rehearsal.py --break lettering`: 2.58 s before, **0.94 s** after;
  clean rehearsal 9.31 s before, **3.67 s** after.

## What changed

- `scripts/print_check.py`: the page proof, proof sheet, spread, PDF build and
  PDF check helpers now load and call the sibling module's `main()` in this
  process instead of spawning a new Python process for each helper. They keep
  the same working directory, `sys.argv`, captured stdout/stderr lines and
  error wording, and the handoff helpers already used the same in-process
  pattern. The helper scripts stay real standalone tools.
- `scripts/issue_ready.py`: `run_tool` now runs each existing checker module
  in-process after the same path, symlink, size, readability, UTF-8 and syntax
  validation. It restores the working directory, `sys.argv`, `sys.path` and
  bytecode flag, captures text and tracebacks into the same `CompletedProcess`
  parsing path, and uses a real alarm timeout so a hung checker still reads
  `unknown` with the timeout reason.
- `scripts/ready_digest.py`: the per-issue readiness call now runs
  `issue_ready.py` in-process with the same script validation, timeout,
  traceback/exit checks and plain-line parsing. The report content is
  unchanged.
- `scripts/book_rehearsal.py`: `run_child` now runs each chain script's
  `main()` in-process with a temporary environment, working directory,
  `sys.argv` and captured output. It keeps the same exit code, timeout code
  and error text, and still runs the real checks on the real throwaway
  fixture. Break runs still stop at the first failed step and a clean run
  still executes all steps.
- `scripts/doc_truth_check.py`: documented `--help` commands now run their
  script in-process with raw stdout/stderr capture, traceback detection, exit
  code handling, working directory and `sys.argv` restore, and an alarm
  timeout. The same path, symlink, regular-file, size, UTF-8, syntax and
  output-garbage checks run before it. The doc scan also caches `.py` name
  lookups per repository scan instead of rescanning the tree for every token.
  Hostile tool behavior (missing, syntax error, crash, garbage bytes, nonzero
  exit, timeout, symlink and oversized file) is still covered and the
  hardening tests pass.

## Left alone and why

- `CheckAudit.test_each_check_fails_on_its_own_break`: each case still
  builds its own throwaway repo, applies its one break and runs a full
  `check_all`. It got faster because each nested gate run is faster, but the
  cases stay independent and threaded only to the available cores.
- `TestArtLetteringSpecFields.test_bad_spec_fields_report_field_name_in_all_tools`:
  it must run malformed fixtures through three real tools to prove the field
  name is reported in all of them. The loop keeps every case and its exact
  failure attribution.
- `TestIssueReady` and `TestReadyDigest` tests: each builds a different
  readiness state and runs the real report or digest. The work inside the
  tools was made in-process; the fixtures and expected tables stay separate.
- `TestWriteStatus` and `TestWriteStatusHardening` tests: each runs the real
  non-test checks on copied repos to prove status rows, repeatability and
  isolated writes. They already benefit from the faster `doc truth` check.
- `TestIssueStatus` tests: they run many real status commands to prove exact
  plain and JSON output, stability and no writes. Combining runs would remove
  cases.
- Hardening tests that wait on a timeout or local server: the wait is the
  condition being tested, so no fixed sleep was replaced there.

## Headroom

The timed suite finished at 497.745 s, which leaves **402.3 s** under the
900 s `tests` rule, about 44.7% of the limit, and is 202.3 s below the 700 s
target on this machine. The gate still runs its own rules before the tests,
and those rules now finish faster too because `doc truth`, the print helper
chain and the rehearsal run in-process. To run the fast local test pass on two
cores, see the short command in the README.
