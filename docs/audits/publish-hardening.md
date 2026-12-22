# Publish Hardening Audit

This audit covers the B78 hardening of `scripts/publish_check.py` and
`scripts/publish_pack.py`, plus the output writers they call: `build_pdf.py`,
`print_handoff.py`, `build_epub.py`, `build_reader.py` and `panel_spec.py`.
It adds no story text, names, canon or art. It adds no new dependency, changes
no workflow, keeps the gate at 15 checks and keeps the 900 s test rule. The
empty state, the ready line shape and `--break publish` are unchanged.

## What was hardened

1. **Paths.** An issue name with `..`, a slash, an absolute path, an empty
   name or an unknown issue is refused with one plain `Error:` line and exit
   code 1. The checks run before any step or folder write, so nothing is
   written outside the repo.
2. **Symlinks.** A symlinked `build/`, `build/publish`, issue folder,
   `pages/<issue>`, `script/issue-01/script.md`, step output folder, step
   output file or finished handoff file is refused with one plain line. The
   tools never follow a symlink and never write through it.
3. **Leftovers.** `publish_pack.py` and `publish_check.py` remove stale
   `.issue-01.*.tmp` temp folders and old backup folders in `build/publish/`
   before a run. If a stale temp cannot be removed, the run refuses with one
   clear line. A stale `build/publish/issue-01/` folder is replaced by a fresh
   temp folder in one swap. A failed check leaves the earlier good folder
   byte-for-byte unchanged and writes no mixed old and new files.
4. **Size.** The whole folder cap is still 400 MB. A single file over the cap
   is refused before staging, with the file path, its size and the cap. The
   packed temp folder is checked against the expected file names and sizes
   before the swap. The copy loop enforces the cap while copying, so a file
   that grows after the size check cannot fill the disk. `panel_spec.py` now
   refuses a read-only sheet file before writing.
5. **Permission and space.** A read-only build folder, step output folder,
   step output file, old publish folder, old publish file or handoff file is
   refused before writing. A write that fails part-way, such as a full disk
   while writing a copied file or `ship-note.txt`, prints one plain line,
   clears the temp folder and leaves the earlier good folder as it was.
6. **Every blocker in one run.** `publish_check.py` and `publish_pack.py` run
   every ship step and collect every blocker. Each `issue ready` blocker is
   printed on its own `issue ready: FAIL: <reason>` line, followed by any
   later step failures, then exactly one final `PUBLISH:` line. The final line
   still uses the first blocker.
7. **Exit codes.** Exit 0 only when every step passes for every named issue
   and, for the packer, the folder is complete. Any failed step, missing
   output, guard refusal or write failure exits 1. The empty state with no
   issue still prints `PUBLISH: nothing to ship (0 issues, 0 folders written)`
   and exits 0.
8. **Plain output.** Every guard and failure prints one plain line naming the
   file or path and what is wrong. Bad input, unexpected errors and child
   failures never print a stack trace. Tokens, secrets and personal names are
   not printed.

## Refusal lines added or kept

| Case | Exact line |
| --- | --- |
| Name with `..` or slash: `publish_check.py issue-01/sub` | `Error: issue-01/sub: path is outside the repository` |
| Empty name | `Error: --issue needs an issue name` |
| Unknown issue | `Error: unknown issue 'issue-99': script/issue-99/script.md is not found` |
| Symlinked `build/` on check | `Error: cannot write build/: path is a symlink; refusing to write through it` |
| Symlinked `build/` on pack | `Error: cannot write build/publish/issue-01: build/: path is a symlink; refusing to write through it` |
| Symlinked `build/publish` | `Error: cannot write build/publish/issue-01: build/publish: path is a symlink; refusing to write through it` |
| Symlinked `script/issue-01/script.md` | `Error: script/issue-01/script.md: path is a symlink; refusing to read outside the repo` |
| Symlinked `pages/issue-01` | `Error: pages/issue-01: path is a symlink; refusing to read outside the repo` |
| Symlinked step output file | `Error: cannot write build/pdf/issue-01.pdf: path is a symlink; refusing to write through it` |
| Read-only step output file | `Error: cannot write build/reader.html: file is read-only` |
| Read-only file in old publish folder | `Error: cannot write build/publish/issue-01/old.txt: file is read-only` |
| Single file over cap | `Error: build/publish/issue-01/unacceptable.epub: file is too large: 419430401 bytes; cap is 400 MB` |
| Whole folder over cap | `Error: build/publish/issue-01: folder is too large: <bytes> bytes; cap is 400 MB` |
| Stale temp cannot be removed | `Error: cannot clean stale temp build/publish/.issue-01.locked.tmp: Permission denied` |
| Disk full part-way through staging | `Error: cannot write build/publish/issue-01/ship-note.txt: No space left on device` |
| File changes size while packing | `Error: cannot write build/publish/issue-01/<file>: size changed while packing (expected <n> bytes, got <m>)` |

The whole folder cap is still `MAX_PACK_BYTES` = 400 MB (419430400 bytes). The
single-file refusal uses the same cap before any bulk copy starts.

## Multiple blockers in one run

When page 1 has no bleed and the lettering is too long, the check prints both
blockers before the final line, for example:

```
issue ready: FAIL: page images: not ready: pages/issue-01/page-01.png: no bleed area: ...
issue ready: FAIL: lettering: not ready: lettering/issue-01.md: issue-01 page 1 panel 2: Balloons text needs 9 lines; the box holds 8 lines at 22 characters per line
...
PUBLISH: issue-01 not ready: page images: not ready: pages/issue-01/page-01.png: no bleed area: ...
```

Later steps also run and report their own blockers. No publish folder is
written when any step fails.

## Rehearsal cases

`python scripts/book_rehearsal.py --break publish` is unchanged and still
shows `issue ready` catching a page with no bleed.

A second case, `python scripts/book_rehearsal.py --break publish-symlink`,
makes `build/publish` a symlink to a folder outside the repo and runs
`scripts/publish_check.py issue-01`. The build guard refuses before any step
runs:

```
FAIL publish check
  Error: cannot write build/publish/issue-01: build/publish: path is a symlink; refusing to write through it
CAUGHT: break 'publish-symlink' refused by publish check at step build guard
```

The `panel art` gate entry still runs only `--break publish`, so the gate still
prints `OK: all 15 checks passed` and stays at 15 checks.

## Tests and runtime

The new hardening test module under `tests/` runs under a socket guard. It
covers every path refusal, symlinked build, publish, issue, pages and step
output, stale folder replacement, stale temp cleanup and refusal, an earlier
good folder kept after a failed run, a huge single file and total cap refusal
before writing, read-only output and old files, a disk-full failure part-way
that clears temps, multiple blockers in one run, both exit codes, the empty
state, and the socket guard blocking a real socket attempt.

The full two-core timed run with this change was 632.493 s for 684 unittest
methods (634 s wall), under the 700 s target and the 900 s rule. The gate run
with two cores passed all 15 checks and printed `OK: all 15 checks passed`.

## Left for Jermont

Nothing is needed from Jermont. The whole folder cap is 400 MB. Tell me if you
want a different number.
