# Page Proof Audit

This audit covers `scripts/page_proof.py`, `scripts/page_proof_check.py`, their
print check hook, the `page-proof` rehearsal break and their tests under
`tests/`. The tools read `script/issue-01/script.md` and the existing print
and panel rules, then write one plain SVG proof for each page. They change no
story text, names, canon or art, and make no network calls.

Run the proof by hand from the repository root with:

`python scripts/page_proof.py`

It writes `proofs/issue-01/page-NN.svg` and prints
`ok (N pages, M panels, 0 gaps)`. The `proofs/` folder is ignored by git, like
`build/`, because the SVG files are generated and not hand-edited.

Run the proof check with:

`python scripts/page_proof_check.py`

It runs the proof into a temp folder for the real repository, checks the SVG
file count and panel frame count against the page plan, writes nothing in the
repository, and prints one line in the form
`ok (N pages, M panels, 0 gaps)`.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page has no proof picture before art exists | fixed | `scripts/page_proof.py` reads the `## Page N` and `### Panel N` blocks and the print and panel rules, then writes one SVG per page to `proofs/issue-01/page-NN.svg`. Each proof shows the bleed box, the trim box, the safe margin, and one numbered frame per panel placed from the panel spec, with the panel caption or first dialogue line cut to fit. It draws no picture and no text art. |
| The proof disagrees with the page plan check | fixed | The proof calls the same `scripts/page_plan_check.py` page parsing and panel fit checks before it writes any SVG. A skipped or repeated page or panel, a page with no panels, a missing panel block or a panel with no size stops with one plain `Error:` line naming the page and panel and exits 1. |
| A panel has no size | fixed | A shape that is not in `spec/panel_rules.json`, a missing default shape, or a shape missing its positive width or height ratio stops the proof with `Error: script/issue-01/script.md: Page N Panel M has no size: ...` and exits 1. |
| The proof check is a separate gate check | fixed | `scripts/page_proof_check.py` is called from `scripts/print_check.py`, including the `--rules-only` path used by the `panel art` gate entry. The gate still reports 15 checks. `scripts/wiring_check.py` lists the new scripts as helpers. |
| A broken proof would pass the rehearsal | fixed | `python scripts/book_rehearsal.py --break page-proof` changes the shape of Page 1 Panel 2 to one with no size. The proof refuses with `Error: script/issue-01/script.md: Page 1 Panel 2 has no size: shape 'no size' is not in spec/panel_rules.json.` and the rehearsal prints `CAUGHT: break 'page-proof' refused by page proof`. |
| Tests | pass | The page proof tests under `tests/` cover one SVG per page, the frame count equal to the panel count, the bleed box larger than the trim box, the page and panel labels, missing page and panel refusals, the no-size refusal, the empty repository ok line, the proof check temp folder, the missing frame error, the print check hook and the 15 check gate. |

Run the full gate with `python scripts/check_all.py`.
