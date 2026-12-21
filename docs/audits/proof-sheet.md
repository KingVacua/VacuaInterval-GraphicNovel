# Proof Sheet Audit

This audit covers `scripts/proof_sheet.py`, its call from the print check, the
`proof-sheet` rehearsal break and its tests under `tests/`. The tool reads
`script/issue-01/script.md` through `scripts/page_proof.py` and writes one
contact sheet at `build/proof/issue-01/sheet.svg`. It changes no story text,
names, canon or art, and makes no network calls.

Run the sheet by hand from the repository root with:

`python scripts/proof_sheet.py --issue 01`

The default issue is 01. A clean run prints
`ok (N pages, M panels, K pages not ready)` and exits 0. While the repo has no
`script/issue-01/script.md`, it still writes the sheet and prints
`ok (0 pages, 0 panels, 0 pages not ready)`. The `build/` folder is already
ignored by git, so no new `.gitignore` entry was needed.

The sheet shows the pages in reading order, several to a row, with one plain
label above each page such as `Page 3 — 4 panels — print ok`. Each page picture
is made by `scripts/page_proof.py`; the proof sheet does not copy the print or
panel numbers. The summary block gives the issue, page count, total panels and
the result line for the whole issue. The page label uses the existing `print ok`
wording for a passing page and `not ready` for a page that fails its page
proof.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Jermont must open many files to see all pages and check results | fixed | `scripts/proof_sheet.py` builds one contact sheet at `build/proof/issue-01/sheet.svg` with every page in reading order, several to a row, a label above each page and a summary block at the top. It imports `scripts/page_proof.py` and uses the same print and panel numbers instead of copying them. |
| The sheet accepts a bad issue or a page it cannot draw | fixed | The sheet refuses with one plain `Error:` line and exit 1 for an unknown issue, a missing script for the issue, a page with no size, a page count over the sheet limit of 32 pages, and a build folder it cannot write. Each refusal says which issue, page or path is wrong. |
| The sheet is not covered by the gate | fixed | `scripts/print_check.py` calls `scripts/proof_sheet.py` in both the `--rules-only` path and the normal path, and the gate stays at 15 checks. `scripts/wiring_check.py` lists the new script as a helper. |
| A broken page is not refused by the rehearsal | fixed | `python scripts/book_rehearsal.py --break proof-sheet` changes Page 1 Panel 2's shape to `no size`. The sheet refuses with `Error: script/issue-01/script.md: Page 1 Panel 2 has no size: shape 'no size' is not in spec/panel_rules.json.` and the rehearsal prints `FAIL proof sheet` and `CAUGHT: break 'proof-sheet' refused by proof sheet`. |
| Tests | pass | The tests cover the real repo empty state, a small clean issue passing, page order and row position, each refusal line, the print check call, the 15 check gate, the helper list, plain bad arguments, the socket guard and removal of temp files. |

Run the full gate with `python scripts/check_all.py`.
