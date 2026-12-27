# Lettering fit hardening audit

## What changed

`scripts/lettering_fit.py` now checks its rules file and every panel entry
before it measures anything. The preflight that calls it now refuses a repeated
lettering panel id, a symlinked or unreadable lettering folder or file, and an
unreadable panel folder.

`scripts/safe_write.py` gains `write_text_many`. It stages every output file
first, then replaces the old files together. If any file fails to stage, no
old file is replaced and the staged temp files are removed. Preflight writes
`docs/lettering.md`, `docs/lettering.json`, `docs/preflight.md` and
`docs/preflight.json` through this helper, so a failed run leaves all old
reports in place. Every refusal is one plain `Error:` line with no traceback.

The gate stays at 15 checks, no workflow changed, and the real book counts stay
the same: 128 panels, fit first time 128, shrunk 0, cannot fit 0; print
preflight 32 pages, 12 PASS, 20 UNARTED, 0 FAIL, 1 DECISION NEEDED (Gutter).

## Attacks and exact refusal lines

The path shown is the path named in the error. `issue-01 page 1 panel 1
(panel p01)` is the panel context in the examples.

| Attack | Exact line | What stays on disk |
| --- | --- | --- |
| Rules file missing | `Error: spec/lettering_fit.json is not found` | Old reports unchanged. |
| Rules file empty | `Error: spec/lettering_fit.json: file is empty` | Old reports unchanged. |
| Rules file not JSON | `Error: spec/lettering_fit.json: invalid JSON: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)` | Old reports unchanged. |
| Rules file not an object | `Error: spec/lettering_fit.json: must be a JSON object (got [])` | Old reports unchanged. |
| Wrong type for allowed sizes | `Error: spec/lettering_fit.json: allowed_font_sizes_pt must be a non-empty list of positive numbers (got [])` | Old reports unchanged. |
| Allowed size is text or a boolean | `Error: spec/lettering_fit.json: allowed_font_sizes_pt value "12" must be a positive number` | Old reports unchanged. |
| Minimum size above largest allowed | `Error: spec/lettering_fit.json: minimum_font_size_pt (20) must equal the smallest allowed size (9)` | Old reports unchanged. |
| Allowed sizes out of order | `Error: spec/lettering_fit.json: allowed_font_sizes_pt must be largest first with no duplicates (got [9, 12, 10])` | Old reports unchanged. |
| Duplicate allowed size | `Error: spec/lettering_fit.json: allowed_font_sizes_pt must be largest first with no duplicates (got [12, 12, 9])` | Old reports unchanged. |
| Allowed size zero | `Error: spec/lettering_fit.json: allowed_font_sizes_pt value 0 must be a positive number` | Old reports unchanged. |
| Allowed size negative | `Error: spec/lettering_fit.json: allowed_font_sizes_pt value -5 must be a positive number` | Old reports unchanged. |
| Allowed size absurdly large | `Error: spec/lettering_fit.json: allowed_font_sizes_pt value 100000 is too large (max 1000) (got 100000)` | Old reports unchanged. |
| Step zero | `Error: spec/lettering_fit.json: step_pt must be a positive number (got 0)` | Old reports unchanged. |
| Step negative | `Error: spec/lettering_fit.json: step_pt must be a positive number (got -1)` | Old reports unchanged. |
| Step does not divide the size gap | `Error: spec/lettering_fit.json: allowed_font_sizes_pt steps must be multiples of step_pt (2) (got [12, 9])` | Old reports unchanged. |
| Repeated lettering panel id | `Error: lettering/issue-01.md: issue-01 page 1 panel 1: duplicate lettering panel id` | Old reports unchanged. |
| Panel entry is not a dict | `Error: issue-01 page 1 panel 1 (panel p01): panel entry 1 is not an object (got "not a dict")` | Fit refuses before any write. |
| Text empty | `Error: issue-01 page 1 panel 1 (panel p01): panel text is empty` | Fit refuses before any write. |
| Text whitespace only | `Error: issue-01 page 1 panel 1 (panel p01): panel text is empty` | Fit refuses before any write. |
| Text has control characters | `Error: issue-01 page 1 panel 1 (panel p01): panel text contains control characters` | Fit refuses before any write. |
| Text has a lone surrogate | `Error: issue-01 page 1 panel 1 (panel p01): panel text contains a lone surrogate` | Fit refuses before any write. |
| Text very long | `Error: lettering/issue-01.md: issue-01 page 1 panel 1 (panel p01): panel text is too long (10001 characters; max 10000)` | Old reports unchanged. |
| Very long single word with no break | `Error: issue-01 page 1 panel 1 (panel p01): panel text is too long (20000 characters; max 10000)` | Fit refuses before any write. |
| Lettering file is a symlink or outside the repo | `Error: lettering/issue-01.md: path is a symlink; refusing to read outside the repo` | Old reports unchanged; outside file not read. |
| Lettering folder is a symlink | `Error: lettering: folder is a symlink; refusing to read outside the repo` | Old reports unchanged; outside file not read. |
| Panel folder unreadable | `Error: panels/issue-01: cannot read folder: permission denied` | Old reports unchanged. |
| Lettering folder unreadable | `Error: lettering: cannot read folder: permission denied` | Old reports unchanged. |
| Report folder cannot write | `Error: cannot write docs/lettering.md: permission denied` | Old `docs/lettering.md` and `docs/lettering.json` unchanged; no temp. |
| Run fails halfway through the two lettering outputs | `Error: cannot write docs/lettering.json: temp path already exists` | Old `docs/lettering.md` and `docs/lettering.json` both unchanged; staged temp removed. |

The hardening tests live under `tests/`. Each test installs a socket guard
and confirms a real socket attempt is blocked.
