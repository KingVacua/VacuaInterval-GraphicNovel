# Cinematic check: shots, angles, proportions (Jermont's rule, 2026-12-24 19:45 CT)

Before any issue releases, every panel must pass two things: a script that checks the numbers, and a signed review that checks the picture.

## 1. What every panel must declare (machine checked)

The shot, angle and lens live in `docs/art-review/issue-NN.json`, one record per panel, and the script's `Shot / framing` prose must agree with them. They are kept in the record on purpose: adding new fields to `script.md` would trip `issue_script_check.py`'s field list, and one file per issue is easier to review.

- `shot` is one of: extreme wide, wide, medium wide, medium, medium close, close, extreme close, insert, two-shot, over-the-shoulder, point of view, silhouette.
- `angle` is one of: eye level, low, high, overhead, dutch, profile, three-quarter, from behind.
- `lens` is one of: 24mm, 35mm, 50mm, 85mm, 100mm.

Rules the script enforces:
1. Every panel has all three, from the lists. Anything else refuses with the panel and the line.
2. `Lens` must fit the `Shot`: 24mm and 35mm only for wide shots; 85mm only for close and extreme close; 100mm macro only for insert; 50mm for the rest.
3. The `Shot / framing` prose must name the declared shot (case-insensitive), so the picture plan and the art prompt never drift apart.
4. Shot rhythm: never four panels in a row with the same `Shot`, and every six-panel run needs at least one wide (extreme wide, wide, medium wide) and one close or insert. A conversation on one lens is refused.
5. The panel image's aspect ratio must equal the panel box's aspect ratio from `panel_spec.py` (to within 1 pixel), and its size must equal the spec exactly. Proportions of the delivered file are checked here.

## 2. What a person must sign (picture level, record checked)

Code cannot see whether a face is drawn right or a camera angle is honoured. So each issue needs `docs/art-review/issue-NN.json`, one record per panel:

```json
{"panel": "p01", "shot": "wide", "angle": "eye level", "lens": "35mm",
 "proportions": "pass", "anatomy_notes": "hands and tools read true; scale of deck and crew correct",
 "camera_notes": "matches the declared angle and lens", "reviewer": "Buffy", "date": "2026-12-24",
 "result": "pass"}
```

What the reviewer looks at, in this order:
1. Camera: is it the declared shot and angle? A low angle puts the horizon high; an overhead looks down; an over-the-shoulder shows the shoulder.
2. Proportions: head to body, hand to forearm, shoulder to hip, eye line to ear, foot to leg. A hand that is not a hand fails.
3. Continuity: same face, same hair, same clothes, same props, same light side, across panels.
4. Canon look: the mark is a held ember, never rays; no glowing eyes; ruby red only where the canon allows it; Rhoric without ruby.

`result` is `pass` or `fail`. A failure names the fix in `anatomy_notes` or `camera_notes`.

The check refuses the issue when: a panel has no record; a record names a shot or lens that differs from the script; `result` is not `pass`; a `fail` record exists; the reviewer name is empty or `unreviewed`; or the record's date is missing.

## 3. Where it sits

- `scripts/cinematic_check.py`: reads the script, the panel spec and the review records; prints `ok (N panels, N records, N problems)` or one `Error:` line per problem; exits 1 on any problem.
- Called inside the existing print pack chain (`print_check.py --rules-only` group) so the 15-check gate count does not change.
- The publish preflight (`publish_check.py`) already runs the print pack, so a failed cinematic check blocks the release pack with no new code path.
- `--break cinematic` in `book_rehearsal.py`: one break drops a panel's review record and proves the check refuses it.
- `spec/cinematic_rules.json` holds the three lists and the lens-to-shot map, so they can be changed without touching code.

## 4. First real review status (2026-12-24 19:50 CT)

Reviewed so far by eye: p02 (pass: hands hold the string, ear ring, scale true; note: the string crosses the face, acceptable), p15 (pass: cub read, hand scale true, claws slightly long), p23 (pass: two faces, eye lines true; Nephra reads older than 36, note for the next pass), p40 (FAIL: eyes glow gold, which the canon forbids; her age reads about 50).

The 40 done panels still need one record each, and p41 to p48 wait on the image generator's daily limit. p40 is re-made before the review is signed.
