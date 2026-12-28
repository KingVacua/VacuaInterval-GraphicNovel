# Art Drift Audit

This audit covers `scripts/art_drift.py`. The tool compares every drawn panel
with the written scene it is supposed to show. It reads:

- `scenes/issue-NN.json` (the scene briefs);
- `poses/issue-NN.json` (the pose records);
- `docs/art-review/issue-NN.json` (the art review records);
- `panels/issue-NN/` (to find which panels have a drawn image).

It writes `docs/art-review/art-drift.json` and
`docs/art-review/art-drift.md` through `scripts/safe_write.py` with
`write_text_many`. It prints one plain line per issue:

`OK: issue-01 drawn 48 drift 48 unchecked 0; issue-02 drawn 8 drift 0 unchecked 0; issue-03 drawn 0 drift 0 unchecked 0`

## What it compares

For each panel that has a drawn image:

- **Declared shot, angle and lens.** A current scene brief starts with
  `Shot at angle, lens.` in `essentials`. The tool compares these three values
  with the `shot`, `angle` and `lens` in the review record. A pose record that
  carries `shot`, `angle` or `lens` is compared too.
- **Scene brief text.** The tool compares the brief `Location`, `Action` and
  `Feeling` text with the review record `location`, `action` and `feeling`, and
  the brief emotion and body signal with the pose record `note` when the note
  uses the `Action:` form. It checks the pose record `action` is a word-boundary
  start of the brief action. For an older brief with no declared camera prefix,
  the tool checks that the review `staging` is a start of the brief
  `essentials`.
- **Review date against brief date.** The tool finds the day the panel scene
  brief last changed from the git history of `scenes/issue-NN.json`. A panel
  changes at the newest commit where its brief differs from the one before. If
  git is not available, the file modification date is used. A review record
  date older than that day is drift.

A panel is **drift** when any compared field differs or the review date is
older than the brief change day. A panel with no review record, or a review
record with no valid date, is **unchecked**, not drift. A panel with no
difference is **clean**. The report says `drift`, `unchecked` or `clean` for
every drawn panel and lists each difference with the scene value, recorded
value and source.

## Refusals and check mode

The tool refuses plainly with one `Error:` line and exit 1, and changes no
report, when an input file is missing, unreadable, a symlink, invalid JSON or
the wrong shape, or when a panel id repeats in a scene, pose or review file.
It also refuses when a drawn panel has no scene brief.

`python scripts/art_drift.py --check` builds the report in memory and exits 1
only when the committed report file is missing, unreadable or out of date with
the data. It never exits 1 because drift exists. Drift still blocks release
only through the existing preflight missing-art rule when a panel has no image.
The check runs in the existing `panel art` entry of `scripts/check_all.py`, so
the gate stays at 15 checks.

## What it cannot see

- It compares records and dates, not pixels. It cannot tell whether the drawn
  image really looks like the new brief when the written fields agree.
- It cannot see art that is wrong in a way the text does not name: wrong
  expression, wrong light direction, a missing figure, a changed costume.
- An older scene brief with no declared shot, angle or lens text has no camera
  values to compare; the tool checks the review `staging` text instead. The
  pose records today hold no `shot`, `angle` or `lens` fields, so those are
  compared only when a pose record carries them.
- It uses git history for the day a brief changed. In a shallow clone with one
  commit it falls back to the file date, so a commit date before that day
  cannot be seen. Files changed without a commit use the current day.
- It does not change any scene, pose, review, script, image, canon or art rule.
  It does not fix drift; it only reports it.
