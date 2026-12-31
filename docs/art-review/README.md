# Landing a Drawn Panel

Use `scripts/art_intake.py` to land one drawn PNG and its review records in one
safe command. The tool reads the panel box and the facts in your sidecar, then
writes the image, both records and the rebuilt draw queue. It never edits story
text, scene briefs, canon or panel descriptions.

## How to land a panel

Write one small JSON sidecar with the facts you give:

```json
{
  "shot": "wide",
  "angle": "high",
  "lens": "35mm",
  "figures": [
    {"who": "Vacua", "posture": "stand", "support": "both feet on deck",
     "joints": {}, "hands": {"right": "grip on string", "left": "grip on string"},
     "contact": ["feet on concrete"], "gaze": "down the string line"}
  ],
  "proportions_note": "body scale true",
  "anatomy_note": "hands and wrists true",
  "camera_note": "matches declared wide / high / 35mm",
  "reviewer": "Your name",
  "date": "2026-12-28"
}
```

Then run this from the repo root:

```text
python scripts/art_intake.py IMAGE --issue issue-02 --panel p09 --sidecar <sidecar-file>
```

The tool checks the image and sidecar first. If all checks pass, it writes:

- `panels/issue-02/issue-02_p09_inks.png`
- the pass record in `docs/art-review/issue-NN.json`
- the pass record in `poses/issue-NN.json`
- `docs/art-review/draw-queue.json` and `docs/art-review/draw-queue.md`

It then prints the issue progress line read back from the queue on disk, for
example `issue-02 missing 31 ready 31 drawn 9 waiting 0`. Add the image and the
changed JSON/Markdown files to your branch and push through Git LFS as usual.

Run `python scripts/art_intake.py --check` to check the whole book. It runs in
the existing `panel art` gate and keeps the gate at 15 checks. On a clean book
it prints one line:

```text
OK: art intake check passed: 56 drawn panels, 0 problems
```

## What each refusal means

- `sidecar is missing required field: ...` — add the named fact. The required
  fields are `shot`, `angle`, `lens`, `figures`, `proportions_note`,
  `anatomy_note`, `camera_note`, `reviewer` and `date`.
- `is not a valid PNG` — the file is not a real PNG image. Save the panel as a
  PNG and try again.
- `is an LFS pointer file, not a PNG` — the file is a Git LFS pointer, not the
  picture bytes. Run `git lfs pull` or copy the real PNG file.
- `panel pNN declared box is W x H pixels` — the image pixel size does not
  match the panel box from the script. Resize or redraw at the exact size.
- `panel already has a pass record for a different image (old sha256 ...)` —
  this panel already passed for another picture. The old hash is shown. Make
  a new panel change with a new review, or do not replace a passed image.
- `--check`: `missing or unset review record` or `missing or unset pose
  record` — a drawn panel has no pass record (or its result or a required
  field is still unset) in one of the two record files. Run the intake command
  for that panel to write both records.
- `--check`: `panel declared box is W x H pixels` — a drawn image is the wrong
  pixel size.
- `--check`: `draw-queue.md is stale against disk` — the committed draw queue
  does not match the files on disk. Run the intake command or
  `python scripts/art_queue.py` to rebuild it.

## Record fault scan

The last sets of panels showed faults that the written record did not catch:
grey hair that should be dark, dusk light that should be deep night, blood
that reads as a tiny mark, an iron lid that reads as bars instead of a horn
shape, arms and hands off the pose, a padded strap that reads flat, and a
face that reads older than its stated age. Each of these facts needs a
checkable field in the record.

Run `python scripts/art_record_fault_scan.py` to write
`docs/art-review/art-fault-scan.json` and `docs/art-review/art-fault-scan.md`.
The scan reads every
drawn panel record in `docs/art-review/issue-NN.json`, its pose record in
`poses/issue-NN.json` and its scene brief in `scenes/issue-NN.json`. It flags
a panel when the brief claims one of the seven fault facts and no checkable
field asserts it. The report keeps per-issue counts and one line per flagged
panel with the fault type and the missing field.

