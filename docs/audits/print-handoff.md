# Printer Handoff Audit

This audit covers `scripts/print_handoff.py` and `scripts/handoff_check.py`.
It adds no story text, names, canon or art, changes no workflow, keeps the gate
at 15 checks and keeps the 900 s test rule. Each bad input prints one plain
`Error:` line naming the file or value, exits 1 and leaves no partial handoff
behind. The build writes files through temp files, flushes and syncs them, and
swaps the complete folder into place only when finished; temp files are removed
on failure and the old folder is restored byte-for-byte.

`scripts/print_handoff.py` calls `scripts/build_pdf.py` for the built PDF. It
does not copy the PDF build logic. A clean run prints
`ok (1 issues, 1 folders written)`, an empty repo prints
`ok (0 issues, 0 folders written)` and exits 0. `scripts/handoff_check.py`
reads the folder back and prints `ok (3 files, 11 note lines, 0 problems)` for
the fixture; with no handoff folders it prints
`ok (0 files, 0 note lines, 0 problems)` and exits 0.

## Handoff folder

The folder `build/handoff/issue-01/` holds three files: `issue-01.pdf`,
`delivery-note.txt` and `checklist.txt`. The 11-line note for the four-page
fixture is:

```
Issue: issue-01
Page count: 4
Trim size: 6.625 x 10.187 in (168.275 x 258.7498 mm)
Bleed: 0.125 in (3.175 mm)
Pixels per inch: 300
Paper side: left pages even, right pages odd
Spread rule: saddle-stitch, page count must be a multiple of 4
Date: 2026-12-22
File: checklist.txt size: 134 bytes
File: delivery-note.txt size: 370 bytes
File: issue-01.pdf size: 105489 bytes
```

The date matches the day the handoff is built. The note includes its own final
byte size. `checklist.txt` names each file the printer must receive and marks
it `present`.

## Caps

The total handoff folder cap is `MAX_HANDOFF_BYTES` = 300 MB (314572800 bytes)
in `scripts/print_handoff.py`; `scripts/handoff_check.py` uses the same cap.
Both tools refuse a larger folder with the total and cap named. The tests lower
the cap to 100 bytes in-process to exercise the refusal without writing a
300 MB fixture; production stays at 300 MB. The built PDF cap of 256 MB stays in
`scripts/build_pdf.py` and the page image cap stays in `spec/print_rules.json`.

## Cases, exact refusal lines and disk state

