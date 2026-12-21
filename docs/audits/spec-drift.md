# Spec Drift Audit

This audit covers `scripts/spec_drift_check.py`. The check reads
`spec/panel_rules.json` and `spec/print_rules.json` and refuses when the two
rule files disagree about a number they both describe. It writes no files,
changes no story text, names, canon or art, and makes no network calls.

Run the check with `python scripts/spec_drift_check.py`. It exits 0 only when
the two files agree and 1 when any disagreement is found.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| The two rule files drift apart | fixed | The check compares the print page shape against trim plus two bleeds, the panel safe margin against the print safe area, the line and character limits against the print page width and height, and any value both files name at the same key path, such as `version`. Each disagreement prints one plain `FAIL:` line naming both values. |
| A value exists in only one file | pass | Each value held by only one file prints one `Note:` line that names the file that holds it and the file that does not. For example: `Note: spec/panel_rules.json holds safe_margin; spec/print_rules.json does not.` A note never fails the check, so a note-only run still exits 0. |
| Safe margin and print safe area use different units | fixed | The panel `safe_margin` is converted from `rem` or `px` with the layout page width of 56rem and the print trim width, or from `in` or `mm` directly. The print safe area is the `safe_area` value when `spec/print_rules.json` names one; otherwise it is the bleed on each side. A larger safe margin prints `FAIL: spec/panel_rules.json safe_margin 2rem is larger than the print safe area of 0.125in at 300 ppi.` |
| Page shape disagrees with trim plus bleed | fixed | The page width and height in inches and millimetres must equal the trim size plus the bleed on each side within the print check tolerance, and the page shape ratio must match within `shape_tolerance`. For example: `FAIL: spec/print_rules.json page_size height 10.637in does not match trim height 10.187in plus 2 x bleed 0.125in = 10.437in.` |
| Line and character limits do not fit the print page | fixed | A full-width line is measured at 1rem per character on the 56rem layout page, mapped to the print trim width. A line count is measured the same way against the print trim height. For example: `FAIL: spec/panel_rules.json line_limits characters_per_line 57 needs 6.743in, larger than the print width of 6.625in.` |
| A shared value differs | fixed | The check walks both JSON objects at the same key path and compares any scalar value both files name. For example: `FAIL: spec/panel_rules.json version 2 does not match spec/print_rules.json version 1.` |
| Bad input is refused plainly | fixed | Missing, symlinked, unreadable, non-object, duplicate-key or invalid JSON rule files print one plain `Error:` line and exit 1. Bad arguments print one plain `Error:` line. No traceback is shown. |
| Gate size and workflows | pass | The check runs inside the existing `panel art` gate entry beside the print rules check and the book rehearsal. `scripts/check_all.py` still reports 15 checks. `scripts/wiring_check.py` lists `spec_drift_check.py` as a helper script, and the existing test step runs its tests. No workflow file changed. |
| Test coverage | pass | The tests cover the real rule files agreeing, each disagreement refusing with its exact line, a note-only case exiting 0, the gate staying at 15 checks, the network guard blocking sockets during a run, and plain bad-input errors. |

Run the full gate with `python scripts/check_all.py`.
