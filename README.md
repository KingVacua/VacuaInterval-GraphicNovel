# VacuaInterval Graphic Novel

Language: en

Production repo for the VacuaInterval graphic novel. Runs in parallel with the Unacceptable Online game. Shared lore lives in the VacuaInterval-Canon repo and is never redefined here.

See [docs/STATUS.md](docs/STATUS.md) for the one-page status of the book and canon.

See [docs/layout-sample.html](docs/layout-sample.html) for a sample page layout sheet; open the raw file on a phone.

See [docs/HOW-THE-BOOK-IS-MADE.md](docs/HOW-THE-BOOK-IS-MADE.md) for the folders, roles, commands and canon rule in one page.

See [docs/FIRST-ISSUE.md](docs/FIRST-ISSUE.md) for a step-by-step walkthrough from an empty repo to issue 1.

See [docs/CANON-SOURCES.md](docs/CANON-SOURCES.md) for the canon map: what sets canon, what is open working material, and what is shared source.

See [docs/PANEL-ART-SPEC.md](docs/PANEL-ART-SPEC.md) for the panel image sizes, format and check rules.

## Structure
- `script/` one folder per issue, written from `_ISSUE_TEMPLATE.md`
- `panels/` pencils, inks, colors (large files tracked with Git LFS)
- `lettering/` balloons, captions, SFX, fonts list
- `story-bible/` arcs, pacing, issue outlines (characters and factions come from Canon)
- `roles.json` who may change what

## Workflow
1. Outline in `story-bible/`, script in `script/issue-XX/`.
2. Art in `panels/issue-XX/`, lettering after art is approved.
3. Everything lands through pull requests approved by the owner.
4. If a story beat changes canon, open the change in the Canon repo first and note it in CANON-CHANGELOG.md.

Start a new issue with `python scripts/new_issue.py issue-02`; it creates `script/issue-02/script.md` and `lettering/issue-02.md` through the shared safe writer, with empty writing sections and a commented lettering example. See [docs/audits/new-issue.md](docs/audits/new-issue.md).

## Layout sheet for writing

Run `python scripts/panel_spec.py --sheet 1` to write `build/spec/issue-01.md`
and `build/spec/issue-01.json` from one issue folder under `script/`. The sheet
shows each page, the panels in reading order, each panel id and shape, the safe
margin, the lettering box in characters per line and lines, and a plain note
when a panel is likely to hold too much dialogue. Add `- Shape: full width`
(or another allowed shape) to a panel; if it is omitted the sheet uses the
default shape for the number of panels on the page.

The rules are data in `spec/panel_rules.json`: allowed shapes, safe margin,
words-per-panel budget and line limits. Change that file to change the rules.
The sheet is for planning page breaks, panel shapes and lettering space. It
does not decide art direction, staging, line weights or dialogue wording:
owner decides.

## Print check for pages

Run `python scripts/print_check.py <page-image-or-folder>` (or add
`--sheet 1`) before a page file goes to the printer. The check reads
`spec/print_rules.json` and `spec/panel_rules.json`. It refuses a page whose
pixel size does not reach the required 300 pixels per inch, a page with no
bleed area, a page whose art does not reach the trim, a page whose sides do
not match the page shape, and a file that is not a readable PNG or JPEG or is
a symlink. It warns, and still finishes, for a page above the size cap, a page
in the wrong colour space, a page whose layout-sheet panel boxes land inside
the safe margin, and a page count that differs from the layout sheet. All
print numbers and the colour space note are data in `spec/print_rules.json`;
Jermont changes only that JSON. `python scripts/print_check.py --rules-only`
checks the rule files with no page images and runs inside the existing gate,
so the gate stays at 15 checks.

## Print preflight

Run `python scripts/preflight.py` to check the whole book for print. It reads
`spec/print_rules.json`, `spec/panel_rules.json`, the issue scripts, the
lettering files and [docs/art-review/missing-panels.md](docs/art-review/missing-panels.md).
It prints one table with one row per page and PASS, FAIL or UNARTED for each
rule, plus a final count:

