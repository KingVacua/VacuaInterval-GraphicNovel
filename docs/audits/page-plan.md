# Page Plan Audit

This audit covers `scripts/page_plan_check.py` and its tests under `tests/`.
The check reads the page plan before art is made and refuses a broken plan
with one plain line for each fault. It writes no files, changes no story text,
names, canon or art, and makes no network calls.

The page and panel numbers live in `script/issue-NN/script.md` today, in the
`## Page N` and `### Panel N` headings. `scripts/panel_spec.py` reads those
same headings and turns each page into panel pixel sizes. The page plan check
reads the headings and calls the existing print fit code in
`scripts/print_check.py` against `spec/print_rules.json`; it does not write a
second fit test.

Run the check from the repository root with:

`python scripts/page_plan_check.py`

It exits 0 only when the plan passes and prints one line in the form
`ok (N pages, N panels checked)`. The real repository has no issue folders
under `script/` today, so the real page plan prints:

`ok (0 pages, 0 panels checked)`

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page number is repeated or skipped | fixed | Each page heading is compared with the run of pages. A repeated page prints `FAIL: script/issue-01/script.md: page 1 is repeated.` A skipped page prints `FAIL: script/issue-01/script.md: page 2 is skipped.` A wrong `Page count` line stays the book summary check's job. |
| A panel number is repeated or skipped inside a page | fixed | Each panel heading is compared with the run of panels on its page. A repeated panel prints `FAIL: script/issue-01/script.md: page 1 panel 1 is repeated.` A skipped panel prints `FAIL: script/issue-01/script.md: page 1 panel 2 is skipped.` |
| A panel has no script id | fixed | A panel heading with no number, such as `### Panel`, prints `FAIL: script/issue-01/script.md: page 1 has a panel with no script id.` |
| Two panels share one script id | fixed | Each panel gets its script id in reading order, such as `p01`. A repeated panel keeps the same id and prints `FAIL: script/issue-01/script.md: page 1 panel 1 shares script id p01 with another panel.` |
| A panel size does not fit its page under the print rules | fixed | Each panel size comes from `scripts/panel_spec.py` and is checked with the existing `print_check.image_warnings` size cap code from `spec/print_rules.json`. A size over the page cap prints a plain `FAIL:` line naming the page, panel, id, size and cap. |
| Bad input is refused plainly | fixed | A missing, symlinked, unreadable or invalid rule file or script, a bad option and a missing `script.md` print one plain `Error:` line and exit 1. No traceback is shown. |

## Ready digest counts

`scripts/ready_digest.py` reads the same page plan and page image names. It
prints one plain line each for the whole book before its summary:

```text
Pages with art: 1
Pages without art: 0
Panels without a script id: 0
```

A planned page counts as having art when `pages/<issue>/page-NN.png` or
`page-NN.jpg` exists for its page number. The digest still refuses a missing
`pages/` folder and an empty issue list.

## Gate and wiring

`scripts/check_all.py` keeps 15 checks. The existing `panel art` gate entry
runs `scripts/page_plan_check.py` beside the print rules check, the spec drift
check and the book rehearsal, so a normal gate run covers the page plan. The
tests prove the gate still reports 15 checks and the check runs once in that
gate entry. `scripts/wiring_check.py` lists the check as a helper script run
inside another check. No workflow file changed.

## Rehearsal and tests

The book rehearsal runs the page plan check as its first step and adds
`--break page-plan`. That break duplicates the `## Page 1` heading in the fake
script, so the page plan check prints
`FAIL: script/issue-01/script.md: page 1 is repeated.` and the rehearsal prints
`CAUGHT: break 'page-plan' refused by page plan`. Every existing break still
works and the clean run passes all 10 steps.

The tests under `tests/` cover the real page plan line, the clean plan counts,
each refusal line, a print rule change that makes a panel size too large, no
network with a socket guard, bad input, and the 15 check gate.

Run the full gate with `python scripts/check_all.py`.
