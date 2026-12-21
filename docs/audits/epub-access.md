# EPUB Access Audit

This audit covers `scripts/epub_access_check.py` and its tests under `tests/`.
The check opens one EPUB as a zip with the standard library only, makes no
network calls, and checks that a reader who cannot see the art still gets a
usable book. It changes no story text, names, canon or art.

Run the check on the built EPUB with:

`python scripts/epub_access_check.py build/unacceptable.epub`

It exits 0 only when every rule passes and prints one line in the form
`ok (N images, N chapters checked)`. Images are the `<img>` elements checked
and chapters are the documents in spine reading order. Each refusal is one
plain line naming the file and what is wrong, and the exit code is 1.

| Rule | Refusal line |
| --- | --- |
| Every image has `alt` text | `FAIL: OEBPS/img/panel03.png has no alt text.` (the path is the resolved image path; an empty or whitespace-only `alt` is refused too) |
| The package has a language set | `FAIL: OEBPS/content.opf has no language set.` (the real package path is shown) |
| The navigation file is present and its entries match spine reading order | `FAIL: OEBPS/nav.xhtml is missing from the package.`, `FAIL: OEBPS/content.opf has no navigation file.`, or `FAIL: OEBPS/nav.xhtml entries do not match spine reading order.` |
| Every link inside the book points to a file in the package | `FAIL: OEBPS/missing.xhtml is not in the package (linked from OEBPS/chapter.xhtml).` |
| No file is listed twice in the package | `FAIL: OEBPS/img/panel-01.png is listed twice in the package.` (catches a repeated zip entry and a repeated manifest href) |

## Gate wiring

`scripts/check_all.py` keeps 15 checks. The existing `panel art` gate entry
runs `scripts/book_rehearsal.py --break epub-access` beside the print rules
check and the spec drift check, so a normal gate run covers the new check
through the fake book. The existing `EPUB build` step in
`.github/workflows/ci.yml` runs `python scripts/build_epub.py` and then
`python scripts/epub_access_check.py build/unacceptable.epub`, so the built
book is checked on every push and pull request. No other workflow changed.
The EPUB access tests under `tests/` prove the gate still has 15 checks and
both entry points stay wired.

## Tests and network

The EPUB access tests under `tests/` build good and broken fake EPUBs in a
temp folder. They check the good fake book passes with its counts, each of the
five rules refuses with its own refusal line, bad input prints one plain
`Error:` line, the gate count stays 15, and a socket guard proves no network is
called. A symlinked book is refused without a traceback.

## Real EPUB result

The current real book builds at `build/unacceptable.epub` with 0 pages and 0
images. Before any builder change it gave:

`ok (0 images, 2 chapters checked)`

The five rules passed as built, so `scripts/build_epub.py` was not changed.

Run the full gate with `python scripts/check_all.py`.
