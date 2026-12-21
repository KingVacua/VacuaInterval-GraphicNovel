# Check Runner Hardening Audit

This audit covers `scripts/check_all.py`, `scripts/ci_check.py`,
`scripts/doc_truth_check.py`, `scripts/issue_script_check.py` and
`scripts/roles_check.py` on temp copies and hostile inputs. Each row is one
risk: checked and already safe, or fixed in this change. Coverage is in the
new check runner hardening test suite.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Rule script crashes, times out, prints garbage or exits nonzero without a finding | fixed | `scripts/check_all.py` now turns a crashed rule, a timed-out rule, non-UTF-8 or control-character output, huge output and a nonzero exit with no finding into one plain `Error:` line naming the rule. No traceback is printed and the later rules still run. `CHECK_ALL_RULE_TIMEOUT` sets the per-rule timeout and rejects bad values. |
| Missing or syntax-broken rule scripts | fixed | Before running a rule, `scripts/check_all.py` checks the script path for traversal, symlinks, missing or wrong-type files, unreadable mode, oversized content and Python syntax errors. Each gives one plain finding naming the rule and the script; the other rules still run. |
| Bad, missing, symlinked or oversized inputs | fixed | `scripts/doc_truth_check.py` refuses bad roots, symlinked or wrong-type docs, workflows and test files, and invalid UTF-8, unreadable or oversized text with one plain `Error:` line. It validates documented script commands before running `--help`, uses a bytecode-free child environment and collapses crashes, timeouts and garbage output into one finding naming the script while other docs keep being checked. `scripts/ci_check.py` checks git listing failure, roles JSON shape and every tracked path for symlink, missing, wrong-type, unreadable, oversized and invalid UTF-8 input. `scripts/issue_script_check.py` refuses bad roots, symlinked folders or scripts, empty, unreadable, oversized or invalid UTF-8 scripts, and huge page or panel numbers without a traceback, and keeps checking other issues. `scripts/roles_check.py` validates roles JSON, duplicate keys, wrong types and permissions, and refuses bad `--root`, `--files-from`, actor and git inputs with one plain line. |
| Bad arguments and unknown flags | fixed | All five scripts print one `Error:` line and exit 1 for bad flags, extra arguments or missing option values, with no usage dump. A sole help flag prints usage and exits 0. |
| Checks run on temp copies and never write into the repo | fixed | `scripts/check_all.py` copies the repo into a fresh temp folder before running checks and removes it afterward. It copies unreadable files as placeholders so one bad rule file does not stop the copy. Rules run with `PYTHONDONTWRITEBYTECODE=1`, and the other four scripts set `sys.dont_write_bytecode` before local imports and do not write into the repo under test. Tests snapshot the repo tree before and after and confirm no files or bytecode appear. |
| Deterministic output and order | fixed | All five scripts sort their findings, errors and file lists. The adversarial tests run the checks under two `PYTHONHASHSEED` values and compare stdout and stderr byte for byte. |
| Real faults always fail and never pass silently | pass | Existing content checks stay in place and were not weakened. Bad content still fails with a finding, a broken rule script still fails by name, and roles permission faults still report `may not change it`. Missing or broken inputs no longer pass silently. |
| Existing checks, CI and ownership | pass | `scripts/check_all.py` keeps its 15 checks in order, the check table in `docs/CROSS-CHECK.md` still matches, and `tests/test_check_audit.py` and the existing check tests stay green. No canon or story text was edited. Any canon findings from earlier work remain queued for Jermont, who alone sets LOCKED. |
| Full gate jobs time out or a nested end-to-end run repeats the test suite | fixed | `.github/workflows/pre-push-audit.yml` and `.github/workflows/status.yml` give their single job 20 minutes so the full gate can finish. The end-to-end first-issue test passes `CHECK_ALL_SKIP_TESTS=1` to the inner `scripts/check_all.py` run. `scripts/check_all.py` skips only the `tests` step for that marker, keeps all 15 checks in its list, prints `SKIP tests (CHECK_ALL_SKIP_TESTS=1)` and checks the other 14 named checks. A normal run still runs the `tests` step and prints `OK: all 15 checks passed`. The check runner tests show that the marker skips only the failing tests step and that the check count stays 15. |

## Prevention rule: CI-GATE-TIMEOUT-AND-NESTED-E2E

Name: `CI-GATE-TIMEOUT-AND-NESTED-E2E`

A CI job that runs the full gate must have a timeout bigger than the gate's real time. An end-to-end test that runs the gate itself must not re-run the full test suite inside the copy.

Run the full gate with `python scripts/check_all.py`.
