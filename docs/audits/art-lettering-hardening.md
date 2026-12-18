# Art and Lettering Hardening Audit

This audit covers `scripts/art_check.py`, `scripts/lettering_check.py` and
`scripts/panel_spec.py` on temp copies of the repo tree. Each row is one
requirement: checked and already safe, or fixed in this change.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Files: symlinked inputs, missing, zero-byte, corrupt, wrong-type, unreadable or very large inputs | fixed | All three scripts followed symlinked scripts, lettering files, panel folders and images. They now refuse symlinked paths and files outside the repo without reading them. Missing scripts in non-empty issue folders, missing folders, zero-byte, invalid UTF-8, unreadable, wrong-type and oversized text or image inputs now give one plain line naming the file or folder. No input gives a traceback, and JSON lists or other wrong-type files cannot pass as scripts or lettering. Image size is capped before reading. |
| Spec fields: wrong types, unknown fields, empty strings, very long values, unicode and control characters, negative or zero sizes | fixed | `panel_spec.py` now validates `Status`, `Page count`, `Canon references`, the optional `Game tie-in` field, `## Page N` and `### Panel N` headings and the documented panel field names and values. Each problem names the field in a plain line. Spec entries and `panel_pixel_size()` validate whole numbers and positive sizes. Empty required fields, wrong types, unknown fields, text over the documented 200 character caption, dialogue, SFX and lettering limit, non-ASCII control text and zero or negative numbers fail. The optional `Game tie-in` field, empty optional panel fields and story text with unicode still pass; no new fields were added. |
| Real faults each fail and valid data passes | fixed | Image size mismatch, wrong panel box and missing or extra images already failed. Lettering now fails on an empty lettering line or entry, a caption, dialogue, SFX or lettering line over 200 characters, missing or extra entries, duplicate lettering panel ids in one file or repeated script panel headings, and duplicate stage images for one panel. One negative test covers each fault and the valid fixtures still pass. |
| Determinism: stable order, repeat runs and two `PYTHONHASHSEED` values | fixed | Problem order now follows sorted issue folders, sorted file paths, sorted panel numbers and file order for field errors. Two runs with seeds `0` and `12345` give identical output for all three scripts. |
| Arguments, help and read-only runs | fixed | Unknown flags, extra arguments and missing option values now print one plain `Error:` line and exit 1 with no usage dump, like `scripts/issue_status.py`. A sole `-h` or `--help` prints usage. Runs change no file in `panels/`, `lettering/`, `story-bible/` or elsewhere. Bytecode writing is off before local imports and the tests run scripts on temp copies, so no `build/` or `__pycache__` is left in the repo. |
| `scripts/check_all.py` still passes all 15 checks, including temp-copy behavior | pass | The full gate passes all 15 checks, including `test_check_audit.py` on its reduced temp copy. |

The test coverage is in the new art and lettering test file. Run the full gate
with `python scripts/check_all.py`.
