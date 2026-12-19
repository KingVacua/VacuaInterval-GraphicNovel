# Reader Build Audit

This audit covers `scripts/build_reader.py` and the single-file
`build/reader.html` reader. Each row is one risk: checked and already safe, or
fixed in this change. The 15-check gate stays at 15; the reader is covered by
its own test file and by the `Reader build` step in `.github/workflows/ci.yml`.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page or panel is missing, repeated or out of order in the reader | fixed | The reader parses issues in numeric order and pages and panels in script order, numbers pages in reading order across issues, and emits each page once as its own section. Tests check pages across two issues appear once and in order between cover and end, and that multiple panels on a page keep script order with their images. |
| Missing panel image | fixed | The reader refuses with one plain `Error:` line and exit 1 naming the page and panel. The old output stays unchanged and no new file is written. |
| Empty page file or empty page section | fixed | A zero-byte, blank or whitespace-only script file, and a page with no panels or notes, fail with one plain `Error:` line and exit 1. |
| Image is not an allowed type | fixed | Only PNG and JPEG files are allowed. A GIF, WebP or mislabelled file fails with one plain `Error:` line and exit 1 instead of being embedded. |
| Output would pass 20 MB | fixed | The encoded HTML is measured before writing. Over 20 MB (20,000,000 bytes) fails with one plain `Error:` line and exit 1. The test builds an oversized image and checks the refusal. |
| Internal path or repository name appears in the file | fixed | The file contains no source path, issue folder name or repository name. Tests assert that path fragments, folder names, the root path and the repo name are absent. |
| Script tag from an outside address or an outside asset | fixed | JavaScript is inline only, with no `src`. Images are embedded as `data:` URLs and CSS is inline with system fonts only. A guard test scans the HTML and fails on any outside script, stylesheet, image, font, URL, `url()`, `@import`, `fetch`, event-handler attribute or non-data `src`; it is also checked against forged bad HTML so the guard itself cannot pass by silence. |
| Story text becomes markup | pass | Every title and script line is escaped with `html.escape(..., quote=True)`. The escaping test feeds `<script>` and event-attribute text and checks it appears as plain text only, with only the reader's one inline script tag present. |
| One page fits the screen width and wide pages still fit | fixed | Every layout block is `width: 100%`, `max-width: 100%` and `min-width: 0` with `box-sizing: border-box`. Images use `width: 100%`, `max-width: 100%` and `height: auto`, with no crop, fixed height, aspect-ratio box or fixed position. Text uses `overflow-wrap: anywhere`, controls wrap, and `overflow-x: hidden` removes sideways scroll. Tests check these rules at 320, 390 and 430 px wide and at short and tall screen heights; a browser check with real wide and tall images measured no element past the viewport and no sideways scroll at 320, 390 and 430 px in 568 and 844 px heights. |
| Usable on a phone without a computer | fixed | The reader has a page count, Previous and Next buttons, tap left/right on the page, swipe left/right on the page, and a page-number selector. A browser check exercised the buttons, right tap, left tap, swipe and selector on the built fixture. With no pages the count reads 0 pages and the selector is disabled. |
| Light and dark contrast for body text and captions | fixed | Body text and captions have separate light and dark color tokens. The test computes WCAG contrast for body text on the page background and card, captions on the card and page background, and button labels in both modes. All body and caption pairs pass 7:1 (AAA) and button labels pass 4.5:1. |
| Phone readability and reading modes | fixed | The viewport uses `width=device-width, initial-scale=1` without disabling zoom, body text is 18 px, and both `prefers-color-scheme: light` and `prefers-color-scheme: dark` styles are present. The page is a single column, never a multi-column flow. |
| Empty book or stale output on failure | fixed | With no issues the reader still builds the cover and end page, prints zero page and image counts, and disables page jump. Refusals happen before writing, so an existing `build/reader.html` stays whole. |
| Built file changes between identical runs | fixed | Output order is deterministic and contains no timestamps, random ids or absolute paths. A test builds the same fixture twice in different folders and once more over an existing output, and checks the bytes are identical. |
| Source pages, art, canon and other workflows | pass | The reader reads `script/`, `panels/` and `lettering/` only and writes `build/reader.html`. Only the existing `ci.yml` `checks` job has the reader build and reader artifact steps; no other workflow changed. |

Measured on the current main tree, which has no issue pages yet:
`build/reader.html` is 9705 bytes, with 0 pages and 0 images, printed as
`Built build/reader.html: 0 pages, 0 images, 9705 bytes`. A two-page,
three-image wide/tall test fixture builds to about 21 KB with the same
single-file layout.

The test coverage is in the new reader test file. Run the full gate with
`python scripts/check_all.py`.
