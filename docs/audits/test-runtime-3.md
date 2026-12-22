# Test Runtime Audit 3: In-Process Helper Time Limits

This audit covers the in-process helper changes from the second runtime audit.
The aim was to keep the speed win and make every helper time limit real. A
stuck helper must end with a clear failure line inside its budget instead of
hanging the suite. No workflow file changed, the `tests` rule timeout and CI
timeouts did not change, and the gate stays at 15 checks. All existing
unittest methods and assertions remain.

## What the audit found

- `scripts/print_check.py`: both in-process helper wrappers
  (`_run_helper_module` and `_run_handoff_module`) had no wall-clock limit.
  A helper that blocked, and helper module loading itself, could hang the
  whole test suite with nothing to stop it. These were the largest gaps.
- `scripts/issue_ready.py`: `run_tool` used its own `signal.setitimer` alarm.
  A nested call replaced the outer handler and timer, then cleared the timer
  on exit. That reset or cancelled an outer deadline. The timeout class was a
  `BaseException`, so an ordinary `except Exception` did not swallow it, and
  the wrapper did not retry after a timeout.
- `scripts/ready_digest.py`: `run_issue_ready_lines` used a hardcoded 900 s
  alarm with no test override. Because `issue_ready.py` reset the same global
  timer for each checker, the digest's outer 900 s deadline could be lost
  during a long report. The timeout was a `BaseException` and did not retry.
- `scripts/book_rehearsal.py`: `run_child` set a per-step alarm, but a nested
  `ready_digest.py` or `issue_ready.py` call replaced and cleared it. The step
  budget could therefore be lost. The timeout was a `BaseException` and did
  not retry.
- `scripts/doc_truth_check.py`: `run_help` had a working alarm for slow
  `--help` helpers, but it was one-shot: a helper that caught the timeout and
  kept running could escape it. Nested calls could also reset the clock.
- The audit also checked all helpers called in-process for
  `except BaseException` retry loops. None of these helpers has one.
  `book_backup.py` and `book_restore.py` catch `BaseException`, but they run
  as separate subprocesses, not inside the test process. The new guard still
  covers a helper that swallows a timeout once or forever.
- The old wrappers skipped the alarm when not on the main thread. The new
  guard refuses to run a helper without a real limit instead of running it
  unbounded.

## What changed

- Added `scripts/timeout_guard.py` with one shared deadline stack. Each limit
  records an absolute deadline. A nested call can only make the active timer
  earlier, not reset or cancel an outer deadline. Leaving an inner call
  re-arms the remaining outer deadline. Timeout exceptions carry their owner
  and derive from `BaseException`, so a helper's ordinary `except Exception`
  does not swallow them.
- A timeout is re-delivered every 50 ms if a helper catches it and keeps
  running. After more than four swallowed alarms, the guard writes the clear
  failure line and exits 124 so a catch-all loop cannot hang the suite.
- Wired all five wrappers to the shared guard: `print_check.py`,
  `issue_ready.py`, `ready_digest.py`, `book_rehearsal.py` and
  `doc_truth_check.py`. `print_check.py` now limits helper imports and calls
  in both helper wrappers. `issue_ready.py` limits imports and calls in
  `run_tool`. `ready_digest.py` limits imports and calls in
  `run_issue_ready_lines`. `book_rehearsal.py` limits imports and calls in
  `run_child`. `doc_truth_check.py` limits imports and calls in `run_help`.
- Added validated environment overrides for tests while keeping the same
  defaults: `PRINT_CHECK_HELPER_TIMEOUT` defaults to 300 s,
  `ISSUE_READY_TOOL_TIMEOUT` to 300 s, `READY_DIGEST_TIMEOUT` to 900 s,
  `BOOK_REHEARSAL_STEP_TIMEOUT` to 180 s, and the existing
  `DOC_TRUTH_COMMAND_TIMEOUT` stays 30 s. Bad values print one plain error.
- Added `timeout_guard.py` to the helper script list in
  `scripts/wiring_check.py`; it is not a new gate check.
- Added the runtime timeout guard test module with these unittest methods:
  - `test_nested_time_limit_keeps_outer_deadline_and_restores_it`
  - `test_doc_truth_slow_swallow_and_stuck_helpers_stop_in_budget`
  - `test_print_check_regular_and_handoff_helpers_stop_in_budget`
  - `test_issue_ready_slow_checker_ends_as_unknown_in_budget`
  - `test_ready_digest_outer_deadline_is_not_reset_by_issue_ready`
  - `test_book_rehearsal_step_stops_in_budget`
  - `test_every_wrapper_uses_the_shared_time_limit`
  - `test_break_removing_a_time_limit_fails_the_guard`

## New guard checks

The slow-helper checks replace one helper with a 60 s sleep or a catch-all
retry loop and run the real tool in a subprocess with a 0.2 s budget. They
check the clear failure line, no traceback, and a finish well inside the
budget. The catch-all case ends with exit 124 and one plain line that names the
helper script path and says it timed out on `--help` after 0.2 seconds.
The nested checks prove the outer `ready_digest.py` deadline still fires
while `issue_ready.py` is inside a slow checker, so the nested call does not
reset the clock. The static guard checks every wrapper imports and uses
`time_limit` from `timeout_guard` and has no private signal timer. The break
check copies the scripts, removes a `time_limit` call and the import, and
asserts the guard reports the break.

## Before and after timings

Before this audit, the merged B75 two-core run was **497.745 s** for 653
unittest methods. The new test file alone took 4.629 s on this machine. The
124 targeted existing hardening and tool methods took 118.311 s.

After this audit, the full two-core timed run was **510.090 s** for 661
unittest methods. The slowest methods stay the same kind of real fixture runs
as before; the guard adds only small context-manager work around each helper
call. The exact timed gate line was captured separately after the changes.

## Headroom

The full two-core run stays well under the 900 s `tests` rule. All helper
calls still run in the same process; no per-call subprocess fallback was
added. To run the fast local test pass on two cores, see the short command in
the README.
