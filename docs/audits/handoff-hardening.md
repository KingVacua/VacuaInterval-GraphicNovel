# Handoff Hardening Audit

This audit is the B74 adversarial pass over `scripts/print_handoff.py` and
`scripts/handoff_check.py`. It adds no story text, names, canon or art,
changes no workflow, keeps the gate at 15 checks and keeps the 900 s test rule.
The earlier printer handoff audit is
[docs/audits/print-handoff.md](print-handoff.md).

Every bad input prints one plain `Error:` line, exits 1, leaves no half-written
handoff folder and leaves no temp entry behind. The build stages complete
folders in temp places and swaps each old folder out and the new folder in
with one rename, restoring old folders byte-for-byte if a later commit or
staging step fails. The working outputs stay `ok (N files, N note lines,
0 problems)` on check and `ok (0 issues, 0 folders written)` on an empty repo.
The folder cap stays 300 MB.

## What changed

- `scripts/handoff_check.py` now reads and checks `checklist.txt`: it must be
  plain UTF-8, not empty or blank, and match the exact four checklist lines
  for the issue. It also rejects whitespace-only or invalid UTF-8 notes,
  oversized size numbers, and stale temporary entries in `build/handoff/`.
- `scripts/print_handoff.py` now checks the built PDF mode before reading,
  cleans stale temp entries from earlier runs in `build/handoff/` without
  following symlinks, and keeps symlinked, missing, unreadable or malformed
  PDFs and paths outside the repository refused with one line.
- The new handoff hardening tests under `tests/` share one class-level clean
  build and reuse its files for each mutation, so the new file runs in about
  1.6 seconds alone instead of rebuilding the PDF per case. They include a
  socket guard. Existing handoff tests and the rehearsal `handoff` step stay
  unchanged.

## Attack cases, exact refusal lines and disk state

