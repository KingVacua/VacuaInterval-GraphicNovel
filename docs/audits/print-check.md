# Print Check Audit

This audit covers `scripts/print_check.py` and the new rule file
`spec/print_rules.json`. The check reads page images or a folder of page
images and checks them against the print rules before a file leaves the repo.
It writes no files and changes no story text, names, canon or art.

All print numbers are data in `spec/print_rules.json`: the page size with bleed
in millimetres and inches, the bleed, the trim size, the required pixels per
inch (ppi), the page shape tolerance, the size cap and the colour space note.
Jermont changes only that JSON to change the print rules; no code change is
needed. The starting rules use a standard 6.625 by 10.187 inch comic page
(`trim`), 0.125 inch bleed on each side, and a page size with bleed of 6.875 by
10.437 inches at 300 ppi. The safe margin stays at 1 rem in
`spec/panel_rules.json`, unchanged from the layout sheet.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page does not have enough pixels for print | fixed | Each readable page is checked against the trim size at `required_ppi`. Below that pixel count the run refuses with one plain `Error:` line naming the image and the minimum pixels. |
| A page has no bleed area | fixed | The page must have at least the page size with bleed at `required_ppi`. An image that only reaches the trim, or is missing part of the bleed area, is refused with one plain `Error:` line that states the missing bleed. |
| Art does not reach the trim | fixed | For PNG pages, the pixels on the four trim edges inside the bleed are checked. If any trim edge is blank, white or transparent, the run refuses with one plain `Error:` line. JPEG has no transparent edge and is checked by its dimensions and colour space. |
| The page sides do not match the page shape | fixed | The image width-to-height ratio must match the trim ratio within `shape_tolerance`. A square, landscape or other page shape is refused with one plain `Error:` line naming the image and the page shape. |
| A file is not a readable image or is a symlink | fixed | Only valid PNG and JPEG files with a readable header pass. A corrupt file, wrong extension, empty file, unreadable file, non-regular file or any symlink is refused. A symlink in a folder is refused without following it. Refusals print one plain `Error:` line each and no `OK:`, page count, warning or partial report. |
| A page file is an unresolved Git LFS pointer | fixed | When `scripts/print_check.py` opens a page file it calls the LFS helper and reads the first 200 bytes. A file that starts with the Git LFS pointer line prints `Error: <path> is an LFS pointer, not a picture. Run git lfs pull.` and exits 1. It does not print the unreadable-image line. See [docs/audits/lfs-check.md](docs/audits/lfs-check.md). |
| A page is above the size cap | warning | A page above the pixel cap or the file size cap gets one plain `Warning:` line and the run still finishes with exit 0. |
| A page is in the wrong colour space | warning | PNG grayscale pages and JPEG pages that do not match `colour_space.required` get one plain `Warning:` line and the run still finishes. The colour space note lives in the JSON for Jermont. |
| Panel boxes land inside the safe margin | warning | With `--sheet <issue>`, the layout sheet panel boxes are computed from the layout sheet page padding and grid rules and checked against the `safe_margin` in `spec/panel_rules.json`. If the safe margin is larger than the layout sheet page padding, the page gets one plain `Warning:` line naming the page and panel. |
| Page count differs from the layout sheet | warning | With `--sheet <issue>`, after the image checks pass the run reads `build/spec/<issue>.json`, prints the image page count next to the sheet page count, and adds one plain `Warning:` line when they differ. The run still exits 0. |
| Page checks need page images in the gate | fixed | `python scripts/print_check.py --rules-only` validates `spec/panel_rules.json` and `spec/print_rules.json` only and passes with no page images. It runs inside the existing `panel art` gate entry, so the gate still reports 15 checks and needs no page images. The check is not a separate CI step; the existing Tests step runs its test file, including the no-images rules-only case. No workflow file changed. |
| Rules are data, not code | pass | Page size, bleed, trim, ppi, shape tolerance, size cap and colour space note are all in `spec/print_rules.json`. Invalid, missing, unreadable, duplicate-key or symlinked rules fail in one plain line. No art direction or taste calls were added; the colour note says owner decides. |
| Existing checks and ownership | pass | `scripts/check_all.py` still runs its 15 checks in order. The existing panel art test fixtures now include the new script as a fake rule, and the wiring check treats `print_check.py` as a script run inside another check. No story text, names, canon files, role rules or existing check behavior changed. |

Run the print check with `python scripts/print_check.py <page-image-or-folder>`
or `python scripts/print_check.py --sheet 1 <page-image-or-folder>`. Run the
full gate with `python scripts/check_all.py`.