- Page size: every page uses the trim size recorded once in
  `spec/print_rules.json`, with the pixel size each page needs at 300 pixels
  per inch.
- Safe margins: no panel box, art box or lettering box sits inside the safe
  margin on any edge.
- Gutter: the inner margin must be at least the gutter width. No book file
  records the gutter width, so the rule is listed as DECISION NEEDED at the
  end of the report and is left out of PASS and FAIL.
- Bleed: a panel that runs to the page edge extends past the trim line by the
  bleed amount.
- Panel boxes: every panel box is inside the printable area and no two panel
  boxes overlap.
- Lettering: the fit pass shrinks and re-wraps each balloon and caption in
  small steps until it fits its panel box, then records the font size, the
  lines and whether the text was shrunk. A panel that still does not fit at
  the minimum size fails with its panel id, its word and character count and
  the smallest size it would need. The report also lists the overflow in
  millimetres per panel, worst first.
- Missing art: cross-checks the missing panel art list. A page with no art is
  UNARTED, never PASS.

Every run writes [docs/preflight.md](docs/preflight.md) and the same data as
JSON in [docs/preflight.json](docs/preflight.json). It exits 1 when a page
breaks a rule or the input is missing. It runs in the `Print preflight` step
of `.github/workflows/ci.yml` and in the `panel art` gate entry of
`scripts/check_all.py`, so the gate stays at 15 checks.

## Lettering fit

Run `python scripts/preflight.py` (or `python scripts/lettering_fit.py`) to
make every panel fit its lettering. The pass reads each panel's text box and
the page size, tries the largest allowed font size first, and steps down the
allowed list until the words wrap inside the panel. It never cuts or rewrites
a word and never changes a line of dialogue. The chosen font size, the wrapped
lines, the line break positions and whether the text was shrunk are written as
computed fields in [docs/lettering.json](docs/lettering.json), next to the
authored panel fields, which are kept as they are. The findings are in
[docs/lettering.md](docs/lettering.md): every shrunk panel and every panel that
could not fit, most severe first. A panel that cannot fit after the last
allowed step is listed with its panel id, how much text it holds and the
smallest size it would need, and it fails the `Lettering` rule in the print
preflight.

The allowed font sizes, the minimum size and the step are PLACEHOLDER numbers
for Jermont in `spec/lettering_fit.json`. Replace those numbers to change the
rules; no code change is needed. The adversarial attack list and exact refusal
lines are in [docs/audits/lettering-hardening.md](docs/audits/lettering-hardening.md).

## Missing art review

Run `python scripts/art_review.py` to print which scripted panels still have
no art file and the required pixel size for each missing panel. It reads
`script/issue-NN/script.md` and the file names under `panels/issue-NN/`; it
never writes a file and never prints story text. It prints one block per issue
with each missing panel as `Page 1 Panel 2 (panel p02): needs 1632 x 1224
pixels`, a `Missing panels: N` line for the issue, and one `Total missing
panels: N` line at the end. It exits 0 even when panels are missing; a broken
script, symlinked input or bad argument prints one plain `Error:` line and
exits 1.

Run `python scripts/art_review.py --write` to regenerate
[docs/art-review/missing-panels.md](docs/art-review/missing-panels.md) from the
scripts and the art folder. Each panel row has issue, page, panel id, required
size and Status: `present` when an image exists and passes the size and format
gate, `bad size` or `bad format` when an image exists but fails the gate, and
`missing` when there is no image file. The list ends with the missing panel
count for each issue and the total. Do not edit the file by hand.

Run `python scripts/art_review.py --check` to build the same list in memory and
fail when the committed list is out of date. It runs in the `Panel art checks`
step of `.github/workflows/ci.yml` and in the `panel art` gate entry of
`scripts/check_all.py`, so the list cannot drift and the gate stays at 15
checks.

