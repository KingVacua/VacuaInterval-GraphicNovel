# EPUB Build Audit

This audit covers `scripts/build_epub.py` and the single-file
`build/unacceptable.epub` EPUB. Each row is one risk: checked and already safe,
or fixed in this change. The 15-check gate stays at 15; the EPUB is covered by
its own test file and by the `EPUB build` step in `.github/workflows/ci.yml`.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A page, panel or image is missing, repeated or out of order in the EPUB | fixed | The builder reads the same issue, page and panel list as the reader, in the same order, and gives every panel a unique image number across the book. Tests check the spine and navigation order between cover and end, issue breaks, page breaks, readable navigation titles and embedded image bytes. |
| Archive layout or duplicate entries | fixed | One `mimetype` entry is first and stored uncompressed with the exact type `application/epub+zip`. Every other entry follows in sorted order. Container, package, navigation, one page document per page, cover, end, stylesheet and images are all present once. |
| Outside file, script or remote font | fixed | All images, styles and documents live inside the zip. No document contains a script tag, an outside URL in a source or link attribute, an event handler, `@import`, `@font-face` or `url()`. A guard test checks the built EPUB and fails on forged bad documents too. |
| Bad input is accepted or writes a partial file | fixed | A missing page, missing page image, empty page, bad image type, missing or invalid book title or language, and any build over 40 MB fail with one plain `Error:` line and exit 1. The message names the page where it applies. The old output stays whole and no temp file is left. |
| Language or title hardcoded in the builder | fixed | The book title comes from the first heading in `README.md` and the language comes from its `Language:` line. A test changes both in a fixture and checks the package metadata and document language follow. |
| Story text becomes markup | pass | Every title, note, script line and lettering line is escaped as XML text and attributes. |
| Built file changes between identical runs | fixed | Entry order is fixed, every entry uses the same 1980-01-01 timestamp and `100644` permissions, and the package identifier is derived from a hash of the book content. Tests build the same pages twice in separate folders and once more over an existing file, and compare bytes. |
| File does not open as an EPUB | fixed | Tests read the file back with the standard library only: `zipfile` checks every entry and `testzip`, and `xml.etree.ElementTree` parses the container, package, navigation and every document, then follows every manifest and spine entry. |
| Source pages, art, canon and other workflows | pass | The builder reads `README.md`, `script/`, `panels/` and `lettering/` only and writes `build/unacceptable.epub`. Only the existing `checks` job has the new EPUB steps next to the reader; no existing job or step was renamed and no other workflow changed. |

Measured on the current main tree, which has no issue pages yet:
`build/unacceptable.epub` has 0 pages and 0 images and builds with the cover
and end page only. The new tests cover a multi-issue fixture and a two-build
reproducibility check.

The test coverage is in the new EPUB test file. Run the full gate with
`python scripts/check_all.py`.
