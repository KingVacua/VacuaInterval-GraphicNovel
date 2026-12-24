# Write safety hardening audit

## What changed

`scripts/safe_write.py` keeps one temp file in the target folder, flushes it,
calls `os.fsync`, then `os.replace` onto the real name. Any failure removes the
temp file and raises one plain line, `cannot write <path>: <reason>`.

The helper now also:

- refuses empty paths, paths with a null byte and paths with `..`,
- refuses a symlink root, target or parent folder, including a dangling link,
- refuses a folder, read-only file or read-only folder target,
- checks the caller's `max_bytes` cap before creating the temp file for text
  and bytes, and removes the temp file before replace for a writer callback,
- makes a fixed same-folder temp name, `.<name>.tmp`, and refuses it when that
  name is already a regular file, a folder or a symlink,
- turns an error raised inside a copy callback into one plain line and never
  touches the old target file.

`scripts/check_write_safety.py` now also catches a script that writes with
its own `open(..., 'w')` call (including write, append, exclusive and update
modes) or with `os.replace` / `os.rename`, when it does not call the shared
helper. The gate still runs the same 15 checks.

## Attacks and exact refusal lines

The path shown is the path named in the error. A test fixture uses `out/` as
its folder and `data.txt` as its target.

| Attack | Exact line | What stays on disk |
| --- | --- | --- |
| Symlink target | `cannot write link.txt: path is a symlink; refusing to write through it` | Old real file unchanged; no temp. |
| Symlink parent folder | `cannot write out/linkdir/a.txt: path is a symlink; refusing to write through it` | Outside file absent; no temp. |
| Dangling symlink target | `cannot write out/dangle: path is a symlink; refusing to write through it` | Link still present; no target; no temp. |
| Path leaves the repo | `cannot write out/../../escape: path is outside the repository` | Outside file absent; no temp. |
| Target is a folder | `cannot write out/sub: path is not a regular file` | Folder unchanged; no temp. |
| Unwritable parent folder | `cannot write out/data.txt: permission denied` | Old file unchanged; no temp. |
| Full disk on fsync or replace | `cannot write out/data.txt: No space left on device` | Old file unchanged; temp removed. |
| Copy fails halfway | `cannot write out/data.txt: copy failed` | Old file unchanged; temp removed. |
| Byte count over the caller's cap | `cannot write out/big.bin: file is too large: 10 bytes; cap is 9 bytes` | Refused before the temp file exists; target absent. |
| Two writers in a row on one path | No refusal, success: the second write wins | Second content on disk; no temp left. |
| Existing temp name is a regular file | `cannot write regular/data.txt: temp path already exists` | Existing temp file and old target unchanged. |
| Existing temp name is a folder | `cannot write folder/data.txt: temp path is not a regular file` | Existing temp folder and old target unchanged. |
| Existing temp name is a symlink | `cannot write symlink/data.txt: temp path is a symlink; refusing to write through it` | Link and its outside target unchanged. |
| Relative path with `..` | `cannot write out/../out/notes: path contains '..'` | Old file unchanged; no temp. |
| Empty path | `cannot write <empty>: path is empty` | No file written. |
| Path with a null byte | `cannot write out/bad\0name.txt: path contains a null byte` | No file written. |
| New script writes its own way | `WRITE SAFETY: scripts still write their own way: book_summary.py` | Scanner exits 1; no files changed. |

The new tests live in the write-safety test module. The existing happy-path,
symlink, outside-path, missing-folder, read-only and scanner tests stay in
place. The gate still ends with `OK: all 15 checks passed`.
