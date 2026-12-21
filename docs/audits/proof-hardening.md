# Proof Tool Hardening Audit

This audit covers `scripts/page_proof.py`, `scripts/proof_sheet.py` and the
shared checks they call in `scripts/print_check.py`, `scripts/panel_spec.py`,
`scripts/layout_sheet.py`, `scripts/page_plan_check.py` and
`scripts/page_proof_check.py`. It adds no story text, names, canon or art,
changes no other workflow and keeps the gate at 15 checks.

Run the tools by hand from the repository root with:

`python scripts/page_proof.py`

`python scripts/proof_sheet.py --issue 01`

The page proof writes `proofs/issue-01/page-NN.svg` and prints
`ok (2 pages, 3 panels, 0 gaps)` for a clean two-page fixture. The proof sheet
writes `build/proof/issue-01/sheet.svg` and prints
`ok (2 pages, 3 panels, 0 pages not ready)` for the same fixture. With no
`script/issue-01/script.md`, the proof prints `ok (0 pages, 0 panels, 0 gaps)`
and the sheet still writes and prints
`ok (0 pages, 0 panels, 0 pages not ready)`.

## Gaps found and fixed

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Output path outside the repository or through a symlink | fixed | `scripts/page_proof.py --output` accepted an absolute path, a `../` path and a symlinked parent folder, and wrote the proof files outside the repository. It now resolves the output folder inside the repository, refuses an escape with `Error: output path is outside the repository`, and refuses a symlink component with `Error: <relative-folder>: path is a symlink; refusing to write through it`. The refusal line does not echo a local absolute path or personal folder name. An output folder inside the repository still works. |
| Symlinked script, build and proof inputs or outputs | fixed and verified | A symlinked `script/` folder, `script/issue-01` folder or `script/issue-01/script.md` file is refused by both tools before any read. A symlinked `build/` folder or `build/proof/issue-01` folder is refused by the sheet. A symlinked `proofs/` or `proofs/issue-01` folder, `sheet.svg` or `page-NN.svg` is refused without touching the link target. The two proof tools do not read a `pages/` folder; page image checks stay in `scripts/print_check.py`. |
| Unreadable script folder showed the wrong reason | fixed | `scripts/page_proof.py` checked for a symlink before checking folder readability, so a `script/issue-01` folder with mode `000` printed a false symlink line. It now checks the script folder and issue folder in order and prints `Error: script/: cannot read folder: permission denied` or `Error: script/issue-01: cannot read folder: permission denied`. A missing `script.md`, an unreadable `script.md` and a missing script folder still give their own plain lines or the empty state. |
| Huge or invalid script file | fixed | The shared 8 MiB file cap already refused an oversized `script.md`. Both proof tools still accepted a garbage script, a line over 100,000 characters or more than 100 pages, and printed `ok` for zero pages or wrote over 100 proofs. Both tools now run the shared script validator with the page-count agreement check before building any model. A missing title, overlong line, too many lines or pages, or bad top or panel field stops with one plain `Error:` line naming the file and line. |
| Page count over limits | fixed and verified | The sheet keeps its existing 32-page limit and exact line `Error: script/issue-01/script.md: Page 33 is over the sheet page count (max 32).` for a 33-page script. The page proof now refuses more than 100 pages through the shared script cap and writes no proof files. Empty and small clean inputs still pass. |
| Unwritable build or proofs folder and read-only outputs | fixed and verified | The sheet already refused a read-only build folder and now also refuses a read-only `sheet.svg`. The page proof previously overwrote a read-only `page-NN.svg` and only failed late in a read-only folder with a traceback-free but vague message. It now checks every output path component and every existing proof file before writing: a read-only folder prints `Error: proofs/issue-01: cannot write proof: permission denied`, a read-only parent prints `Error: proofs: cannot write proof: permission denied`, and a read-only proof file prints `Error: proofs/issue-01/page-01.svg: cannot replace: permission denied` and stays byte-for-byte. |
| Stale proof cleanup removed files before a refusal | fixed | The page proof deleted earlier `page-NN.svg` files while scanning old proofs, so a later symlinked or wrong-type old file left the folder partially deleted. It now preflights every old `page-*.svg` and every target before any write: a symlink prints `Error: proofs/issue-01/page-02.svg: path is a symlink; refusing to write through it`, a folder prints `Error: proofs/issue-01/page-02.svg: not a regular file`, and old proofs stay whole. |
| Half-written output or failed replace | verified and tightened | Both tools build each SVG in a temp file in the output folder, flush it, sync it, then replace the target. The page proof now prepares all temp files before replacing any target and removes every leftover temp file on failure. The sheet and page proof recheck the target just before replace. A simulated full-disk replace failure keeps the old sheet or proof byte-for-byte, removes the temp file and prints one plain `Error:` line such as `Error: build/proof/issue-01/sheet.svg: cannot write sheet: write failed`. |
| File changed between read and write | fixed | A script could change after it was read and before the sheet or proofs were written, while the tool still printed `ok`. Both tools now take a bounded content fingerprint of the issue script before reading the model and check it again after drawing and before writing. A change, deletion or new symlink prints `Error: script/issue-01/script.md: script changed while building the proof; run it again` or `...while building the sheet; run it again` and leaves old output unchanged. |
| Caption text could fake a panel frame count | fixed | The frame counter matched the text `class="panel-frame"` anywhere in the SVG, including inside a panel label. A valid caption with those words marked a good page `not ready` in the sheet and failed the page proof check. Both counters now match only `<rect class="panel-frame"`, so the real frame count is used. |
| Proof check temp output after the output rule | fixed and verified | `scripts/page_proof_check.py` used to pass a system temp folder outside the repository to `page_proof.py --output`, which the new output rule refuses. It now copies only the validated print rules, panel rules and issue script into a throwaway temp repository and runs the proof there with a relative output folder. It still writes nothing in the repository, removes its temp folder, checks the same proof files and frame counts, and the print check hook and 15-check gate stay unchanged. |
| Plain errors, no leak, socket guard and temp cleanup | verified | All refusals use repo-relative paths, print one `Error:` line with exit 1 and show no traceback or local root path. The new hardening tests run child Python with a socket guard that blocks network use and use private temp folders that are empty after each case. |

