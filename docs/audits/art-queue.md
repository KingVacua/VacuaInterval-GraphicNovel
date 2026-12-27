# Art Queue Audit: C15 Draw-Ready Missing Panel Pack

C15 makes the missing panel work in issues 02 and 03 one draw-ready pack.
`scripts/art_queue.py` reads the scripts, art folders, scene briefs, art
review records and series bible, then writes:

- `docs/art-review/draw-queue.json`
- `docs/art-review/draw-queue.md`

The default run prints one plain line with the ready and waiting counts per
issue:

`OK: issue-02 ready 40 waiting 0; issue-03 ready 36 waiting 4`

All 80 missing panels in issues 02 and 03 need **1048 x 786 pixels**. The pack
has **76 ready panels** and **4 waiting panels**. It changes no story, canon,
script, existing panel or art taste.

## What one record holds

Each missing panel image gets one record, in reading order, with no lookup
needed to draw it:

- issue, page, panel id, panel number and the expected image file name
- the panel box width and height in pixels (1048 x 786)
- the scene brief: essentials, essences (emotion, body signal, sensory),
  vibes (light, weather, palette, texture, sound), the three depths
  (foreground, middle ground, background) and continuity carry
- the declared shot, angle and lens from the art review record
- the full photo-real look rule from the `Look and light` section of
  `docs/SERIES-BIBLE.md`
- status `ready` or `waiting`, and `waiting_on` for waiting records

The JSON keeps separate `ready` and `waiting` lists plus one count row per
issue. The Markdown has a summary table, one section per record, and a separate
waiting section. A waiting record never appears in the ready list.

## Waiting on Jermont

These four panels are the four facts Jermont still has to decide. They are
marked `waiting on Jermont's decision`, and the decision is left open:

- issue-03 page 2 panel p06
- issue-03 page 6 panel p21
- issue-03 page 9 panel p34
- issue-03 page 9 panel p36

All other missing panels are ready: issue-02 has 40 ready and 0 waiting;
issue-03 has 36 ready and 4 waiting.

## Refusals

Every refusal prints one plain `Error:` line, exits 1, and names the issue,
page and panel. It never prints a traceback and never leaves a partial report.

| Refusal | What it covers |
| --- | --- |
| No scene brief | The scene file has no brief for the panel, or the brief is missing essentials, essences, vibes or a depth. The line names the issue, page, panel and `scenes/issue-NN.json`. |
| No shot or lens | The review record is missing, or its shot or lens is missing, empty or `unset`. A missing or empty angle is refused the same way. |
| Size does not match the panel box | The panel rules size and the print/page proof panel box differ, or a committed queue record carries a width or height that does not match the panel box. The line names the panel and both sizes. |
| Duplicate panel id | Two scene briefs or two review records share one panel id. The line names the issue, page, panel and source file. |
| Missing or unreadable scene file | `scenes/issue-NN.json` is absent, not a regular file, cannot be read, is not valid UTF-8 or is invalid JSON. The line names the first missing panel of that issue. |
| Report path cannot be written | The report path is a symlink, read-only, not a regular file, has an invalid parent or an outside path. The line names the first queued panel and the report path. |

## Safe write and gate

Both reports are written only through `scripts/safe_write.py`, using
`write_text_many`. Both complete temp files are staged first; if either stage
fails, no report is replaced and the old reports stay as they were. Replace is
one step per file. The tool never writes the JSON or Markdown by hand.

`--check` builds both reports in memory and exits 1 when either file is
missing, stale, symlinked or carries a wrong panel size. It runs inside the
existing `panel art` entry of `scripts/check_all.py` as an extra rule, so the
gate stays at **15 checks**. No workflow changed, and the 900 s rule did not
change.

## Tests

The art queue test module runs the tool under the shared socket guard and
covers the full counts, the four waiting panels, the record
fields, the series bible look rule, `--check` stale and size refusal, missing
scene brief, missing shot or lens, duplicate panel id, missing or unreadable
scene file, unwritable or symlinked report path, panel size mismatch and the
socket guard itself.
