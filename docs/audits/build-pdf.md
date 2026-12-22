# Build PDF Audit

This audit covers `scripts/build_pdf.py` and `scripts/pdf_check.py`. They turn
finished page images into a print PDF and read it back to prove page count, page
size, page order and page images. They change no story text, names, canon or
art, and they make no network calls.

## What it does

`scripts/build_pdf.py` reads page order and page count from the issue script
through the shared page plan and spread check. It reads page size, bleed, trim
and pixels per inch from `spec/print_rules.json`. Page images are read from
`pages/<issue>/` in print order as `page-NN.png` or `page-NN.jpg`. Each PDF page
has the full page size with bleed in its MediaBox and BleedBox, and the trim box
inside the bleed. The page image is drawn on the full page so the art sits on
the trim. Output goes to `build/pdf/<issue>.pdf`.

With no `--issue`, the build handles every scripted issue that has a
`pages/<issue>/` folder, so an issue with no finished pages yet is skipped. A
named issue with no pages folder is refused. An empty repo prints
`ok (0 issues, 0 pages written)` and exits 0.

The build writes a small valid PDF itself with the Python standard library
(`zlib` and PDF streams) instead of adding a PDF library. The repository has no
normal requirements file that installs packages for the checks, so no PDF
library is guaranteed on CI. The writer embeds PNG image data with
FlateDecode and PNG predictors, embeds JPEG data with DCTDecode, handles alpha
with an SMask, and writes deterministic PDF objects and an xref table. Every
number comes from `spec/print_rules.json`; only the PDF unit constant of 72
points per inch is used to convert inches to PDF page units.

`scripts/pdf_check.py` reads the built PDFs back and compares them with the
same script order, page images and `spec/print_rules.json`. It prints one line,
`ok (N pages, M matched pages, 0 problems)`, proving page count, page size,
trim box, page order and that no page image is missing. With no built PDFs it
prints `ok (0 pages, 0 matched pages, 0 problems)` and exits 0. A wrong page,
page size, trim box or image prints one plain `Error:` line naming the page
number and exits 1.

## Refusal lines

Each refusal is one plain line and exits 1:

- Missing page image: `Error: pages/issue-01/: page 3 image is missing (expected page-03.png or page-03.jpg)`
- Wrong page shape: `Error: pages/issue-01/page-02.png: sides do not match the page shape: image is 3056 x 1988 pixels, page shape is 6.625 x 10.187 in`
- Wrong pixel size: `Error: pages/issue-01/page-02.png: pixel size does not reach the required 300 pixels per inch (ppi) at the page size: ...`
- Page count not a multiple of 4: `Error: script/issue-01/script.md: issue-01 page count is 3; saddle-stitch needs a multiple of 4: need 1 filler page.`
- Missing pages folder for a named issue: `Error: pages/issue-02/: folder is missing`
- Output folder not writable: `Error: cannot write build/pdf/issue-01.pdf: folder is read-only`
- Path outside the repo: `Error: ../outside: path is outside the repository`
- Symlink input: `Error: pages/issue-01/page-01.png: path is a symlink; refusing to read outside the repo`
- Image too large: `Error: pages/issue-01/page-01.png: image is too large: page is above the size cap: file is 1.1 MB, cap is 0 MB`

The PDF check refuses a wrong built PDF with one plain line naming the page:

- Missing page: `Error: build/pdf/issue-01.pdf: page 4 is missing (PDF has 3 pages, expected 4)`
- Wrong page size: `Error: build/pdf/issue-01.pdf: page 2 size is 400 x 600 pt, expected 495 x 751.464 pt`
- Wrong page order: `Error: build/pdf/issue-01.pdf: page 1 image does not match pages/issue-01/page-01.png`

## Commands

Build every issue with finished pages:

`python scripts/build_pdf.py`

Check every built PDF:

`python scripts/pdf_check.py`

Build or check one issue:

`python scripts/build_pdf.py --issue issue-01`

`python scripts/pdf_check.py --issue issue-01`

Rehearsal step and PDF break:

`python scripts/book_rehearsal.py`

`python scripts/book_rehearsal.py --break pdf`

## Wiring and rehearsal

`scripts/print_check.py --rules-only` runs `scripts/build_pdf.py` and
`scripts/pdf_check.py` after the proof and spread checks, so the existing
`panel art` gate entry covers them while the gate stays at 15 checks. The book
rehearsal runs one `pdf` step after the EPUB access check. `--break pdf` drops
page 4 from the built fixture PDF and expects `pdf_check` to refuse with
`Error: build/pdf/issue-01.pdf: page 4 is missing (PDF has 3 pages, expected 4)`.
The break is caught by the `pdf` step.

The PDF tests cover a clean fixture build and check, each refusal line above,
the empty state, a dropped page and a shrunk page each caught by the PDF check,
wrong page order, a socket guard that blocks network use, and removal of temp
folders. The helper scripts are listed in `scripts/wiring_check.py` as helper
tools covered by tests, not separate workflow checks. The hardening pass,
size caps and exact bad-input lines with what stays on disk are in
[pdf-hardening.md](pdf-hardening.md).
