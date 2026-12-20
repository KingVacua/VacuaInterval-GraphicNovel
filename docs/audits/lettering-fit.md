# Lettering Fit Audit

This audit covers the fit check added to `scripts/lettering_check.py`. The
existing lettering check was extended; no second lettering checker was added.
The check reads only what is in the repository and changes no story text,
names, canon or art.

Run the lettering check with `python scripts/lettering_check.py`.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| A caption or balloon does not fit its panel box | fixed | For each panel, the checker builds the same lettering box as the layout sheet from `spec/panel_rules.json`: the panel shape sets the characters per line and the line count from the rule ratios, and a missing shape uses the default for the number of panels on the page. Each caption, balloon, dialogue and SFX line is wrapped at the characters per line. Text that needs more lines than the box holds is refused with one plain line naming the file, issue, page, panel, field, lines needed, lines allowed and characters per line. A word longer than the characters per line is refused with its length and the maximum. The field line over 200 characters is still refused first. |
| Text runs into the panel safe margin | fixed | The panel boxes are checked against `safe_margin` from `spec/panel_rules.json` with the same page layout geometry that the print check uses. A panel box that lands inside the safe margin is refused with one plain line naming the panel and the margin. Changing the rules value changes the result with no code change. |
| Entry panel, duplicate entry or missing entry | pass | An entry whose panel is not in the layout sheet is refused as `extra lettering entry; panel does not exist in script`. An entry that appears twice for the same panel is refused as `duplicate lettering panel id`. A layout sheet panel that the script asks to letter and has no lettering entry is refused as `missing lettering entry (script has ...)`. Each refusal is one plain line in the existing wording pattern. |
| Reading order | warning | When the lettering entries are not in the order the layout sheet lists their boxes, the check prints one `Warning:` line naming the two entries. The run still exits 0. |
| Overflow visibility | fixed | The last line is one summary with the panels checked, the balloons, the captions, and the fullest box as a fraction of its line limit with its page and panel. With no entries it says the fullest box is none. |
| Ready report still works | pass | `scripts/issue_ready.py` is unchanged and keeps the same report shape and the same eight items. The lettering check reads `spec/panel_rules.json` from the repository root, so the isolated lettering run in the ready report uses the same rules file and reports these fit reasons as `not ready` with the checker's plain line. |
| Rules are data, not code | pass | Characters per line, line count, shape ratios, default shapes and the safe margin come from `spec/panel_rules.json`. A missing, symlinked or invalid rules file gives one plain error line naming the file. |
| Gate size and workflows | pass | No new check was added to `scripts/check_all.py`. The gate stays at 15 checks and no workflow file changed. The existing test step discovers the new tests. |
| Test coverage | pass | The tests cover an overflowing caption, an over-long word, a missing panel, a duplicate, a panel with no entry, the reading-order warning, the fence-post case exactly at the limit with one more line failing, the safe margin, a rule change with no code change and the ready case with its summary line. |

Run the full gate with `python scripts/check_all.py`.
