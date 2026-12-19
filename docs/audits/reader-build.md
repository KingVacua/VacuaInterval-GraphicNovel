# Reader Build Audit

This audit covers `scripts/build_reader.py` and the single-file
`build/reader.html` reader. Each row is one risk: checked and already safe, or
fixed in this change. The 15-check gate stays at 15; the reader is covered by
its own test file and by the `Reader build` step in `.github/workflows/ci.yml`.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page or panel is missing or repeated in the reader | fixed | The reader parses issues in numeric order and pages and panels in script order, then emits each page once as its own section. The test checks three pages across two issues appear once, in order, between the cover and end page, with the page and issue section breaks kept. |
| Missing panel image | fixed | The reader refuses with one plain `Error:` line and exit 1 naming the page and panel. The old output stays unchanged and no new file is written. |
| Empty page file or empty page section | fixed | A zero-byte, blank or whitespace-only script file, and a page with no panels or notes, fail with one plain `Error:` line and exit 1. |
| Image is not an allowed type | fixed | Only PNG and JPEG files are allowed. A GIF, WebP or mislabelled file fails with one plain `Error:` line and exit 1 instead of being embedded. |
| Output would pass 20 MB | fixed | The encoded HTML is measured before writing. Over 20 MB (20,000,000 bytes) fails with one plain `Error:` line and exit 1. The test builds an oversized image and checks the refusal. |
| Internal path or repository name appears in the file | fixed | The file contains no source path, issue folder name or repository name. Tests assert that path fragments, folder names, the root path and the repo name are absent. |
| Remote resource, outside URL, JavaScript or outside font | fixed | Images are embedded as `data:` URLs; CSS is inline with system fonts only. The test parses the HTML and checks no script, link, anchor, iframe, event handler, `@font-face`, `url()` or outside URL appears. |
| Story text becomes markup | pass | Every title and script line is escaped with `html.escape(..., quote=True)`. The escaping test feeds `<script>` and event-attribute text and checks it appears as plain text only. |
| Phone readability and reading modes | fixed | The viewport uses `width=device-width, initial-scale=1` without disabling zoom, body text is 18 px, each page is a single screen-width section, and both `prefers-color-scheme: light` and `prefers-color-scheme: dark` styles are present. |
| Empty book or stale output on failure | fixed | With no issues the reader still builds the cover and end page and prints zero page and image counts. Refusals happen before writing, so an existing `build/reader.html` stays whole. |
| Source pages, art, canon and other workflows | pass | The reader reads `script/` and `panels/` only and writes `build/reader.html`. Only the existing `ci.yml` `checks` job gains the named reader build and reader artifact steps. |

Measured on the current main tree, which has no issue pages yet:
`build/reader.html` is 2604 bytes, with 0 pages and 0 images, printed as
`Built build/reader.html: 0 pages, 0 images, 2604 bytes`. A three-page,
three-image test fixture builds to about 4 KB with the same single-file layout.

The test coverage is in the new reader test file. Run the full gate with
`python scripts/check_all.py`.