Each fault type reads a fixed field:

| Fault type | Brief claim | Checkable record field |
| --- | --- | --- |
| hair | brief names hair | `fault_checks.hair`, or a hair colour in `proportions_notes`, `anatomy_notes` or `camera_notes` |
| light | the scene brief states a light in `vibes.light` | `fault_checks.light`, or record text (`camera_notes`, `anatomy_notes`, `proportions_notes`, `staging`, `action`, `location`, `script_shot`) that does not state a conflicting light source or time of day; a panel is flagged only when the record disagrees with the scene's stated light |
| blood | brief names blood | `fault_checks.blood`, or a blood amount (pool, puddle, spread) in `anatomy_notes` or `camera_notes` |
| lid_pattern | the scene brief states the iron well lid pattern (horn or barred) | `fault_checks.lid_pattern`, or the horn shape in `proportions_notes`, `anatomy_notes` or `camera_notes`, compared field by field; a field that says radial bars without the horn shape is a mismatch |
| arm_hand_pose | brief names an arm or hand pose | `fault_checks.arm_hand_pose`, or `figures[].hands` in the pose record that asserts every hand detail in the brief and in `anatomy_notes` (palm up, fist, open, grip, flat, spread) |
| strap | brief names a strap or padding | `fault_checks.strap`, or a padded strap or cuff in `proportions_notes`, `anatomy_notes` or `camera_notes` |
| age | brief or record prose states an age | `fault_checks.age`, or the stated age in `proportions_notes` or `anatomy_notes` (an age in `camera_notes` alone is a claim, not an assertion) |

A record may carry a `fault_checks` object with one entry per fault type,
for example `{"hair": "dark hair", "light": "deep night", "age": "reads 29"}`.
The scan reads the landed sidecar fields in the review record, the pose
record and the scene brief. It never reads picture pixels and never changes
art.

Before K-160 the light rule read every time word in the whole brief and
checked only `camera_notes`. It flagged 56 panels for light (issue-01 36,
issue-02 20, issue-03 0) and the lid rule flagged 5 panels (issue-01 2,
issue-02 1, issue-03 2), including a box lid and a well with no stated
pattern. The light rule now compares each record against the one stated
light in the scene brief `vibes.light`; the lid rule compares each record
field against the one stated lid pattern in the scene brief. After the
change light flags 4 panels (issue-02 p10, p23, p27; issue-03 p01) and
lid_pattern flags 3 panels (issue-02 p18; issue-03 p26, p32). Total flags
drop from 89 to 35.

Run `python scripts/art_record_fault_scan.py --check` to fail when a record
itself carries a fault claim field that does not assert the matching brief
fact, for example `fault_checks.hair` set to `grey hair` when the brief says
dark hair or an empty value. A panel with a missing field is reported by the
scan report; it is not a check failure. A record the scan cannot parse is
reported in the report, not failed. The check runs in the `panel art` gate of
`scripts/check_all.py`, which keeps the gate at 15 checks.

## Repair queue

The scan output feeds a repair queue. Run
`python scripts/art_repair_queue.py` to write
`docs/art-review/art-repair-queue.json` and
`docs/art-review/art-repair-queue.md`. The queue has one row per flagged
panel: issue, panel, fault, brief claim, the record field and its current
value, and the smallest fix (correct the record or redraw the panel). Rows
are grouped by fault so one pass can take one fault at a time. The queue
reads the scan result in `docs/art-review/art-fault-scan.json` and the
landed records only; it never changes art.

The same run reads the character check and writes
`docs/art-review/art-character-check.json`,
`docs/art-review/art-character-check.md` and the single page for Jermont,
`docs/art-review/art-decisions.md`. The page holds every art decision: the
scene fault rows first, then the character fact rows. Each group is ordered
by issue and then panel. Each row says what is wrong, asks whether to
correct the record or redraw the panel, gives the brief or sheet value and
the panel value, and gives the work each choice costs.

