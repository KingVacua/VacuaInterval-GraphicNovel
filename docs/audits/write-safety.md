# Write safety audit

## What changed

All book tools now write through one shared helper, `scripts/safe_write.py`.
For each write it creates a temp file in the same folder, flushes it, calls
`os.fsync`, then `os.replace` onto the real name. Any failure removes the temp
file and returns one plain line, `cannot write <path>: <reason>`.

The helper refuses:

- a symlink target or symlink parent,
- a path outside the repository,
- a missing target folder or a parent that is not a folder,
- a read-only target file or target folder,
- a target that is not a regular file.

Every existing custom fsync-then-rename copy in the tools was replaced:

- `build_preview.py`
- `layout_sheet.py`
- `write_status.py`
- `build_reader.py`
- `canon_drift_check.py`
- `panel_spec.py`
- `ready_digest.py`
- `issue_ready.py`
- `ship_status.py`
- `art_sizes.py`
- `proof_sheet.py`
- `page_proof.py`
- `build_pdf.py`
- `publish_pack.py`
- `print_handoff.py`
- `book_backup.py`

Folder swaps in `publish_pack.py` and `print_handoff.py` stay in place; only
their file writes now use the helper. `book_backup.py` keeps its `--out` path
outside the repo by treating the archive folder as its write root.

`scripts/check_write_safety.py` is a read-only report. It prints one line per
writer script, says whether it uses the shared helper, and ends with
`WRITE SAFETY: ok` or a list of scripts that still write their own way. It runs
inside the existing `panel art` gate entry, so the gate stays at 15 checks and
no workflow changed.

## Before and after

| Check | Before | After |
| --- | --- | --- |
| Temp writer copies | 16 tools each had their own temp/fsync/replace code | All 16 use `scripts/safe_write.py` |
| Write safety report | None | `scripts/check_write_safety.py` in the existing 15-check gate |
| Gate checks | 15, `OK: all 15 checks passed` | 15, `OK: all 15 checks passed` |
| Workflow files | Unchanged | Unchanged |
| Book content | Unchanged | Unchanged |
| Two-core suite time | 625.674 s | 633.754 s |

The new tests cover the helper happy path, temp cleanup on failure, symlink
refusal, outside-path refusal, missing-folder refusal, read-only refusal, and a
check that no script keeps its own fsync-then-rename copy.
