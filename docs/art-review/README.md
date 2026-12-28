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

The story briefs in `scenes/` and the panel descriptions in `script/` are
Jermont's. This tool only reads them. It never edits `scenes/`, `script/`,
canon or any drawn picture. It writes only the landed panel image, the two
issue record files and the draw queue.