Run `python scripts/art_repair_queue.py --check` to fail when the queue
files, the character check files or `docs/art-review/art-decisions.md` are
missing or stale against the records, or when an answer in
`docs/art-review/art-decisions-answers.json` names a row that no longer
exists. Rebuild with `python scripts/art_record_fault_scan.py` and
`python scripts/art_repair_queue.py --write` after any record change. The
check runs in the `panel art` gate of `scripts/check_all.py`, which keeps
the gate at 15 checks.

## New panels are checked at intake

`python scripts/art_intake.py` now runs the same seven rules as the fault
scan on the record it is about to write, through the shared function in
`scripts/art_record_fault_scan.py`. It refuses the panel with a plain
message that names the record field and the scene brief stated value when
any rule would flag the new record. No copy of the rules lives in the
intake tool. Existing records are not changed by this check.

## Answers by group

Write answers in `docs/art-review/art-decisions-answers.json`. Each answer
is a scene fault or a character fact, and uses `correct_record` or `redraw`
as its `choice`, with an optional `panels` list. A scene fault answer names
`issue` and `fault`; with no `panels` list it covers every flagged row for
that issue and fault. A character fact answer names `character` and
`field`; the character can be the full name or the short name, and with no
`panels` list it covers every flagged row for that character and field. An
optional `kind` can be `scene_fault` or `character_fact`. A row with no
matching answer stays open. This file is read only; no answer changes art
or records yet.

Run `python scripts/art_decisions_report.py` to print the answered rows,
all open rows grouped by issue with scene and character rows together, and
the count of each choice per issue. Run
`python scripts/art_decisions_report.py --check` to fail when an answer
names an issue, panel, fault, character or field that is not in the queue,
uses another choice, or answers a row more than once. The check runs in
the `panel art` gate of `scripts/check_all.py`; the gate stays at 15
checks.

## Numbered answer sheet

Run `python scripts/art_answer_sheet.py --write` to build
`docs/art-review/art-decisions-numbered.md` from the current decision rows.
Each row has a stable number, issue, panel, the question, the brief or sheet
value, the panel value and the two choices. The number for each row is stored
in `docs/art-review/art-decision-numbers.json`, not taken from list order. If
a row disappears, its number is retired and never used again.

Write one answer per line in a plain text file, for example `12 redraw`,
`13 correct_record` or `14 skip`, then run
`python scripts/art_answer_sheet.py --from-answers FILE`. The tool writes
`docs/art-review/art-decisions-answers.json` in the normal answer schema. It
refuses an unknown number, a retired number, a duplicate number and a choice
that is not `correct_record`, `redraw` or `skip`, and names the line number.
`skip` leaves a row open. It never overwrites an existing answer unless
`--replace` is given; `--replace` rebuilds the answers file from the text file.

Run `python scripts/art_answer_sheet.py --check` to fail when the numbered
sheet is stale against the rows, when a live row has no number, or when the
answers file holds a number that is not live. The check runs in the
`panel art` gate of `scripts/check_all.py` under the same gate entry; the
gate stays at 15 checks. This tool never chooses an answer and never changes
art, records or canon.

## Character continuity across panels

Run `python scripts/art_character_check.py` to write
`docs/art-review/art-character-check.json` and
`docs/art-review/art-character-check.md`. The check reads the one character
sheet for each character in `canon/CHR-NNN.md`, or the cast entry in
`docs/SERIES-BIBLE.md` when a character has no full sheet. For every panel
record in issue-01, issue-02 and issue-03 it finds each named character and
compares the age, hair, build and fixed marks that the record states or
implies with that sheet. A real disagreement is flagged with the issue,
panel, field, sheet value and panel value. A field the panel states nothing
about is reported as unstated, not as a fault. Rows are grouped by
character.

Run `python scripts/art_character_check.py --check` to fail when the two
report files are missing or stale against the records and sheets. The check
runs in the `panel art` gate of `scripts/check_all.py`; the gate stays at 15
checks. It only reads; it never edits art, records or canon.

The story briefs in `scenes/` and the panel descriptions in `script/` are
Jermont's. These tools only read them. They never edit `scenes/`, `script/`,
canon or any drawn picture.