Run `python3 scripts/art_queue.py` to write the draw-ready queue for the missing
panels in issues 02 and 03 at [docs/art-review/draw-queue.json](docs/art-review/draw-queue.json)
and [docs/art-review/draw-queue.md](docs/art-review/draw-queue.md), with one
record per missing panel and four decisions marked waiting for Jermont. It runs
inside the `panel art` gate entry through `--check`, so the gate stays at 15
checks. See [docs/audits/art-queue.md](docs/audits/art-queue.md).
Each record also reports the drawn state and actual image size, and the report gives missing, ready, drawn and waiting counts per issue from the files on disk.

Run `python scripts/art_drift.py` to write [docs/art-review/art-drift.json](docs/art-review/art-drift.json)
and [docs/art-review/art-drift.md](docs/art-review/art-drift.md). It compares
every drawn panel with its scene brief, pose record and review record, and
flags drift or unchecked panels. `--check` fails only when the committed
report is out of date and runs in the `panel art` gate entry, so the gate stays
at 15 checks. See [docs/audits/art-drift.md](docs/audits/art-drift.md).

## LFS check for art

Run `python scripts/lfs_check.py` to catch a Git LFS page or panel file that
was never really fetched. It reads only the first 200 bytes of each file in
`panels/`, `pages/` and `lettering/`, checks `.gitattributes` covers the
picture types the repo uses, and warns on an uncovered picture over the print
size cap. A pointer refuses with one plain line and exit 1:
`Error: <path> is an LFS pointer, not a picture. Run git lfs pull.`
A clean repo prints `ok (0 files checked, 0 pointers found, 0 types not covered)`
and exits 0. The check runs inside the existing print check and book rehearsal,
so the gate stays at 15 checks. See [docs/audits/lfs-check.md](docs/audits/lfs-check.md).

Every book tool writes through one shared helper; see [docs/audits/write-safety.md](docs/audits/write-safety.md).
The helper's refusal cases and attack checks are in [docs/audits/write-safety-2.md](docs/audits/write-safety-2.md).

## Continuity check for names

Run `python scripts/continuity_check.py` to read every
`script/issue-NN/script.md` and build one table of named people, places and
things. A name spelled two ways across issues -- differing only by case,
spacing, hyphen or a small spelling edit -- refuses with one plain line and
exit 1:
`Error: <name> also appears as <other name> in <file>:<line>. Pick one spelling.`
A name that has a role in one issue and appears with no role in another issue
prints one plain warning and exits 0:
`Warning: <name> has no role in <file>. Other issues give it <role>.`
A clean repo prints `ok (N names checked, 0 duplicates, 0 role gaps)` and exits
0. The check reports only, never edits a script and never decides which
spelling is right. Canon reference names are left to the canon reference
check. It runs inside the panel art gate entry, so the gate stays at 15 checks.
See [docs/audits/continuity.md](docs/audits/continuity.md).

Run `python scripts/book_rehearsal.py --break continuity` to add a second fake
issue with a hyphen spelling of one name and a repeated name with no role. The
continuity check step runs first and refuses it with both the `Error:` and
`Warning:` lines above. The `panel art` gate entry runs this check beside the
other book checks, so the gate stays at 15 checks.

Run `python scripts/spec_drift_check.py` to check that `spec/panel_rules.json` and `spec/print_rules.json` agree; it runs inside the panel art gate entry, so the gate stays at 15 checks. See [docs/audits/spec-drift.md](docs/audits/spec-drift.md).

Run `python scripts/page_plan_check.py` to refuse repeated or skipped page and panel numbers, a panel with no script id, two panels with one script id, and a panel size that does not fit its page under `spec/print_rules.json`; a missing or empty `script/` folder prints `ok (0 pages, 0 panels checked)`, and it runs inside the panel art gate entry, so the gate stays at 15 checks. See [docs/audits/page-plan.md](docs/audits/page-plan.md).

Run `python scripts/epub_access_check.py build/unacceptable.epub` to check that every image has alt text, every page has art, the package has a language, the navigation matches the spine order, links stay inside the package, and no file is listed twice; the existing `EPUB build` workflow step runs it, so the gate stays at 15 checks. See [docs/audits/epub-access.md](docs/audits/epub-access.md).

