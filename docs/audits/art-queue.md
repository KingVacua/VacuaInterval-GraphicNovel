# Art Queue Audit: C15 Draw-Ready Pack, C16 Live Progress and C17 First Drawn Panels

C15 makes the missing panel work in issues 02 and 03 one draw-ready pack.
C16 makes the queue honest as panels get drawn: each record reports drawn
state, the report shows live per-issue progress, and broken image facts are
refused. C17 adds the first three drawn issue-02 panels, so the queue reports
them from the image files on disk. `scripts/art_queue.py` reads the scripts, art folders, scene briefs,
art review records and series bible, then writes:

- `docs/art-review/draw-queue.json`
- `docs/art-review/draw-queue.md`

The default run prints one plain line with the progress counts per issue:

`OK: issue-02 missing 37 ready 37 drawn 3 waiting 0; issue-03 missing 40 ready 36 drawn 0 waiting 4`

All 80 panels in issues 02 and 03 need **1048 x 786 pixels**. On the current
tree the pack has **37 ready and 3 drawn in issue-02**, and **36 ready, 0 drawn
and 4 waiting in issue-03**. It changes no story, canon, script, existing
panel or art taste.

## What one record holds

Each panel in issues 02 and 03 gets one record, in reading order, with no
lookup needed to draw it:

- issue, page, panel id, panel number and the expected image file name
- the panel box width and height in pixels (1048 x 786)
- the scene brief: essentials, essences (emotion, body signal, sensory),
  vibes (light, weather, palette, texture, sound), the three depths
  (foreground, middle ground, background) and continuity carry
- the declared shot, angle and lens from the art review record
- the full photo-real look rule from the `Look and light` section of
  `docs/SERIES-BIBLE.md`
- status `ready`, `drawn` or `waiting`, and `waiting_on` for waiting records
- drawn state: `drawn` is true when an image file exists, `drawn_width` and
  `drawn_height` (also reported as `actual_width` and `actual_height`) hold
  the real pixel size when drawn and null when missing, and `drawn_file` holds
  the repo-relative image path when drawn

The JSON keeps separate `ready`, `drawn` and `waiting` lists plus one progress
row per issue with `missing`, `ready`, `drawn` and `waiting`. The Markdown has
a progress table, a plain progress line per issue, one section per record, and
separate drawn and waiting sections. A drawn panel moves from the ready list to
the drawn list. A waiting record never appears in the ready list. Both a drawn
record and a missing record stay tied to the same queue record.

## Progress comes from disk

The `missing`, `ready`, `drawn` and `waiting` counts are built on every run
from the files on disk under `panels/<issue>/`, the scripts and the scene and
review data. No count is read from a stored report. When an image file lands,
the next run reports `missing` and `ready` lower by one and `drawn` higher by
one. If the report is not regenerated, `--check` exits 1 because the committed
report is stale.

## Waiting on Jermont

These four panels are the four facts Jermont still has to decide. They are
marked `waiting on Jermont's decision`, and the decision is left open:

- issue-03 page 2 panel p06
- issue-03 page 6 panel p21
- issue-03 page 9 panel p34
- issue-03 page 9 panel p36

All other panels are ready to draw: issue-02 has 37 ready, 3 drawn and
0 waiting; issue-03 has 36 ready and 4 waiting on Jermont.

## Refusals

Every refusal prints one plain `Error:` line, exits 1, and names the issue,
page and panel. It never prints a traceback and never leaves a partial report.

| Refusal | What it covers |
| --- | --- |
| No scene brief | The scene file has no brief for the panel, or the brief is missing essentials, essences, vibes or a depth. The line names the issue, page, panel and `scenes/issue-NN.json`. |
| No shot or lens | The review record is missing, or its shot or lens is missing, empty or `unset`. A missing or empty angle is refused the same way. |
| Size does not match the panel box | The panel rules size and the print/page proof panel box differ, or a committed queue record carries a width or height that does not match the panel box. The line names the panel and both sizes. |
| Drawn image size mismatch | A drawn image file is not 1048 x 786 pixels. The line names the issue, page, panel, image file, actual size and declared box size. |
| Drawn image has no queue record | An art image exists under `panels/issue-02/` or `panels/issue-03/` for a panel id that has no queue record, such as panel p41. The line names the issue, page, panel and image file. |
| Two image files for one panel differ | The same panel has two or more art image files and their bytes differ. The line names the issue, page, panel and both files. Two identical copies are accepted. |
| Image is a symlink or cannot be read | A panel image file is a symlink, unreadable, empty, not a regular file or not a valid PNG or JPEG. The line names the issue, page, panel and image file. |
| Drawn panel review record is incomplete | A drawn panel has no review record, or its review record is missing shot, angle or lens. The line names the issue, page, panel and the missing fields. |
| Duplicate panel id | Two scene briefs or two review records share one panel id. The line names the issue, page, panel and source file. |
| Missing or unreadable scene file | `scenes/issue-NN.json` is absent, not a regular file, cannot be read, is not valid UTF-8 or is invalid JSON. The line names the first queued panel of that issue. |
| Report path cannot be written | The report path is a symlink, read-only, not a regular file, has an invalid parent or an outside path. The line names the first queued panel and the report path. |

## Check command

`python3 scripts/art_queue.py --check` builds the queue from the files on disk
and prints one plain progress line per issue, for example:

`issue-02 missing 37 ready 37 drawn 3 waiting 0`

It exits 0 on a clean tree and exits 1 only when a rule above is broken or a
committed report is missing, stale, symlinked or carries a wrong panel size.
It does not fail just because panels are still ready or waiting.

## Safe write and gate

Both reports are written only through `scripts/safe_write.py`, using
`write_text_many`. Both complete temp files are staged first; if either stage
fails, no report is replaced and the old reports stay as they were. Replace is
one step per file. The tool never writes the JSON or Markdown by hand.

`--check` runs inside the existing `panel art` entry of `scripts/check_all.py`
as an extra rule, so the gate stays at **15 checks**. No workflow changed, and
the 900 s rule did not change.

## Tests

The art queue test module runs the tool under the shared socket guard and
covers the full counts, the four waiting panels, the record fields, the series
bible look rule, live drawn progress, `--check` stale and size refusal,
missing scene brief, missing shot or lens, duplicate panel id, missing or
unreadable scene file, unwritable or symlinked report path, panel size
mismatch, drawn image size mismatch, drawn image with no queue record, two
differing image files, symlink and unreadable image files, missing review
fields for a drawn panel, and the socket guard itself.
