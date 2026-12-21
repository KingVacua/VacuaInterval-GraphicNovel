# Issue Ready Audit

This audit covers `scripts/issue_ready.py` and its tests under `tests/`.
The tool prints one short report for one issue before it goes to the printer.
It reads only what is in the repository and changes no story text, names, canon
or art.

Run it for one issue with `python scripts/issue_ready.py --issue issue-01`, or
for every issue folder with `python scripts/issue_ready.py --all`. Add
`--report <path>` to save the same report inside the repository. Assembled page
images for an issue are read from `pages/<issue>/`.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A single issue needs many checks joined up | fixed | `--issue <name>` prints one report with one line for each item: script, panel spec, dialogue budget, page images, pages, print rules, lettering, canon references, canon and backup. Each line says `ready`, `not ready` or `unknown` with the reason in plain words. |
| Pages and canon truth | fixed | `pages` counts the image files under `pages/<issue>/` and compares the count with the layout sheet page count. A match prints `pages: ready: 2/2 page images match the layout sheet`. A missing folder prints `pages: not ready: 0/2 page images: pages/issue-01 is not found`, an empty folder prints `pages: not ready: 0/2 page images: pages/issue-01 has no page images`, and a short count prints `pages: not ready: 1/2 page images: page count differs: 1 found, 2 expected`. `canon` reads `docs/CANON-BASELINE.json` with no network call and no `--update`. It prints `canon: ready: all canon names have a baseline entry` when every script canon name has a baseline entry, or `canon: not ready: canon name '<name>' is missing from docs/CANON-BASELINE.json` with the first missing name. A baseline that is missing or cannot be read marks `canon` as `unknown` with the plain reason. |
| Rules are copied instead of reused | pass | The tool calls the existing checkers: `issue_script_check.py`, `panel_spec.py --sheet`, `print_check.py`, `lettering_check.py`, `canon_ref_check.py` and `backup_roundtrip_check.py`. Script, lettering and canon checks run on a small temp copy with only the target issue so another issue cannot change the result. |
| A checker cannot run | fixed | A missing, symlinked, unreadable, oversized, syntactically broken, crashing or timed-out checker marks only its own item `unknown` with the plain reason. The other items still report. An unreachable canon source marks canon references `unknown`. |
| Unknown issue name | fixed | The run prints one plain `Error:` line and exits 1 with no partial report: `Error: unknown issue 'issue-99': script/issue-99 is not found`. |
| Issue folder with no script | fixed | The run prints one plain `Error:` line and exits 1 with no partial report: `Error: script/issue-02/script.md is not found`. |
| Symlink or path outside the repo | fixed | Issue paths, issue folders, script files, lettering files, page image folders and report paths are checked before use. A symlink or outside path prints one plain `Error:` line and exits 1 with no partial report. |
| Report cannot be written | fixed | `--report <path>` writes through a temp file and a rename inside the repository. A directory, read-only file or folder, symlink, outside path or failed write prints one plain `Error:` line and exits 1 with no partial report. |
| Every issue at once | fixed | `--all` walks every issue folder in numeric order and prints one summary line per issue. A ready issue prints `issue-01: ready`. A not-ready issue prints `issue-02: not ready: first missing is <item>: <reason>`. An unknown item prints `issue-03: unknown: first unknown is <item>: <reason>`. |
| Exit codes | pass | Exit 0 when every item is ready. Exit 1 when any item is not ready or unknown, or when the request is refused. |
| Gate size and workflows | pass | The tool runs the backup round-trip check and the canon reference check, so it is not added to `scripts/check_all.py` and cannot slow the gate. The gate stays at 15 checks and no workflow file changed. `scripts/wiring_check.py` lists `issue_ready.py` as a helper script, and the existing test step runs its tests. |