## Ready check for one issue

Run `python scripts/issue_ready.py --issue issue-01` to print one short report
for one issue before it goes to the printer. It prints one line for each item:
script, panel spec, dialogue budget, page images, pages, print rules, lettering,
canon references, canon and backup. Each line says ready, not ready or unknown
with the reason in plain words. It calls the existing checkers and reads page
images from `pages/<issue>/`. It exits 0 when every item is ready and 1 when
any item is not ready or unknown. Bad input and a report it cannot write print
one plain `Error:` line and exit 1. Use `python scripts/issue_ready.py --all`
for one summary line per issue, and add `--report <path>` to save the report.
The lettering item calls the existing lettering check, so it reports when a
caption or balloon does not fit its panel box. The tool is a helper script and
is not an extra gate check, so the gate stays at 15 checks.

## Page proof for issue 01

Run `python scripts/page_proof.py` to read `script/issue-01/script.md` and
write one plain SVG proof per page to `proofs/issue-01/page-NN.svg`. Each
proof shows the bleed box, the trim box, the safe margin and one numbered
frame per panel placed from the panel spec, with a plain label inside each
frame holding the panel caption or first dialogue line, cut to fit. No picture
and no text art is drawn. The `proofs/` folder is generated and is ignored by
git, like `build/`. A clean run prints `ok (N pages, M panels, 0 gaps)`. A
missing page, missing panel or panel with no size prints one plain `Error:`
line naming the page and panel and exits 1. `--output` must stay inside the
repository and must not use a symlink. A bad path, a read-only output folder
or a script that changes during the run prints one plain `Error:` line and
exits 1. See [docs/audits/page-proof.md](docs/audits/page-proof.md) and
[docs/audits/proof-hardening.md](docs/audits/proof-hardening.md).

Run `python scripts/page_proof_check.py` to run the proof into a temp folder
for the real repository and compare the page SVG files and frame counts with
the page plan. It prints one line: `ok (N pages, M panels, 0 gaps)`. It runs
inside the existing print check, so the gate stays at 15 checks.

## Proof sheet for an issue

Run `python scripts/proof_sheet.py --issue 01` to build one contact sheet at
`build/proof/issue-01/sheet.svg`. The default issue is 01. The sheet shows
every page in reading order, several to a row, each page at a small readable
size with a plain label above it such as `Page 3 — 4 panels — print ok`. Each
page picture comes from `scripts/page_proof.py`, so the sheet uses the same
print and panel numbers. A summary block at the top shows the issue, page
count, total panels and one result line such as
`ok (12 pages, 47 panels, 0 pages not ready)`.

While there is no `script/issue-01/script.md`, the sheet still writes and
prints the empty state: `ok (0 pages, 0 panels, 0 pages not ready)`. An unknown
issue, missing script, page with no size, page count over the sheet limit,
symlinked or read-only build path, or script that changes during the run
prints one plain `Error:` line and exits 1. The
print check calls the sheet, so a normal gate run covers it and the gate stays
at 15 checks. See [docs/audits/proof-sheet.md](docs/audits/proof-sheet.md) and
[docs/audits/proof-hardening.md](docs/audits/proof-hardening.md).

## Print pagination and spreads

Run `python scripts/spread_check.py` to read every `script/issue-NN/script.md`
and check saddle-stitch pagination before printing. It requires a page count
that is a multiple of 4 and reports the exact shortfall, such as
`need 2 filler pages`. Left pages are even and right pages are odd, so a page
out of reading order, a chapter start on a left page, a mismatched spread tag
or an unnamed blank page prints one plain `Error:` line naming the issue and
pages and exits 1. Page-level markers sit under the page heading: `- Spread:
<tag>` for a spread half, `- Chapter: <name>` for a chapter start, `- Section
break: <name>` for a named break, and `filler` on its own line for a blank
filler page. A clean run prints one summary line such as
`ok (4 pages, 1 spreads, 0 filler pages)`; an empty repo prints
`ok (0 pages, 0 spreads, 0 filler pages)`. The check runs inside the print
check, so the gate stays at 15 checks. See
[docs/audits/spread-check.md](docs/audits/spread-check.md).