| Input | Exact refusal line | What was left on disk |
| --- | --- | --- |
| Handoff issue path outside repo: `print_handoff.py --issue ../outside` | `Error: ../outside: path is outside the repository` | No files touched; no `build/` folder. |
| Handoff absolute issue path outside repo: `print_handoff.py --issue <outside path>` | `Error: outside: path is outside the repository` | No files touched; no `build/` folder. |
| Handoff check issue path outside repo: `handoff_check.py --issue ../outside` | `Error: ../outside: path is outside the repository` | No files touched. |
| Symlinked issue pages folder: `pages/issue-01` links outside the repo | `Error: pages/issue-01: path is a symlink; refusing to read outside the repo` | No `build/` folder and no temp file. |
| Symlinked page image passed through `print_handoff.py`: `pages/issue-01/page-01.png` links outside the repo | `Error: pages/issue-01/page-01.png: path is a symlink; refusing to read outside the repo` | No `build/` folder, link target unchanged and no temp file. |
| Build folder read-only and empty: `build` mode 0555 | `Error: cannot write build/handoff/issue-01: folder is read-only` | Empty `build/` folder, no handoff folder and no temp file. |
| Handoff parent folder read-only: `build/handoff` mode 0555 | `Error: cannot write build/handoff/issue-01: folder is read-only` | Old handoff folder byte-for-byte and no temp file. |
| Existing handoff issue folder read-only: `build/handoff/issue-01` mode 0555 | `Error: cannot write build/handoff/issue-01: folder is read-only` | Old handoff folder byte-for-byte and no temp file. |
| Existing handoff file read-only: `build/handoff/issue-01/checklist.txt` mode 0444 | `Error: cannot write build/handoff/issue-01/checklist.txt: file is read-only` | Old handoff folder byte-for-byte and no temp file. |
| Symlinked handoff file during build: `checklist.txt` links outside the repo | `Error: cannot write build/handoff/issue-01/checklist.txt: path is a symlink; refusing to write through it` | Link target unchanged; no temp file. |
| Symlinked handoff file during check: `checklist.txt` links outside the repo | `Error: build/handoff/issue-01/checklist.txt: path is a symlink; refusing to read outside the repo` | Link target unchanged; no temp file. |
| Symlinked handoff issue folder during build: `build/handoff/issue-01` links outside the repo | `Error: cannot write build/handoff/issue-01: path is a symlink; refusing to write through it` | Link target folder empty; no temp file. |
| Symlinked handoff issue folder during check: `build/handoff/issue-01` links outside the repo | `Error: build/handoff/issue-01: path is a symlink; refusing to read outside the repo` | Link target folder empty; no temp file. |
| Symlinked handoff parent during build: `build/handoff` links outside the repo | `Error: cannot write build/handoff/issue-01: build/handoff: path is a symlink; refusing to write through it` | Link target folder empty; no temp file. |
| Symlinked handoff parent during check: `build/handoff` links outside the repo | `Error: build/handoff: path is a symlink; refusing to read outside the repo` | Link target folder empty; no temp file. |
| Folder over the cap, build side: 105993-byte fixture with the test cap lowered to 100 bytes (production cap is 300 MB) | `Error: build/handoff/issue-01: folder is too large: 105993 bytes; cap is 100 bytes` | Old handoff folder byte-for-byte; no temp file. |
| Folder over the cap, check side: 105993-byte fixture with the test cap lowered to 100 bytes (production cap is 300 MB) | `Error: build/handoff/issue-01: folder is too large: 105993 bytes; cap is 100 bytes` | Handoff folder byte-for-byte; no temp file. |
| Note line missing: `Pixels per inch` line removed | `Error: build/handoff/issue-01/delivery-note.txt: note line is missing: Pixels per inch` | Note file unchanged by the check; no temp file. |
| Wrong issue line: `Issue: issue-02` | `Error: build/handoff/issue-01/delivery-note.txt: 'Issue' is 'issue-02'; expected 'issue-01'` | Note file unchanged by the check; no temp file. |
| Wrong page count against the PDF: `Page count: 5` | `Error: build/handoff/issue-01/delivery-note.txt: 'Page count' is '5'; expected '4'` | Note file unchanged by the check; no temp file. |
| Wrong trim size against print rules: `6.626 x 10.187 in` | `Error: build/handoff/issue-01/delivery-note.txt: 'Trim size' is '6.626 x 10.187 in (168.275 x 258.7498 mm)'; expected '6.625 x 10.187 in (168.275 x 258.7498 mm)'` | Note file unchanged by the check; no temp file. |
| Wrong bleed against print rules: `Bleed: 0.126 in (3.175 mm)` | `Error: build/handoff/issue-01/delivery-note.txt: 'Bleed' is '0.126 in (3.175 mm)'; expected '0.125 in (3.175 mm)'` | Note file unchanged by the check; no temp file. |
| Wrong pixels per inch against print rules: `Pixels per inch: 150` | `Error: build/handoff/issue-01/delivery-note.txt: 'Pixels per inch' is '150'; expected '300'` | Note file unchanged by the check; no temp file. |
| Wrong paper side: `left pages odd, right pages odd` | `Error: build/handoff/issue-01/delivery-note.txt: 'Paper side' is 'left pages odd, right pages odd'; expected 'left pages even, right pages odd'` | Note file unchanged by the check; no temp file. |
| Wrong spread rule: `multiple of 3` | `Error: build/handoff/issue-01/delivery-note.txt: 'Spread rule' is 'saddle-stitch, page count must be a multiple of 3'; expected 'saddle-stitch, page count must be a multiple of 4'` | Note file unchanged by the check; no temp file. |
| Bad date: `Date: not-a-date` | `Error: build/handoff/issue-01/delivery-note.txt: 'Date' is 'not-a-date'; expected YYYY-MM-DD` | Note file unchanged by the check; no temp file. |
| Malformed note line: `Issue issue-01` | `Error: build/handoff/issue-01/delivery-note.txt: line 1 is not a plain 'name: value' line` | Note file unchanged by the check; no temp file. |
| Unknown note line: `Ppi: 300` | `Error: build/handoff/issue-01/delivery-note.txt: line 5 has unknown note line: Ppi` | Note file unchanged by the check; no temp file. |
| Wrong file size in note: checklist line says 135 bytes, file is 134 bytes | `Error: build/handoff/issue-01/delivery-note.txt: file 'checklist.txt' size is 135 bytes; actual size is 134 bytes` | Note file unchanged by the check; no temp file. |
| File name outside folder in note: `File: ../outside.png` | `Error: build/handoff/issue-01/delivery-note.txt: file name '../outside.png' is outside the folder` | Note file unchanged by the check; no temp file. |
| Note names a missing file: `checklist.txt` removed | `Error: build/handoff/issue-01: note names missing file: checklist.txt` | Missing file stays missing; no temp file. |
| Note names a missing PDF: `issue-01.pdf` removed | `Error: build/handoff/issue-01: note names missing file: issue-01.pdf` | Missing PDF stays missing; no temp file. |
| Delivery note itself removed | `Error: build/handoff/issue-01: required file is missing: delivery-note.txt` | Missing note stays missing; no temp file. |
| Checklist removed and its note line removed | `Error: build/handoff/issue-01: required file is missing: checklist.txt` | Missing checklist stays missing; no temp file. |
| Folder holds an extra file: `stray.txt` | `Error: build/handoff/issue-01: file is not named in delivery-note.txt: stray.txt` | Extra file stays; no temp file. |
| Simulated failure during folder rename: `os.replace` raises `disk full` | `Error: cannot write build/handoff/issue-01: disk full` | Old handoff folder byte-for-byte, no temp folder or temp file; a later clean run succeeds. |
| Simulated failure while writing a staged file: `os.fsync` raises `disk full` | `Error: cannot write build/handoff/issue-01/checklist.txt: disk full` | Old handoff folder byte-for-byte, no temp folder or temp file; a later clean run succeeds. |
| PDF build fails halfway: old handoff exists, then `page-03.png` becomes invalid | `Error: pages/issue-01/page-03.png: not a readable image: image is not a valid PNG or JPEG` | Old handoff folder byte-for-byte; no temp file. |
| Bad print rules: `required_ppi` is 0, handoff build | `Error: spec/print_rules.json: required_ppi must be a number above 0 and at most 2400` | No `build/` folder and no temp file. |
| Bad print rules: `required_ppi` is 0, handoff check | `Error: spec/print_rules.json: required_ppi must be a number above 0 and at most 2400` | No files touched. |
| Bad handoff option: `--bogus` | `Error: unknown option '--bogus'` | No files touched. |
| Missing `--issue` value | `Error: --issue needs an issue name` | No files touched. |
| Unexpected argument: `extra` | `Error: unexpected argument 'extra'` | No files touched. |

