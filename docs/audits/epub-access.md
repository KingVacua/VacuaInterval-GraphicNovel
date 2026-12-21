# EPUB Access Audit

This audit covers `scripts/epub_access_check.py` and its tests under `tests/`.
The check opens one EPUB as a zip with the standard library only, makes no
network calls, and checks that a reader who cannot see the art still gets a
usable book and that no page is text only. It changes no story text, names,
canon or art.

Run the check on the built EPUB with:

`python scripts/epub_access_check.py build/unacceptable.epub`

It exits 0 only when every rule passes and prints one line in the form
`ok (N images, N chapters checked)`. Images are the `<img>` elements checked
and chapters are the documents in spine reading order. Each refusal is one
plain line naming the file and what is wrong, or naming the page with no art,
and the exit code is 1.

| Rule | Refusal line |
| --- | --- |
| Every image has `alt` text | `FAIL: OEBPS/img/panel03.png has no alt text.` (the path is the resolved image path; an empty or whitespace-only `alt` is refused too) |
| The package has a language set | `FAIL: OEBPS/content.opf has no language set.` (the real package path is shown) |
| The navigation file is present and its entries match spine reading order | `FAIL: OEBPS/nav.xhtml is missing from the package.`, `FAIL: OEBPS/content.opf has no navigation file.`, or `FAIL: OEBPS/nav.xhtml entries do not match spine reading order.` |
| Every link inside the book points to a file in the package | `FAIL: OEBPS/missing.xhtml is not in the package (linked from OEBPS/chapter.xhtml).` |
| No file is listed twice in the package | `FAIL: OEBPS/img/panel-01.png is listed twice in the package.` (catches a repeated zip entry and a repeated manifest href) |
| Every page has art in the EPUB | `FAIL: page 4 has no art in the EPUB.` (a page document in the spine is found from its page marker, `page-N` id, `Page N` heading or `page-NNN.xhtml` filename; a page with no `<img>` is refused) |

## Gate wiring

`scripts/check_all.py` keeps 15 checks. The existing `EPUB build` step in
`.github/workflows/ci.yml` runs `python scripts/build_epub.py` and then
`python scripts/epub_access_check.py build/unacceptable.epub`, so the built
book is checked on every push and pull request. No other workflow changed.
The EPUB access tests under `tests/` prove the gate still has 15 checks and
the workflow step stays wired.

## Tests and network

The EPUB access tests under `tests/` build good and broken fake EPUBs in a
temp folder. They check the good fake book passes with its counts, a page
with art passes, each of the six rules refuses with its own refusal line,
bad input prints one plain `Error:` line, the gate count stays 15, and a
socket guard proves no network is called. A symlinked book is refused without
a traceback.

## Real EPUB result

The source has no page images or panel images today: `script/` holds only the
template and README, `panels/` holds only its README, and
`scripts/build_epub.py` reads panel images from `panels/issue-NN/` when a
scripted issue exists. The builder does not drop them; there is no issue or
art to embed yet. The current real book builds at `build/unacceptable.epub`
with 0 pages and 0 images. Before and after this change it gives:

`ok (0 images, 2 chapters checked)`

The six rules passed as built, so `scripts/build_epub.py` was not changed.

Run the full gate with `python scripts/check_all.py`.