## Print PDF

Run `python scripts/build_pdf.py` to build one print PDF per issue from
`pages/<issue>/` into `build/pdf/<issue>.pdf`. Page order and count come from
the issue script through the shared page plan and spread check, and page size,
bleed, trim and pixels per inch come from `spec/print_rules.json`. Each PDF
page has the full page size with bleed and the art sits on the trim. Missing
page images, wrong size or shape, a page count not a multiple of 4, a missing
pages folder for a named issue, an unwritable output folder, a path outside
the repo, a symlink input and an image too large each print one plain refusal
line and exit 1. An empty repo prints `ok (0 issues, 0 pages written)` and
exits 0. The build writes a small valid PDF itself with the Python standard
library, because the repo has no requirements file that guarantees a PDF
library on CI. The build writes each PDF to a temp file and renames it into
place only when it is complete; bad input prints one plain `Error:` line and
leaves no partial PDF behind. Page images use the `spec/print_rules.json` size
cap and the built PDF cap is 256 MB. See
[docs/audits/pdf-hardening.md](docs/audits/pdf-hardening.md).

Run `python scripts/pdf_check.py` to read the built PDFs back and print one
line, `ok (N pages, M matched pages, 0 problems)`, proving page count, page
size, page trim and page order with no missing page. A wrong page, page size
or image prints one plain `Error:` line naming the page number and exits 1.
Both tools run inside `print_check.py --rules-only` and the book rehearsal, so
the gate stays at 15 checks. See [docs/audits/build-pdf.md](docs/audits/build-pdf.md).

## Printer handoff

Run `python scripts/print_handoff.py` to build one printer-ready folder per
issue at `build/handoff/<issue>/`. It calls `scripts/build_pdf.py` for the
built PDF and adds `delivery-note.txt` and `checklist.txt`. The note lists the
issue, page count, trim size, bleed, pixels per inch, paper side, spread rule,
date and every file with its size in bytes. An empty repo prints
`ok (0 issues, 0 folders written)` and exits 0. A clean run prints
`ok (1 issues, 1 folders written)`.

Run `python scripts/handoff_check.py` to read the folders back and print
`ok (3 files, 11 note lines, 0 problems)`. It refuses a missing or wrong note
line, a file the note names that is absent, an unnamed file in the folder, a
symlink, an unwritable path and a folder over the 300 MB total cap with one
plain `Error:` line naming the file or value. Both tools run inside
`print_check.py --rules-only` and the book rehearsal `handoff` step, so the
gate stays at 15 checks. See
[docs/audits/print-handoff.md](docs/audits/print-handoff.md).
The adversarial hardening audit for both handoff tools is in
[docs/audits/handoff-hardening.md](docs/audits/handoff-hardening.md).

## Book rehearsal

Run `python scripts/book_rehearsal.py` to build one throwaway issue in a temp
folder from `script/_ISSUE_TEMPLATE.md` and run the real chain: continuity
check, page plan, script check, panel spec, dialogue budget, LFS check, print
check, lettering check, spec drift, canon reference check, `issue_ready.py`,
the EPUB access check, the PDF build and check and the printer handoff build
and check. It creates a
script, a layout sheet, lettering that fits, page images at the print rules
size and ppi, fake panel images, a fake EPUB and a local canon fixture in the
temp folder. It prints one `PASS` or `FAIL` line per step, the EPUB access
`ok` line, the PDF check `ok` line and the handoff check `ok` line, removes
the temp folder and makes no
network calls. It exits 0 when every step passes and 1 when any step fails.

