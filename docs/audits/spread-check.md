# Spread Check Audit

This audit covers `scripts/spread_check.py`, its hook in the print check, the
`spreads` rehearsal break and its tests under `tests/`. The check reads every
`script/issue-NN/script.md` through the shared script validator and page
parser and uses the print and panel rules already in the repo. It writes no
files, changes no story text, names, canon or art, and makes no network calls.

Run the check from the repository root with:

`python scripts/spread_check.py`

It prints one summary line such as:

`ok (4 pages, 1 spreads, 0 filler pages)`

While there is no issue script, it prints the empty state
`ok (0 pages, 0 spreads, 0 filler pages)` and exits 0. A refusal prints one
plain line in the form `Error: <file>: <what is wrong>.` and exits 1, with no
traceback and no partial write.

Page markers sit on page-level lines between the `## Page N` heading and the
first `### Panel N` heading:

- `- Spread: <tag>` marks a spread half; the facing pair must have the same tag.
- `- Chapter: <name>` marks a chapter start; it must sit on a right (odd) page.
- `- Section break: <name>` names a deliberate section break.
- `filler` on its own line marks a blank filler page.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page count cannot be bound by saddle-stitch | fixed | The check requires a multiple of 4 pages and reports the exact shortfall, such as `need 2 filler pages` for a two-page script and `need 1 filler page` for a three-page script. |
| A page is out of reading order | fixed | Pages must run 1, 2, 3 and so on with no gaps, repeats or swaps. The refusal names the issue and the two page numbers involved. |
| A page is not marked on the correct side | fixed | Left pages are even and right pages are odd. A chapter start on an even page is refused with the issue, page and chapter line named. |
| A spread splits one page's panels | fixed | A two-page spread is a left page plus the following right page. When either page carries a spread tag, its facing page must carry the same tag; the refusal names both pages and both tag values. |
| A blank page or section break is silent | fixed | A page with no panels must be marked `filler` on its own line under the page heading or carry a named `Section break: ...` line. A bare `---`, `***` or `___` separator is refused as a silent section break, and an unnamed blank page is refused with the issue and page named. |
| Bad input is read or followed | fixed | The script size cap is the shared `MAX_TEXT_BYTES` limit. A symlinked script folder, issue folder or script file is refused before reading, and a path outside the repo is refused by the shared path guard. |
| The check is not covered by the gate | fixed | `scripts/print_check.py` calls `scripts/spread_check.py` in both the `--rules-only` path and the normal path, so the gate stays at 15 checks. `scripts/wiring_check.py` lists the helper. |
| A bad page count is not refused by the rehearsal | fixed | `python scripts/book_rehearsal.py --break spreads` removes Page 4 from the fake issue, so `scripts/spread_check.py` prints `Error: script/issue-01/script.md: issue-01 page count is 3; saddle-stitch needs a multiple of 4: need 1 filler page.` and the rehearsal prints `CAUGHT: break 'spreads' refused by spread check`. The `page-proof` and `proof-sheet` breaks still work. |
| Tests | pass | The spread check tests cover the empty repo, clean four-page run, two-page and odd page shortfall, chapter on a left page, chapter on a right page, mismatched and missing spread tags on either half, unnamed filler page, named filler page, named and silent section breaks, reading order, oversized script, symlinked script and folder, path outside the repo, the print check hook, the 15 check gate, plain arguments and the socket guard. |

Run the full gate with `python scripts/check_all.py`.