## Exact lines the tools print now

- Clean sheet fixture: `ok (2 pages, 3 panels, 0 pages not ready)`
- Empty sheet: `ok (0 pages, 0 panels, 0 pages not ready)`
- Clean page proof: `ok (2 pages, 3 panels, 0 gaps)`
- Empty page proof: `ok (0 pages, 0 panels, 0 gaps)`
- Bad page or panel size:
  `Error: script/issue-01/script.md: Page 1 Panel 2 has no size: shape 'no size' is not in spec/panel_rules.json.`
- Output escape: `Error: output path is outside the repository`
- Symlinked output: `Error: proofs/issue-01: path is a symlink; refusing to write through it`
- Read-only proofs folder: `Error: proofs/issue-01: cannot write proof: permission denied`
- Read-only proof file: `Error: proofs/issue-01/page-01.svg: cannot replace: permission denied`
- Script changed during the run:
  `Error: script/issue-01/script.md: script changed while building the proof; run it again`
- Script changed while building the sheet:
  `Error: script/issue-01/script.md: script changed while building the sheet; run it again`
- Sheet page limit:
  `Error: script/issue-01/script.md: Page 33 is over the sheet page count (max 32).`

## Gate, breaks and tests

`scripts/check_all.py` still reports `OK: all 15 checks passed`. The existing
`python scripts/book_rehearsal.py --break page-proof` and
`python scripts/book_rehearsal.py --break proof-sheet` cases still print their
matching `CAUGHT:` line with the same no-size refusal. The new hardening tests
under `tests/` cover each row above in both directions where it applies: bad
input refused without a traceback or outside write, and clean input still
passing. Existing proof, print, page plan and audit tests stay green. No
workflow file changed.

## Left for Jermont

Nothing is needed from Jermont for this hardening pass. Run
`python scripts/page_proof.py` or `python scripts/proof_sheet.py --issue 01`
when a real issue script exists to see the generated SVGs.
