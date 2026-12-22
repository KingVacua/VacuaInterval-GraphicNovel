# PDF Tool Hardening Audit

This audit covers `scripts/build_pdf.py` and `scripts/pdf_check.py`. It adds
no story text, names, canon or art, changes no workflow, keeps the gate at 15
checks and keeps the 900 s test rule. Each bad input prints one plain `Error:`
line naming the file or value, exits 1 and leaves no partial PDF behind. The
build writes each PDF to a temp file, flushes and syncs it, and renames it into
place only when complete; temp files are removed on failure. The existing
clean outputs stay `ok (1 issues, 4 pages written)` for the fixture build and
`ok (4 pages, 4 matched pages, 0 problems)` for the check.

## Caps

- Page image caps come from `spec/print_rules.json` `size_cap`: 4130 x 6265
  pixels and 64 MB per file. The tools check the file size and the PNG or JPEG
  header before full decoding, so an oversized image is refused with the cap
  named even when its pixel count would be too large for the shared parser.
- Built PDF cap: `MAX_PDF_BYTES` is 256 MB (268435456 bytes). Both
  `scripts/build_pdf.py` and `scripts/pdf_check.py` refuse a larger PDF with
  the cap named. The tests lower the cap to 100 bytes to exercise the refusal
  without writing a 256 MB fixture.

## Cases, exact refusal lines and disk state

