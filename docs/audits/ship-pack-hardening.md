# Ship pack report hardening audit

This audit covers the B82 hardening of the B81 extension of
`scripts/ship_status.py`. The report now refuses bad pack paths, names every
pack step that failed or was skipped, replaces the old report atomically, and
keeps its print numbers tied to `spec/print_rules.json`. It changes no
workflow, keeps the gate at 15 checks with `OK: all 15 checks passed`, keeps
the 900 s rule, and keeps `SHIP: no issues` for an empty repository. No story
text, names, canon or art changed.

## What was hardened

1. **Pack and input paths.** A symlinked `build/` folder or file under it,
   including the pack folder `build/publish`, `build/handoff`, the pack files
   `ship-note.txt`, `unacceptable.epub` and `reader.html`, is refused with one
   plain `Error:` line before the report is written. A symlinked issue folder
   or pack file under `script/`, `pages/`, `panels/` or `lettering/` is also
   refused with one plain line. A bad issue path, an unknown issue name, a
   read-only `build/` folder and a full disk during the report swap also
   print one plain line and exit 1. Outside files are never touched.
2. **Helpers and spec JSON.** Every helper script used by the report must
   exist, be a regular readable file and be executable. A missing helper line
   is `Error: scripts/publish_pack.py is not found`; a non-executable helper
   line is `Error: scripts/print_check.py is not executable`. An unreadable or
   invalid `spec/print_rules.json` or `spec/panel_rules.json` prints one line
   naming the file and the bad value.
3. **Step honesty.** The report checks each pack step and adds one blocker
   line for every step that failed or did not run. A failed `publish_pack.py`
   adds its own line plus skipped lines for the pack steps that did not run,
   for example:
   `issue-01: scripts/build_epub.py was skipped because scripts/publish_pack.py failed`.
   A failed `build_epub.py` adds
   `issue-01: scripts/build_epub.py failed: ...`. The `SHIP:` line says
   `not ready` when any pack step failed or was skipped.
4. **One report, new whole file.** A stale `build/ship-status.md` from an
   earlier run is replaced, never appended to. The report is written to a
   temp file in `build/`, then swapped into place in one `os.replace` step.
   If the write or swap fails, the old report stays whole, the temp file is
   removed and one plain `Error:` line is printed.
5. **Print numbers follow the spec.** The page and pack blocker numbers still
   come from `scripts/print_check.py` and `scripts/page_proof.py`. A change to
   bleed or ppi in `spec/print_rules.json` changes the numbers in
   `build/ship-status.md` and `build/art-sizes/<issue>.md` in the same run.

## Exact refusal lines

| Case | Exact line |
| --- | --- |
| Symlinked pack output folder | `Error: cannot write build/publish: path is a symlink; refusing to write through it` |
| Symlinked pack output file | `Error: cannot write build/publish/issue-01/ship-note.txt: path is a symlink; refusing to write through it` |
| Symlinked page file | `Error: pages/issue-01/page-01.png: path is a symlink; refusing to read outside the repo` |
| Symlinked build folder | `Error: cannot write build/: path is a symlink; refusing to write through it` |
| Unknown issue | `Error: unknown issue 'issue-99': script/issue-99/script.md is not found` |
| Missing helper | `Error: scripts/publish_pack.py is not found` |
| Non-executable helper | `Error: scripts/print_check.py is not executable` |
| Invalid print rules JSON | `Error: spec/print_rules.json: invalid JSON: ...` |
| Unreadable print rules | `Error: spec/print_rules.json: cannot read: permission denied` |
| Invalid panel rules JSON | `Error: spec/panel_rules.json: invalid JSON: ...` |
| Unreadable panel rules | `Error: spec/panel_rules.json: cannot read: permission denied` |
| Read-only build folder | `Error: cannot write build/: folder is read-only` |
| Full disk on report swap | `Error: cannot write build/ship-status.md: No space left on device` |

## Inside the report

When `scripts/publish_pack.py` fails before a pack step runs, each skipped
step gets its own blocker line:

```
SHIP: issue-01 not ready
issue-01: scripts/publish_pack.py exited 1
issue-01: scripts/build_epub.py was skipped because scripts/publish_pack.py failed
issue-01: scripts/epub_access_check.py was skipped because scripts/publish_pack.py failed
issue-01: scripts/build_reader.py was skipped because scripts/publish_pack.py failed
```

When `scripts/build_epub.py` fails, the report names that script and marks
`scripts/publish_check.py` as not ready, so `SHIP: issue-01 ready` cannot
appear. When the repository has no issues, the report is still the one line
`SHIP: no issues`.

## Rules kept

- The gate stays at 15 checks and prints `OK: all 15 checks passed`.
- No workflow file changed and no new dependency was added.
- The 900 s test rule is unchanged.
- The empty state `SHIP: no issues` is unchanged.
- All existing ship, publish, handoff, EPUB and reader tests are kept.

## Tests and runtime

The ship status test module under `tests/` runs every tool in a throwaway
repository under a socket guard. It keeps all earlier tests and adds cases for non-executable
helpers, a missing `publish_pack.py`, symlinked pack folders and files,
symlinked page files, invalid and unreadable panel rules, a failed pack step
with skipped dependent lines, a failed report swap from `main`, and a stale
report that must be replaced rather than appended. The full two-core suite was
run with `taskset -c 0,1 python3 -B -m unittest discover -s tests`. The last
complete run before the final test-speed changes took 766.6 s for 705 tests.
The final timed run exceeded the 700 s target in this environment and was
stopped at 16 min, so the under-700 s target is not yet verified on this
host.

## Left for Jermont

Nothing is needed from Jermont. Run `python scripts/ship_status.py` as before.
The report now refuses unsafe pack paths and names every failed or skipped
pack step.