Run `python scripts/book_rehearsal.py --break lettering` to break one realistic
thing and prove the matching step still refuses it. Other break names are
`page-plan`, `script`, `panel-spec`, `dialogue-budget`, `print-check`, `bleed`,
`panel-id`, `margin`, `spec-drift`, `canon`, `issue-ready`, `missing-page`,
`unknown-canon-name`, `epub-access`, `page-art`, `lfs`, `continuity`,
`page-proof`, `proof-sheet`, `spreads`, `pdf`, `handoff`, `publish-symlink` and
`empty-repo`. Run
`python scripts/book_rehearsal.py --break pdf` to drop page 4 from the built
fixture PDF and expect the PDF check to refuse with
`Error: build/pdf/issue-01.pdf: page 4 is missing (PDF has 3 pages, expected 4)`.
Run
`python scripts/book_rehearsal.py --break page-proof` to drop Page 1 Panel 2's
size and expect the proof to refuse with
`Error: script/issue-01/script.md: Page 1 Panel 2 has no size: shape 'no size'
is not in spec/panel_rules.json.` Run
`python scripts/book_rehearsal.py --break proof-sheet` to drop the same size
and expect the sheet to refuse with that same line. Run
`python scripts/book_rehearsal.py --break spreads` to remove Page 4 and expect
the spread check to refuse with
`Error: script/issue-01/script.md: issue-01 page count is 3; saddle-stitch
needs a multiple of 4: need 1 filler page.` Run
`python scripts/book_rehearsal.py --break handoff` to remove `checklist.txt`
from the finished handoff folder and expect `handoff_check.py` to refuse with
`Error: build/handoff/issue-01: note names missing file: checklist.txt`.
The rehearsal prints which step caught the break and exits 0 only when that is
the matching step. A clean run executes all 14 steps; a break run stops at the
first failed step. The `panel art` gate entry runs the rehearsal with
`--break lettering`, so the gate stays at 15 checks and stays fast. See
[docs/audits/book-rehearsal.md](docs/audits/book-rehearsal.md).

## Weekly readiness digest

Run `python scripts/ready_digest.py` to print one Markdown table for every
issue. It calls `scripts/issue_ready.py` once per scripted issue and does not copy its rules. The
table has columns for the issue id, ready yes/no/unknown, the page count as
found/expected, canon as `ok` or the missing baseline name, the first missing
thing, and the page image names under `pages/<issue>/`. Three plain lines give
pages with art, pages without art, and panels without a script id. A summary
line gives the ready count and names the issue closest to ready. The tool makes no
network calls and prints no token, secret or personal name. When `pages/`,
`script/` or an issue folder is missing or empty it prints plain lines such as
`No pages yet.` and `No script yet.` with zero counts and exits 0; it exits 1
with one plain line for a real fault such as an unreadable file or a broken
page plan.

Run `python scripts/ready_digest.py --write build/ready-digest.md` to print the
same table and also save it inside the repository. The weekly
`.github/workflows/ready-digest.yml` workflow runs every Monday at 09:52 UTC
and on demand. It uses the built-in token only, opens or updates one issue
titled `Book readiness` with the label `report`, and closes that issue when
every issue is ready. It searches by title first and updates the same issue
in place, including a closed one, so it never opens a second issue. The table and the issue also show each issue's page count as found/expected and canon as `ok` or the missing baseline name. See
[docs/audits/ready-digest.md](docs/audits/ready-digest.md). The cause and
prevention rule for scheduled workflow concurrency groups are in
[docs/audits/scheduled-concurrency.md](docs/audits/scheduled-concurrency.md).

## What the check does, and does not do

`scripts/ci_check.py` checks integrity, merge markers and secret shapes on every
push and pull request.

`scripts/issue_script_check.py` checks every folder under `script/`: it requires
`script.md` with the template sections, page and panel numbers in order with no gaps
or repeats, and every panel filled. Empty folders and `_ISSUE_TEMPLATE.md` pass.

`scripts/canon_ref_check.py` checks every issue's `Canon references` line against
`KingVacua/VacuaInterval-Canon`; it fails on an unknown reference or an unreachable canon source.