| Attack case | Exact refusal line | What was left on disk |
| --- | --- | --- |
| Issue name leaving the repo, build and check: `--issue ../x` | `Error: ../x: path is outside the repository` | No files touched; no `build/` folder. |
| Symlinked issue pages folder: `pages/issue-01` links outside the repo | `Error: pages/issue-01: path is a symlink; refusing to read outside the repo` | No `build/` folder, link target unchanged and no temp entry. |
| Symlinked page image: `pages/issue-01/page-01.png` links outside the repo | `Error: pages/issue-01/page-01.png: path is a symlink; refusing to read outside the repo` | No `build/` folder, link target unchanged and no temp entry. |
| Symlinked built PDF before build: `build/pdf/issue-01.pdf` links outside the repo | `Error: cannot write build/pdf/issue-01.pdf: path is outside the repository` | No handoff folder, link target unchanged and no temp entry. |
| Symlinked built PDF at handoff read after build: `build/pdf/issue-01.pdf` links outside the repo | `Error: build/pdf/issue-01.pdf: built PDF is outside the repository` | No handoff folder, link target unchanged and no temp entry. |
| Symlinked handoff issue folder during build: `build/handoff/issue-01` links outside the repo | `Error: cannot write build/handoff/issue-01: path is a symlink; refusing to write through it` | Link target folder empty and no temp entry. |
| Symlinked handoff issue folder during check: `build/handoff/issue-01` links outside the repo | `Error: build/handoff/issue-01: path is a symlink; refusing to read outside the repo` | Link target folder empty and no temp entry. |
| Delivery note missing | `Error: build/handoff/issue-01: required file is missing: delivery-note.txt` | Missing note stays missing; no temp entry. |
| Delivery note empty or whitespace only | `Error: build/handoff/issue-01/delivery-note.txt: file is empty` | Note unchanged by the check; no temp entry. |
| Delivery note invalid UTF-8 | `Error: build/handoff/issue-01/delivery-note.txt: not valid UTF-8` | Note unchanged by the check; no temp entry. |
| Delivery note unreadable: mode 0000 | `Error: build/handoff/issue-01/delivery-note.txt: cannot read: permission denied` | Note unchanged by the check; no temp entry. |
| Delivery note not a plain file: directory | `Error: build/handoff/issue-01/delivery-note.txt: not a regular file` | Folder unchanged by the check; no temp entry. |
| Delivery note symlinked outside the repo | `Error: build/handoff/issue-01/delivery-note.txt: path is a symlink; refusing to read outside the repo` | Link target unchanged; no temp entry. |
| Checklist missing while the note names it | `Error: build/handoff/issue-01: note names missing file: checklist.txt` | Missing checklist stays missing; no temp entry. |
| Checklist missing and its note line removed | `Error: build/handoff/issue-01: required file is missing: checklist.txt` | Missing checklist stays missing; no temp entry. |
| Checklist empty with a matching note size | `Error: build/handoff/issue-01/checklist.txt: file is empty` | Folder unchanged by the check; no temp entry. |
| Checklist wrong status line | `Error: build/handoff/issue-01/checklist.txt: line 2 is 'Built PDF issue-01.pdf: missing'; expected 'Built PDF issue-01.pdf: present'` | Folder unchanged by the check; no temp entry. |
| Checklist last line missing | `Error: build/handoff/issue-01/checklist.txt: checklist line is missing: Checklist checklist.txt: present` | Folder unchanged by the check; no temp entry. |
| Checklist extra line | `Error: build/handoff/issue-01/checklist.txt: line 5 is unexpected: 'Extra line'` | Folder unchanged by the check; no temp entry. |
| Checklist invalid UTF-8 | `Error: build/handoff/issue-01/checklist.txt: not valid UTF-8` | Folder unchanged by the check; no temp entry. |
| Checklist unreadable: mode 0000 | `Error: build/handoff/issue-01/checklist.txt: cannot read: permission denied` | Folder unchanged by the check; no temp entry. |
| Checklist not a plain file: directory | `Error: build/handoff/issue-01/checklist.txt: not a regular file` | Folder unchanged by the check; no temp entry. |
| Old build folder holding older files from an earlier run | Clean run prints `ok (1 issues, 1 folders written)` | Old files gone; folder holds only the three fresh handoff files; no temp entry. |
| Old build folder holding a read-only file: `old-notes.txt` mode 0444 | `Error: cannot write build/handoff/issue-01/old-notes.txt: file is read-only` | Old handoff folder byte-for-byte; no temp entry. |
| Stale temp folders or symlink temp entries in `build/handoff/` from earlier runs | Clean run prints `ok (1 issues, 1 folders written)` | Stale temp entries removed; symlink target unchanged; only `issue-01` remains. |
| Stale temp folder seen by check: `.issue-01.after.tmp` | `Error: build/handoff/.issue-01.after.tmp: stale temporary entry is present` | Folder unchanged by the check; no temp entry. |
| Folder over the cap on build: fixture total 111933 bytes, test cap 111932 bytes | `Error: build/handoff/issue-01: folder is too large: 111933 bytes; cap is 111932 bytes` | Old handoff folder byte-for-byte; no temp entry. |
| Folder over the cap on check: fixture total 111933 bytes, test cap 111932 bytes | `Error: build/handoff/issue-01: folder is too large: 111933 bytes; cap is 111932 bytes` | Handoff folder byte-for-byte; no temp entry. |
| Cap exactly equal to the fixture total | Check prints `ok (3 files, 11 note lines, 0 problems)` | Folder untouched; no temp entry. |
| Build folder is a file instead of a folder | `Error: cannot write build/handoff/issue-01: parent path is not a folder` | No handoff folder; no temp entry. |
| Handoff parent is a file instead of a folder | `Error: cannot write build/handoff/issue-01: parent path is not a folder` | No handoff folder; no temp entry. |
| Build folder read-only: `build` mode 0555 | `Error: cannot write build/handoff/issue-01: folder is read-only` | Empty build folder; no handoff folder; no temp entry. |
| Temp folder creation fails halfway: `mkdtemp` raises `disk full` | `Error: cannot write build/handoff/issue-01: disk full` | Old handoff folder byte-for-byte; no temp entry. |
| Folder creation fails halfway: `build/handoff` `mkdir` raises `disk full` | `Error: cannot write build/handoff: disk full` | No handoff folder; no temp entry. |
| Second of two issue folders fails during swap: `os.replace` raises `disk full` | `Error: cannot write build/handoff/issue-02: disk full` | Both old handoff folders byte-for-byte; no temp entry; a later clean run succeeds. |
| Built PDF absent on build: `build/pdf/issue-01.pdf` missing | `Error: build/pdf/issue-01.pdf is not found` | No handoff folder; no temp entry. |
| Built PDF not a plain file: directory | `Error: build/pdf/issue-01.pdf: not a regular file` | No handoff folder; no temp entry. |
| Built PDF unreadable: mode 0000 | `Error: build/pdf/issue-01.pdf: cannot read: permission denied` | No handoff folder; no temp entry. |
| Built PDF malformed on build: header missing | `Error: build/pdf/issue-01.pdf: not a valid PDF: missing PDF header` | Old handoff folder byte-for-byte; no temp entry. |
| Handoff PDF absent on check | `Error: build/handoff/issue-01: note names missing file: issue-01.pdf` | Missing PDF stays missing; no temp entry. |
| Handoff PDF malformed on check: header missing | `Error: build/handoff/issue-01/issue-01.pdf: not a valid PDF: missing PDF header` | Folder unchanged by the check; no temp entry. |
| Socket use attempt inside the guarded test environment | Blocked with `network use is blocked`; no test or tool opens a network socket. | No files written. |

## Rehearsal, gate and runtime

- `python scripts/book_rehearsal.py --break handoff` still removes
  `checklist.txt` and `handoff_check.py` still prints
  `Error: build/handoff/issue-01: note names missing file: checklist.txt`;
  the rehearsal prints `CAUGHT: break 'handoff' refused by handoff`.
- A clean rehearsal still runs all 14 steps and prints the handoff line
  `ok (3 files, 11 note lines, 0 problems)`.
- `scripts/print_check.py --rules-only` still runs the handoff build and check
  inside the existing `panel art` gate entry, so the gate stays at 15 checks.
- No workflow changed. The 900 s rule stays. The new hardening test file runs
  in about 1.6 seconds alone because it shares one cached clean build.

## Left for Jermont

Nothing is needed from Jermont for this piece. The handoff folder cap stays
300 MB.
