# Publish Check Audit

This audit covers `scripts/publish_check.py` and `scripts/publish_pack.py`.
It adds no story text, names, canon or art, changes no workflow, keeps the gate
at 15 checks and keeps the 900 s test rule. The check runs the real ship tools
in order instead of copying their logic, prints one line per step and one final
`PUBLISH:` line, and exits 0 only when every step passes for every checked
issue.

## Commands

```
python scripts/publish_check.py issue-01
python scripts/publish_check.py
python scripts/publish_pack.py issue-01
python scripts/publish_pack.py
```

`scripts/publish_check.py` checks one named issue, or every issue folder under
`script/` that has a `script.md` when no name is given. It runs these steps in
this order:

1. `issue ready`
2. `print order and spreads`
3. `PDF build and PDF check`
4. `print handoff`
5. `EPUB build`
6. `EPUB access`
7. `reader build`

Each step prints one line, `step: PASS` or `step: FAIL: <one plain reason>`.
Every step runs in one pass, so every blocker is listed before the final line.
No publish folder is written when any step fails. The final line is one of:

```
PUBLISH: issue-01 ready to ship (print pack, EPUB, reader)
PUBLISH: issue-01 not ready: <first missing thing>
```

An empty repo, with no issue folder that has a `script.md`, prints exactly:

```
PUBLISH: nothing to ship (0 issues, 0 folders written)
```

and exits 0. An unknown issue, a path outside the repo, a name with `..`, a
symlink input or build path, and a read-only build folder each print one plain
`Error:` line and exit 1. Tokens, secrets and personal names are never printed;
all output is cleaned to plain text and repo paths are shown relative to the
root.

## Publish folder and ship note

`scripts/publish_pack.py` runs the same check steps and stops before writing if
any step fails. When every step passes it writes `build/publish/issue-01/`
with six files:

- `issue-01.pdf`, `delivery-note.txt` and `checklist.txt` from the handoff
  folder
- `unacceptable.epub`
- `reader.html`
- `ship-note.txt`

`ship-note.txt` is a small one-page note that lists every file in the folder
with its exact byte size, including its own size, and the file count and total
bytes. The folder cap is `MAX_PACK_BYTES` = 400 MB (419430400 bytes). A folder
over the cap is refused with the total and cap named. The tests lower the cap
in-process to exercise the refusal without writing a huge fixture.

Files are staged in a hidden temp folder beside the target and swapped into
place in one step. A failure while writing clears the temp folder. When a target
folder already exists, a failed swap restores it byte-for-byte. The tests also
assert that no temp folder or temp file remains in `build/publish/` or the test
temp directory.

## Guards and exact refusal lines

| Input | Exact refusal line |
| --- | --- |
| Path outside repo: `publish_check.py ../outside` | `Error: ../outside: path is outside the repository` |
| Name with `..`: `publish_check.py issue-01/../issue-02` | `Error: issue-01/../issue-02: path is outside the repository` |
| Absolute path outside repo: `publish_check.py /tmp/outside-issue` | `Error: outside-issue: path is outside the repository` |
| Unknown issue: `publish_check.py issue-99` | `Error: unknown issue 'issue-99': script/issue-99/script.md is not found` |
| Symlinked issue folder: `script/issue-01` links outside the repo | `Error: script/issue-01: path is a symlink; refusing to read outside the repo` |
| Symlinked pages folder: `pages/issue-01` links outside the repo | `Error: pages/issue-01: path is a symlink; refusing to read outside the repo` |
| Symlinked publish folder: `build/publish` links outside the repo | `Error: cannot write build/publish/issue-01: build/publish: path is a symlink; refusing to write through it` |
| Read-only build folder on pack: `build` mode 0555 | `Error: cannot write build/publish/issue-01: folder is read-only` |
| Read-only build folder on check: `build` mode 0555 | `Error: cannot write build/: folder is read-only` |
| Folder over cap, test cap lowered to 10 bytes | `Error: build/publish/issue-01: folder is too large: <bytes> bytes; cap is 10 bytes` |
| Failed write during pack staging | `Error: cannot write build/publish/issue-01/<file>: disk full`; old folder restored byte-for-byte and temp folder removed |

## Break and gate

`scripts/book_rehearsal.py --break publish` replaces page 1 with a trim-size
page image that has no bleed, then runs `scripts/publish_check.py issue-01`.
The rehearsal prints:

```
FAIL publish check
  issue ready: FAIL: page images: not ready: pages/issue-01/page-01.png: no bleed area: image is 1988 x 3057 pixels, needs at least 2063 x 3132 pixels for 0.125 in bleed on each side at 300 ppi
  PUBLISH: issue-01 not ready: page images: not ready: pages/issue-01/page-01.png: no bleed area: image is 1988 x 3057 pixels, needs at least 2063 x 3132 pixels for 0.125 in bleed on each side at 300 ppi
CAUGHT: break 'publish' refused by publish check at step issue ready
```

This shows the first step, `issue ready`, catches the missing bleed before the
PDF build or publish pack can run. The existing `panel art` gate entry runs
`scripts/book_rehearsal.py --break publish` as an extra helper, so the gate
still prints `OK: all 15 checks passed` and adds no 16th check.
`scripts/wiring_check.py` lists the two new helper scripts in
`NON_CHECK_SCRIPTS`.

## Tests and runtime

The publish test module under `tests/` covers the clean issue passing every
step, the exact ready and not-ready lines, both exit codes, the empty state,
every guard refusal line above, a failed step stopping before the folder write,
temp folder removal and old folder restore on a simulated write failure, the
size cap, and the socket guard that blocks network use. Every subprocess test
runs under the socket guard. The B78 hardening tests and refusal lines are in
[docs/audits/publish-hardening.md](publish-hardening.md). The full two-core
timed run is recorded in that audit, under the 700 s target and the 900 s rule.

## Left for Jermont

Nothing is needed from Jermont. The whole publish folder cap is 400 MB in
`scripts/publish_pack.py`. Tell me if you want a different number.