| Input | Exact refusal line | What was left on disk |
| --- | --- | --- |
| Symlinked page image for `build_pdf.py` and `pdf_check.py`: `pages/issue-01/page-01.png` links outside the repo | `Error: pages/issue-01/page-01.png: path is a symlink; refusing to read outside the repo` | Build: no `build/` folder. Check: old PDF byte-for-byte and link target unchanged. |
| Relative page path outside the repo: `build_pdf.py --issue ../outside` | `Error: ../outside: path is outside the repository` | No `build/` folder. |
| Absolute page path outside the repo: `build_pdf.py --issue <outside path>` | `Error: outside: path is outside the repository` | No `build/` folder. |
| PDF check path outside the repo: `pdf_check.py ../outside.pdf` | `Error: ../outside.pdf: path is outside the repository` | No files touched. |
| Absolute PDF check path outside the repo: `pdf_check.py <outside path>/outside.pdf` | `Error: outside.pdf: path is outside the repository` | No files touched. |
| Page image with zero size: `pages/issue-01/page-01.png` is empty | `Error: pages/issue-01/page-01.png: not a readable image: file is empty` | No `build/` folder and no temp file. |
| One-pixel page image: `page-01.png` is 1 x 1 | `Error: pages/issue-01/page-01.png: sides do not match the page shape: image is 1 x 1 pixels, page shape is 6.625 x 10.187 in` | No `build/` folder and no temp file. |
| Huge PNG over the pixel cap: `page-01.png` header says 9999 x 9999 | `Error: pages/issue-01/page-01.png: image is too large: page is above the size cap: image is 9999 x 9999 pixels, cap is 4130 x 6265 pixels` | No `build/` folder and no temp file. |
| Huge JPEG over the pixel cap: `page-01.jpg` header says 5000 x 7000 | `Error: pages/issue-01/page-01.jpg: image is too large: page is above the size cap: image is 5000 x 7000 pixels, cap is 4130 x 6265 pixels` | No `build/` folder and no temp file. |
| Page image over the file cap: full-page PNG with `size_cap.file_mb` set to 0.05 | `Error: pages/issue-01/page-01.png: image is too large: page is above the size cap: file is 0.1 MB, cap is 0.05 MB` | Build: no `build/` folder. Check: old PDF byte-for-byte. |
| Non-image file named `.png`: `page-02.png` holds plain bytes | `Error: pages/issue-01/page-02.png: not a readable image: image is not a valid PNG or JPEG` | No `build/` folder and no temp file. |
| Non-image file named `.jpg`: `page-01.jpg` holds plain bytes | `Error: pages/issue-01/page-01.jpg: not a readable image: image is not a valid PNG or JPEG` | No `build/` folder and no temp file. |
| Missing print rules file | `Error: spec/print_rules.json is not found` | No `build/` folder and no temp file. |
| Missing `page_size` in `spec/print_rules.json` | `Error: spec/print_rules.json: page_size must be an object` | No `build/` folder and no temp file. |
| Missing `bleed` in `spec/print_rules.json` | `Error: spec/print_rules.json: bleed must be an object` | No `build/` folder and no temp file. |
| Missing `trim` in `spec/print_rules.json` | `Error: spec/print_rules.json: trim must be an object` | No `build/` folder and no temp file. |
| Missing or zero `required_ppi` in `spec/print_rules.json` | `Error: spec/print_rules.json: required_ppi must be a number above 0 and at most 2400` | No `build/` folder and no temp file. |
| Zero bleed in `spec/print_rules.json` | `Error: spec/print_rules.json: bleed in must be a positive number; bleed mm must be a positive number; page_size width in must equal trim width in plus two bleeds; page_size width mm must equal trim width mm plus two bleeds; page_size height in must equal trim height in plus two bleeds; page_size height mm must equal trim height mm plus two bleeds` | No `build/` folder and no temp file. |
| Wrong trim height in `spec/print_rules.json` | `Error: spec/print_rules.json: trim height mm and in values do not agree (258.75 mm vs 10.5 in); page_size height in must equal trim height in plus two bleeds` | No `build/` folder and no temp file. |
| Script page number gap: pages 1, 2, 4, 5 | `Error: script/issue-01/script.md: issue-01 page 4 is out of reading order; page 3 is missing before page 4.` | No `build/` folder and no temp file. |
| Script page number duplicate: pages 1, 2, 3, 3 | `Error: script/issue-01/script.md: line 41: Page field is a duplicate page id: Page 3.` | No `build/` folder and no temp file. |
| Duplicate page image file: `page-02.png` and `page-02.jpg` both exist | `Error: pages/issue-01/page-02.jpg: duplicate image for page 2 (page-02.png already exists)` | No `build/` folder and no temp file. |
| Gap in the issue pages folder: `page-03.png` is missing | `Error: pages/issue-01/: page 3 image is missing (expected page-03.png or page-03.jpg)` | No `build/` folder and no temp file. |
| Build folder cannot be written: `build/pdf` is read-only | `Error: cannot write build/pdf/issue-01.pdf: folder is read-only` | Empty `build/pdf/` folder, no PDF and no temp file. |
| Build folder cannot be written: `build` is read-only | `Error: cannot write build/pdf/issue-01.pdf: folder is read-only` | Empty `build/` folder, no `build/pdf/` and no temp file. |
| Existing PDF file is read-only | `Error: cannot write build/pdf/issue-01.pdf: file is read-only` | Old PDF byte-for-byte and no temp file. |
| Symlinked build output folder | `Error: cannot write build/pdf/issue-01.pdf: build/: path is a symlink; refusing to write through it` | Link target folder empty and no temp file. |
| Run fails halfway after earlier output: old PDF exists, then `page-03.png` becomes invalid | `Error: pages/issue-01/page-03.png: not a readable image: image is not a valid PNG or JPEG` | Old PDF byte-for-byte, no new PDF, no temp file. |
| Simulated failure during rename: `os.replace` raises `disk full` | `Error: cannot write build/pdf/issue-01.pdf: disk full` | Old PDF byte-for-byte, only `issue-01.pdf` in `build/pdf/`, no temp file; a later clean run succeeds. |
| Built PDF over the cap, build side: 105489-byte fixture with the test cap lowered to 100 bytes (production cap is 256 MB) | `Error: build/pdf/issue-01.pdf: built PDF is too large: 105489 bytes; cap is 100 bytes` | No `build/` folder and no temp file. |
| Built PDF over the cap, check side: 105489-byte fixture with the test cap lowered to 100 bytes (production cap is 256 MB) | `Error: build/pdf/issue-01.pdf: built PDF is too large: 105489 bytes; cap is 100 bytes` | PDF byte-for-byte and no temp file. |
| Symlinked built PDF checked with `--issue issue-01` or its path | `Error: build/pdf/issue-01.pdf: path is a symlink; refusing to read outside the repo` | Link target byte-for-byte and no temp file. |
| Missing built PDF checked with `--issue issue-01` | `Error: build/pdf/issue-01.pdf is not found` | No files touched. |
| Malformed built PDF: header and end marker with no objects | `Error: build/pdf/issue-01.pdf: not a valid PDF: no objects` | Malformed PDF file unchanged and no temp file. |

## Empty state and rehearsal breaks

- Empty repo build: `ok (0 issues, 0 pages written)` and exit 0.
- Empty repo PDF check: `ok (0 pages, 0 matched pages, 0 problems)` and exit 0.
- `python scripts/book_rehearsal.py --break pdf` still prints
  `CAUGHT: break 'pdf' refused by pdf` with
  `Error: build/pdf/issue-01.pdf: page 4 is missing (PDF has 3 pages, expected 4)`.
- `python scripts/book_rehearsal.py --break spreads` still prints
  `CAUGHT: break 'spreads' refused by spread check` with
  `Error: script/issue-01/script.md: issue-01 page count is 3; saddle-stitch needs a multiple of 4: need 1 filler page.`

## Tests and gate

The new hardening tests under `tests/` cover every row above, the empty state
and the socket guard that blocks network use. All child Python runs carry a
startup socket guard and a private temp folder that is empty after each case. The new tests run in about 15 seconds alone. The gate stays at 15
checks and no workflow file changes.

## Left for Jermont

Nothing is needed from Jermont for this hardening pass. The input page image cap
continues to come from `spec/print_rules.json` (`size_cap`: 4130 x 6265 pixels,
64 MB per file). The built PDF cap is 256 MB in `scripts/build_pdf.py`; tell me
if you want a different number in `spec/print_rules.json`.