## Empty state, rehearsal break and gate

- Empty repo handoff build: `ok (0 issues, 0 folders written)` and exit 0.
- Empty repo handoff check: `ok (0 files, 0 note lines, 0 problems)` and exit 0.
- `python scripts/book_rehearsal.py --break handoff` removes `checklist.txt`
  from the finished fixture folder. `handoff_check.py` prints one line,
  `Error: build/handoff/issue-01: note names missing file: checklist.txt`, and
  the rehearsal prints `FAIL handoff`, that line and
  `CAUGHT: break 'handoff' refused by handoff`.
- A clean rehearsal runs all 14 steps and prints the handoff line
  `ok (3 files, 11 note lines, 0 problems)`.
- `scripts/print_check.py --rules-only` runs `scripts/print_handoff.py` and
  `scripts/handoff_check.py` after the PDF check, so the existing `panel art`
  gate entry covers the handoff and the gate stays at 15 checks.

## Tests and runtime

The new handoff tests under `tests/` cover every row above, the empty
state, the clean handoff and check, the socket guard that blocks network use,
temp folder removal and the print check wiring. They run in about 5 seconds
alone. No workflow file changed and the 900 s rule stays.

## Left for Jermont

Nothing is needed from Jermont. The handoff folder cap is 300 MB in
`scripts/print_handoff.py`. Tell me if you want a different number.