`python scripts/canon_live_check.py --canon ../VacuaInterval-Canon` checks live canon paths, Canon IDs and changelog lines from a local clone path; without a clone it prints one line and exits 0, and CI runs it with the Canon repo checked out beside the book.

`scripts/lettering_check.py` checks that each issue's lettering matches the panels
the script asks to letter, and fails when an entry is missing, extra or
duplicated, when a field line is empty, or when a lettering line is over 200
characters. The file shape is `lettering/issue-NN.md` with one `## Page N` /
`### Panel N` entry per panel. It also measures each caption, balloon,
dialogue and SFX line against the panel lettering box from
`spec/panel_rules.json` and the layout sheet: the panel shape sets the
characters per line and the line count, and the panel box must stay inside the
safe margin. It refuses a word longer than the line width and text that needs
more lines than the box holds. Entries out of layout sheet reading order give
one warning line and still pass. The last line is a summary with the panels
checked, the balloons and captions, and the fullest box as a fraction of its
limit.

`scripts/art_check.py` checks that every scripted panel has an image in
`panels/issue-NN/` and every image belongs to a scripted panel. Names follow the
existing rule `issue-NN_pPP_<stage>.<ext>` (for example `issue-01_p03_inks.png`),
where `PP` is the panel number in reading order across the issue. Every stage
image must be a valid PNG or JPEG, at least 1000 x 750 pixels, and the exact
pixel size for its panel. `scripts/panel_spec.py` prints the size for each
panel from the page layout rules; see [docs/PANEL-ART-SPEC.md](docs/PANEL-ART-SPEC.md).
All three refuse symlinked or outside inputs and print plain lines naming bad
files or fields, with no traceback.

`python scripts/build_preview.py [issue-number]` builds a read-only HTML preview
at `build/issue-NN.html` (ignored by git) for one issue or all issues. It shows
each page and panel with its script text, its panel image or a `missing` mark,
and its lettering entry.

`python scripts/publish_check.py issue-01` runs the real ship steps in order
(issue ready, print order and spreads, PDF build and PDF check, print handoff,
EPUB build, EPUB access, reader build), prints one line per step and one final
`PUBLISH:` line. With no issue name it checks every issue; an empty repo prints
`PUBLISH: nothing to ship (0 issues, 0 folders written)`. The final line is
`PUBLISH: issue-01 ready to ship (print pack, EPUB, reader)` only when every
step passes, or `PUBLISH: issue-01 not ready: <first missing thing>`.

`python scripts/publish_pack.py issue-01` runs the same check and, only when
it passes, writes `build/publish/issue-01/` with the handoff files, the EPUB,
the reader HTML and `ship-note.txt`. The whole folder has a 400 MB cap, is
staged in a temp folder and swapped into place in one step, and temp files are
cleared on failure. See
[docs/audits/publish-check.md](docs/audits/publish-check.md) for the audit,
refusal lines and rehearsal break.

The publish tools refuse a symlinked or read-only output path, clean stale temp
folders before a new run, refuse a single oversized file or a folder over the
400 MB cap before writing the bulk, and keep an earlier good folder unchanged
when a write fails. When an issue is not ready, the check lists every blocker
on its own line before the final `PUBLISH:` line. Run
`python scripts/book_rehearsal.py --break publish-symlink` to see the symlink
refusal. See [docs/audits/publish-hardening.md](docs/audits/publish-hardening.md)
for the hardening audit and refusal lines.

`python scripts/ship_status.py` runs the existing checks for every issue and
writes `build/ship-status.md`, with one `SHIP: issue-NN ready` or
`SHIP: issue-NN not ready` line per issue and one line per blocker naming the
file and the exact number needed. `python scripts/art_sizes.py` writes
`build/art-sizes/<issue>.md` with the exact pixel size for each page and panel
with bleed, without bleed and the safe-margin box, using the same numbers as
`scripts/print_check.py` and `scripts/page_proof.py`. Both are read-only
helpers inside the existing `panel art` check and keep the gate at 15 checks.
See [docs/audits/ship-status.md](docs/audits/ship-status.md) for both file
shapes, the guards and a real example. The hardening audit for both helpers
is in [docs/audits/ship-hardening.md](docs/audits/ship-hardening.md); it lists
the refusal lines and the attack cases. The whole print pack coverage extension,
including page folders without a script, is in
[docs/audits/ship-extend.md](docs/audits/ship-extend.md).
Pack report hardening audit: [docs/audits/ship-pack-hardening.md](docs/audits/ship-pack-hardening.md).

