# Panel Layout Sheet Audit

This audit covers the layout-sheet mode added to `scripts/panel_spec.py`, the
rules file `spec/panel_rules.json`, and the optional `- Shape:` panel field.
The existing pixel-size mode of `scripts/panel_spec.py` keeps its old output
and read-only behavior.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Input and refusal rules | fixed | `python scripts/panel_spec.py --sheet <issue>` accepts one issue folder under `script/`. It refuses with one plain `Error:` line and exit 1, without writing either output file, when the issue folder is missing, the folder is empty, a page has no panels, a panel has no id, two panels share an id, or a panel shape is not in the rules. The refusal leaves no partial `build/spec/` output. Bad arguments, symlinked inputs, missing `script.md`, invalid UTF-8 and malformed script fields also fail in one plain line. |
| Shape and lettering box | fixed | Each panel can state `- Shape:` using one of the rule names. When the field is blank or omitted, the default shape comes from the rule map for the number of panels on that page. The sheet shows the shape, the safe margin, and the lettering box in characters per line and lines. An unknown shape is refused with the page, panel and shape named. |
| Rules are data, not code | fixed | `spec/panel_rules.json` holds the allowed shapes and their ratios, the safe margin, the words-per-panel budget, the base line limits and the default shape map. Changing a value, adding a shape or changing the budget changes the sheet without editing code. The safe margin uses the existing 1rem page padding from the layout rules; no new art direction was added. Invalid, missing, unreadable or symlinked rules fail in one plain line. |
| Dialogue warnings | fixed | Dialogue word count is checked against `words_per_panel_budget`, and dialogue characters are checked against the panel lettering box. Over-budget dialogue is a warning, not a refusal: the run exits 0, writes both files, prints a `Warning:` line naming the page and panel id, and adds a plain note and structured warning to the sheet. The overage is stated in words and, when it applies, characters. The sheet and JSON include counts only, never dialogue text. |
| Outputs and repeat runs | fixed | The Markdown and JSON files are written to `build/spec/<issue>.md` and `build/spec/<issue>.json` through temp files and atomic replaces, with symlink and outside-repo checks. Output contains no story text, title or names. The old pixel-size mode still writes no files, so its read-only tests remain green. |
| Taste calls and ownership | pass | The rules JSON holds layout mechanics only. Art direction, staging, line weights and dialogue wording are left out, and the sheet says `owner decides`. No story text, names, canon files or role ownership were changed. |
| Existing checks and compatibility | pass | The change adds no new check to `scripts/check_all.py`; the gate stays at 15 checks and the new tests are discovered by the existing test command. The old panel pixel-size output, spec entry validation and shared helpers keep their behavior. `- Shape:` is accepted by the shared script validators without weakening existing field checks. |
| Test coverage | pass | The panel spec tests cover one clean fixture issue that writes both files and one broken fixture for each refusal, plus the over-budget warning and a rule change with no code change. The full gate and the existing art, lettering, layout and wiring tests are run before merge. |

Run the full gate with `python scripts/check_all.py`.
