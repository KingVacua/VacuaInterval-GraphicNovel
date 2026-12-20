# Book Rehearsal Audit

This audit covers `scripts/book_rehearsal.py` and its tests under `tests/`.
The rehearsal builds one throwaway issue in a temp folder and runs the real book
chain on it, the way the site's launch rehearsal does. It changes no story text,
names, canon or art, and it makes no network calls.

Run the clean chain with `python scripts/book_rehearsal.py`. Run one break with
`python scripts/book_rehearsal.py --break lettering` (or another break name
listed below).

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Each check is tested alone; nobody shows one issue passes every step end to end | fixed | The rehearsal copies the repo's own `scripts/`, `spec/`, `roles.json` and `script/_ISSUE_TEMPLATE.md` into a temp folder. It creates `issue-01` with `scripts/new_issue.py` from the repo template, fills it with fake test text only, adds lettering that fits, two page images at the print rules size and ppi, and a local canon archive. It then runs the real chain in order: script check, panel spec, dialogue budget, print check, lettering check, canon reference check and `issue_ready.py`. It prints one `PASS` or `FAIL` line per step, a final result line with the elapsed time, and removes the temp folder. It exits 0 only when every step passes and 1 when any step fails. |
| A step must still refuse when the thing it guards is broken | fixed | `--break <step>` breaks one realistic thing and expects the matching step to refuse it with the existing wording: `script` leaves Page 1 Panel 2 with no filled field (`panel is empty`); `panel-spec` puts a shape that is not in `spec/panel_rules.json` on a panel; `dialogue-budget` writes 31 words of dialogue; `print-check` makes a page image under the ppi floor; `bleed` makes a page image with no bleed; `lettering` makes a balloon need 9 lines in an 8-line box; `panel-id` adds a lettering entry for a panel id not in the script; `margin` sets the safe margin to 2 rem so a panel box lands inside it; `canon` names `CHR-999`, which no canon source holds; `issue-ready` removes one page image so the ready report disagrees on the page count. Each break is caught by its own step, and the rehearsal prints `CAUGHT: break '<name>' refused by <step>`. It exits 0 only when the matching step catches the break, and 1 when it does not. |
| Network access or leftover files | pass | The rehearsal sets `CANON_ARCHIVE_URL` to a local zip fixture it makes inside the temp folder, so the canon check and the ready report read a local file and never call the network. The tests run every subprocess with a network guard that blocks sockets and name lookups, set a bogus `CANON_ARCHIVE_URL` in the parent environment to prove it is overridden, and assert the temp folder is empty after each run. The rehearsal prints no token, secret or personal name. |
| Gate size and speed | pass | `scripts/check_all.py` keeps 15 checks. The existing `panel art` gate entry runs the rehearsal once with `--break lettering` beside the print rules check, so a normal gate run exercises one break and stays fast. `scripts/wiring_check.py` lists `book_rehearsal.py` as a helper script, and the existing test step runs its tests. No workflow file changed. |
| Fallback breaks for each step | pass | Besides the breaks named in the brief, `panel-spec`, `dialogue-budget` and `issue-ready` each have one break of their own, so every step in the chain has a break that only its own step catches first. |
| Test coverage | pass | The tests cover the clean issue passing every step, every break caught by its own step with the existing wording, the exit code when a break is caught and when it is not, a clean run that fails when a step is broken, the network guard blocking a real socket attempt, the temp folder removal, the help output and plain bad-argument errors. |

Run the full gate with `python scripts/check_all.py`.