`scripts/roles_check.py` reads `roles.json` and checks that the person who made a
change may change each touched area:

- issue scripts under `script/` or `issues/` -> writer or editor (`script.write`)
- outlines under `story-bible/` -> writer or editor (`outline.write`)
- art under `panels/` (or `art/`) -> penciller for `pencils/`, inker for `inks/`,
  colorist for `colors/` or `flats/`, or editor (`panels.write`)
- `lettering/` files -> letterer or editor (`lettering.write`)
- `roles.json`, `.github/workflows/` and the repo root -> editor or founder only (`*`)
- `docs/` and `tests/` -> anyone listed in `roles.json`
- any other file not in the map -> editor only fallback (founder `*` also passes)

It fails and names the file, the person, the permission needed and who is
allowed when a change is outside that person's role. An unlisted person fails by
name. A missing, malformed or incomplete `roles.json` fails with the missing
part named.

`python scripts/check_all.py` runs every check and all tests in a fixed order,
prints one line per check, and exits 1 if any fails.

For the fast local test pass used in the runtime audit on two cores, run
`taskset -c 0,1 python3 -B -m unittest discover -s tests` (on Windows, use
the same unittest discover command without `taskset`). See
[docs/audits/test-runtime-2.md](docs/audits/test-runtime-2.md) for the second
test runtime audit: before and after two-core timings, the slowest tests and
the in-process helper changes. See
[docs/audits/test-runtime-3.md](docs/audits/test-runtime-3.md) for the helper
timeout hardening audit: the gaps found, the shared nested deadline guard and
the slow-helper checks. See
[docs/audits/test-runtime-4.md](docs/audits/test-runtime-4.md) for the B83
two-core runtime audit: before and after timings, the hot spots fixed and the
shared in-process test helpers. See [docs/audits/test-runtime-5.md](docs/audits/test-runtime-5.md) for the C14 two-core runtime pass: profile log, hot spots fixed and before/after seconds.

See [docs/CROSS-CHECK.md](docs/CROSS-CHECK.md) for the audit table: every check
in `scripts/check_all.py` and the break it catches.

`scripts/wiring_check.py` fails if a check or test file is not run by a workflow
in `.github/workflows/`, or if a workflow runs a file that does not exist.

`python scripts/book_summary.py` prints a plain summary of how much of the book
exists: issues, pages, panels scripted, panels with art and panels with lettering.
It reports without failing on an empty repo and reads issue folders in numeric
order. It exits 1 when `script/` is missing, when an issue folder has files but
no `script.md`, when a `Page count` line disagrees with the scripted pages, or
when a script is a symlink, is not valid UTF-8, cannot be read or has a malformed
`Canon references` line. In the last cases it prints one plain line naming the
folder and still prints the summary for the rest.

`python scripts/readiness.py` reads the book and canon fresh and prints what is
missing before issue 1, including counts, empty roles and the first three next actions.

`scripts/doc_truth_check.py` exists so the README, docs and workflow comments do
not drift from the repo as it grows. It checks that files and scripts named in
the docs exist, documented commands run with `--help`, stated test and check
counts match the repo, and named workflows exist in `.github/workflows/`. A
stated test count may be off by up to two tests. Fix the docs in the same change
that changes the fact.

The content folders are empty: `script/` holds only a template and a README,
`panels/` and `lettering/` hold only READMEs, and `story-bible/` holds the
narrative standard and its README. So a green check
means the rules ran. It does not mean an issue script or art has passed review,
because nothing has been written yet.
