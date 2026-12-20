# EPUB and Reader Build Hardening Audit

Date: 2026-12-20
Scope: `scripts/build_reader.py`, `scripts/build_epub.py`, their tests and
`docs/audits/epub-build-hardening.md`. This audit adds no story text, names,
page text or canon, changes no other workflow and keeps the 15-check gate at 15.

## What each script promises

`scripts/build_reader.py` builds one self-contained phone reader at
`build/reader.html`. It promises to read every issue folder in numeric order,
every page in script order and every panel in script order. It promises to
embed only PNG or JPEG panel images as local data URLs, to escape story text,
to stop with one plain `Error:` line when input is bad and to leave no partial
output file.

`scripts/build_epub.py` builds one self-contained book at
`build/unacceptable.epub`. It promises the same issue, page and panel order as
the reader, one document per page, a cover, the end page, issue and page
breaks, a navigation file and every panel image inside the zip. It promises
fixed entry order, timestamps and permissions so two builds match byte for
byte, and the same one-line refusal with no partial file.

## How each one can fail

| Risk | Reader failure mode | EPUB failure mode | Rule |
| --- | --- | --- | --- |
| Missing input file | `script/` or `script.md` is missing | `README.md` or `script.md` is missing | Stop before writing; name the missing path in one plain line. |
| Empty input | Zero-byte, blank or empty page script | Empty `README.md`, empty script or empty page | Stop before writing; empty required input is not a book. |
| Unreadable input | Script or image cannot be read | `README.md`, script or image cannot be read | Check mode and read errors; refuse instead of silently dropping a file. |
| Wrong content type | Image is GIF, WebP, text or a directory | Same image rules; README or script is a directory | Check file type and image signature; refuse with the path and page or panel. |
| Missing image | A scripted panel has no image | A scripted panel has no image | Refuse before writing; name the page and panel. |
| Missing required metadata | Reader has fixed title/language, so metadata is not an input | `README.md` has no title or no valid `Language:` line | Refuse; never write a book with missing metadata. |
| Duplicate section id | Duplicate page or duplicate panel id on one page | Same script source list | Refuse duplicate page and duplicate panel ids. |
| Path outside the repo | Symlink points outside `script/`, `panels/` or `lettering/` | Same, plus README symlink | Resolve and check the path; refuse every symlink and every outside path. |
| Symlink | A script, image or lettering file is a symlink | Same plus `README.md` | Refuse before reading; do not follow the link. |
| Huge input | Huge script, lettering file or sparse image | Same | Bound file size before reading; refuse with the path and limit. |
| Broken XHTML or HTML fragment | Generated HTML has unbalanced tags or forbidden control text | Generated XHTML or OPF/XML does not parse | Validate the generated fragment before writing; refuse with no output file. |
| Half-written output | Refusal after an old `reader.html` exists | Refusal after an old `unacceptable.epub` exists | Validate before writing; write through a temp file and rename only when whole; keep the old file on refusal. |
| Two builds differ | Random order, timestamps or paths | Zip entry order, timestamp or package id changes | Use fixed order, fixed 1980-01-01 zip time and a content hash id; test two builds byte for byte. |
| Reader and EPUB disagree | Reader ships a page the EPUB lacks | EPUB ships a page the reader lacks | Both read one shared `build_reader.collect_issues` list; test the built outputs against that list. |

## Gaps found and fixed

- `read_lettering` silently returned an empty map for a symlinked, unreadable,
  non-regular, invalid UTF-8 or empty lettering file. The builders could ship a
  book with lettering missing and no error. It now refuses those inputs with one
  plain line.
- Image reads did not check the read bit or an image size bound in the reader,
  and the EPUB could compress a sparse huge image into a small zip. Both now
  refuse a huge image before reading it.
- Script text had no check for control characters, lone surrogates or
  XML-invalid characters, and duplicate panel ids were accepted. Both builders
  now refuse those inputs with one plain line naming the file and line.
- Generated output was not validated before writing. The reader now checks its
  HTML fragment structure, and the EPUB now parses every XHTML, OPF and XML
  entry before writing.
- `README.md` and relative input paths were resolved from the process folder
  instead of the passed root. Both roots now resolve from the root argument.
- The new hardening test module adds break cases for every row above,
  including two-build bytes and reader/EPUB source-list parity.

## Checks and tests

The new test file is discovered by the existing `tests` check in
`scripts/check_all.py` and by the existing `Tests` step in
`.github/workflows/ci.yml`. The check count stays at 15. The other four
workflows are unchanged.
