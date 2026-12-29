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
| light | brief names a time of day | `fault_checks.light`, or the time of day in `camera_notes` |
| blood | brief names blood | `fault_checks.blood`, or a blood amount (pool, puddle, spread) in `anatomy_notes` or `camera_notes` |
| lid_pattern | brief names a well lid | `fault_checks.lid_pattern`, or the horn shape in `proportions_notes`, `anatomy_notes` or `camera_notes` |
| arm_hand_pose | brief names an arm or hand pose | `fault_checks.arm_hand_pose`, or `figures[].hands` in the pose record that asserts every hand detail in the brief and in `anatomy_notes` (palm up, fist, open, grip, flat, spread) |
| strap | brief names a strap or padding | `fault_checks.strap`, or a padded strap or cuff in `proportions_notes`, `anatomy_notes` or `camera_notes` |
| age | brief or record prose states an age | `fault_checks.age`, or the stated age in `proportions_notes` or `anatomy_notes` (an age in `camera_notes` alone is a claim, not an assertion) |

A record may carry a `fault_checks` object with one entry per fault type,
for example `{"hair": "dark hair", "light": "deep night", "age": "reads 29"}`.
The scan reads the landed sidecar fields in the review record, the pose
record and the scene brief. It never reads picture pixels and never changes
art.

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

Run `python scripts/art_repair_queue.py --check` to fail when the queue
files are missing or stale against the scan. Rebuild the scan with
`python scripts/art_record_fault_scan.py` and the queue with
`python scripts/art_repair_queue.py` after any record change. The check runs
in the `panel art` gate of `scripts/check_all.py`, which keeps the gate at
15 checks.

The story briefs in `scenes/` and the panel descriptions in `script/` are
Jermont's. These tools only read them. They never edit `scenes/`, `script/`,
canon or any drawn picture.
