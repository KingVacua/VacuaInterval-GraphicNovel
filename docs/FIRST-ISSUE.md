# Make Issue 1

This page walks you from an empty book to issue 1 that passes every check.
Run commands from the repo root. Do the steps in order.

## 1. Add the people

Open `roles.json` in the book repo and `roles.json` in the Canon repo.

In the book `roles.json`, the roles are `founder`, `editor`, `writer`,
`penciller`, `inker`, `colorist`, `letterer` and `guest`. The file already lists
`KingVacua` as `founder`. Add each person under `members` with one role from
`roles`, for example `"<name>": {"role": "writer"}`. The book needs a writer,
penciller, inker, colorist and letterer. `editor` holds `*` and may change every
area. `guest` can only read, but `docs/` and `tests/` accept anyone listed.

In the Canon `roles.json`, the roles are `founder`, `writer`, `game_designer`,
`artist` and `guest`. The file already lists `KingVacua` as `founder`. Add
each person under `members` with one role from `roles`.

The role check runs in `python scripts/check_all.py` and in CI. When it is
right it says:

```text
OK: role check passed for <name> (<n> changed file(s))
```

When a name is missing it says:

```text
roles.json: member '<name>' is not listed (missing role)
```

When a role is missing from the roles list it says:

```text
roles.json: missing role '<role>'
```

When a member has a role that is not listed it says:

```text
roles.json: member '<name>' has missing role '<role>'
```

When a person tries to change an area their role does not allow, it says:

```text
<path>: area '<area>' needs '<perm>'; actor '<name>' (role '<role>') may not change it; allowed: <people>
```

The Canon repo's `ci_check.py` checks that every member has a role listed in
`roles`. A bad role says:

```text
roles.json: <name> has unknown role '<role>'
```

## 2. Add the first canon entry

Work in `KingVacua/VacuaInterval-Canon`. Add one character file under
`characters/` from `characters/_TEMPLATE.md`, or one faction file under
`factions/` using the fields in `factions/README.md`.

For a character, fill every field in the template. Use a real `Canon ID` like
`CHR-001`, not `CHR-000`. Keep the sections `## Story`, `## Visual direction`,
`## Game mapping` and `## Continuity notes`. The file name must match the Canon
ID or the title slug. `Status` must be `draft`, `approved` or `retired`.
`Scope` must be `shared`, `book-only` or `game-only`. `Playable class (if any)`
must be `Vanguard`, `Weaver`, `Sentinel`, `Cipher` or `none`.

For a faction, fill `Name`, `Ideology`, `Leadership`, `Territory`, `Allies`,
`Enemies` and `Characters that belong to it`. The file name must match the
title slug.

Add a dated section at the top of `CANON-CHANGELOG.md` with these lines:

```text
## YYYY-MM-DD
- Date: YYYY-MM-DD
- Change: ...
- Affects comic: ...
- Affects game: ...
- Approved by: ...
```

Use a real date. Keep dates newest first. In the `Change` line, name the entry
path, Canon ID or file name. Every path, Canon ID and file name named there
must exist in the repo.

When the entry check is right it says:

```text
OK: canon entries passed all checks
```

When a field is missing or blank it says:

```text
characters/<file>.md: field 'Origin' is missing or blank
```

When the changelog line is missing it says:

```text
characters/<file>.md: entry is not recorded in CANON-CHANGELOG.md
```

When the entry change and the changelog change arrive together, the pairing
check says:

```text
OK: canon entry changes are paired with CANON-CHANGELOG.md
```

When the entry changes without a `CANON-CHANGELOG.md` change, it says:

```text
characters/<file>.md: changed without a CANON-CHANGELOG.md change
```

When the changelog check is right it says:

```text
OK: changelog passed all checks
```

When a changelog field is missing or blank it says:

```text
CANON-CHANGELOG.md: 2026-12-16: field 'Change' is missing or blank
```

When `CANON-CHANGELOG.md` is missing it says:

```text
Error: CANON-CHANGELOG.md is missing
```

Open a pull request in the Canon repo with the entry and its changelog line.

## 3. Start the issue

In the book repo, run:

```text
python scripts/new_issue.py 1
```

It creates `script/issue-01/script.md` from `script/_ISSUE_TEMPLATE.md` with
empty fields and no pages yet. When it is right it says:

```text
Created script/issue-01/script.md
```

If the folder already exists it says:

```text
Error: script/issue-01 already exists; refusing to overwrite
```

The tool takes only a positive whole issue number. It does not accept a folder
name. Names with unicode or a space in the middle are refused, and names with
spaces at the start or end are refused. Names with a path separator, a newline,
a control character, a very long value or an empty value are also refused. Each
bad name prints one plain `Error:` line and exits 1, and it creates no folder.

If a folder, file or symlink already has the target name, it stops with one
plain line naming `script/issue-01` and does not overwrite or follow it. It
writes only `script/issue-NN/script.md` for the number you pass. It does not
choose a number for you, and other folder names do not change the target. A
missing template or a failed write prints one plain `Error:` line and leaves no
half-made folder. An unknown extra argument or a missing number also prints one
plain `Error:` line and exits 1.

Open `script/issue-01/script.md`. The issue script check wants these sections:
the `# Issue` heading, `Status:`, `Page count:`, `Canon references`,
`## Summary` and `## Continuity checks`. Keep the template lines too.

Set `Status:` to `outline`, `script`, `art`, `lettering` or `final`. Set
`Page count:` to the number of pages. On the `Canon references` line, put the
exact Canon ID or entry file name for each reference, or `none`. Keep the
`## Summary` paragraph and the `## Continuity checks` checklist.

When the issue script check is right it says:

```text
OK: issue scripts passed all checks
```

When a required section is missing it says:

```text
script/issue-01/script.md: missing required section '## Summary'
```

When a canon reference is wrong it says:

```text
script/issue-01/script.md: issue-01: canon reference '<ref>' does not exist in KingVacua/VacuaInterval-Canon
```

When the canon source cannot be reached it says:

```text
Error: canon source cannot be reached: <reason>
```

## 4. Write pages and panels

Write pages and panels in `script/issue-01/script.md` in this shape:

```text
## Page 1
### Panel 1
- Shot / framing: ...
- Action: ...
- Caption: ...
- Dialogue (CHARACTER): ...
- SFX: ...
- Art notes: ...
```

The checker reads `## Page N` and `### Panel N`. Start at page 1 and panel 1.
Number pages and panels in order with no gaps and no repeats. Each panel needs
at least one filled field line. An empty panel fails.

When the issue script check is right it says:

```text
OK: issue scripts passed all checks
```

When a page number has a gap it says:

```text
script/issue-01/script.md: issue-01 page 1: page number gap: expected page 1, found page 2
```

When a panel number has a gap it says:

```text
script/issue-01/script.md: issue-01 page 1: panel number gap: expected panel 1, found panel 2
```

When a page number repeats it says:

```text
script/issue-01/script.md: issue-01 page 1: repeated page number 1
```

When a panel number repeats it says:

```text
script/issue-01/script.md: issue-01 page 1: repeated panel number 1
```

When a panel is empty it says:

```text
script/issue-01/script.md: issue-01 page 1 panel 1: panel is empty
```

## 5. Add art

Put panel images under `panels/issue-01/`. Name each image like
`issue-NN_pPP_<stage>.<ext>`, for example
`panels/issue-01/issue-01_p01_inks.png`.

`PP` is the panel number in reading order across the issue: Page 1 Panel 1 is
`p01`, Page 1 Panel 2 is `p02`, Page 2 Panel 1 is `p03`. Stage is `pencils`,
`inks`, `colors` or `flats`. Every scripted panel needs at least one image.
Images must be valid PNG or JPEG files, at least 1000 x 750 pixels, and the
exact size for their panel. Run `python scripts/panel_spec.py 1` to print the
size for each panel, or read [docs/PANEL-ART-SPEC.md](PANEL-ART-SPEC.md).
When the script says `Status: final`, every panel also needs a `colors` image.

When the art check is right it says:

```text
OK: panel art passed all checks
```

When an image is missing it says:

```text
panels/issue-01: issue-01 page 1 panel 1: missing panel image for panel p01 (expected like issue-01_p01_inks.png)
```

When an image is extra it says:

```text
panels/issue-01/issue-01_p02_inks.png: issue-01: extra panel image for panel p02; no scripted page/panel matches it (script has 1 panel(s))
```

When a final issue has no colors image it says:

```text
panels/issue-01: issue-01 page 1 panel 1: missing colors image for final issue (panel p01)
```

When an image name is wrong it says:

```text
panels/issue-01/bad.png: issue-01: image name must look like issue-01_p01_inks.png
```

When an image has the wrong size it says:

```text
panels/issue-01/issue-01_p01_inks.png: issue-01 page 1 panel 1: image is 1600 x 1200 pixels, needs 1632 x 1224 pixels (panel p01)
```

When an image is not a valid PNG or JPEG it says:

```text
panels/issue-01/issue-01_p01_inks.png: issue-01 page 1 panel 1: image is not a valid PNG or JPEG
```

## 6. Add lettering

Lettering begins only after the page art is approved. Make one file per issue
at `lettering/issue-01.md` in this shape:

```text
# Lettering: issue-01

## Page 1
### Panel 1
- Balloons: ...
- Captions: ...
- SFX: ...
```

Add one `## Page N` / `### Panel N` entry for each panel where the script has
dialogue, a caption or SFX. Do not add an entry for a panel with none of those.
Every field line must be non-empty and at most 200 characters, and a panel
entry can appear only once. The checker checks presence, duplicate ids, empty
lines and line length; it does not judge the words.

When the lettering check is right it says:

```text
OK: lettering passed all checks
```

When an entry is missing it says:

```text
lettering/issue-01.md: issue-01 page 1 panel 1: missing lettering entry (script has dialogue)
```

When an entry is extra for a panel with no speech, caption or SFX it says:

```text
lettering/issue-01.md: issue-01 page 1 panel 1: extra lettering entry; script has no speech, caption or SFX for this panel
```

When an entry is for a panel that does not exist it says:

```text
lettering/issue-01.md: issue-01 page 1 panel 1: extra lettering entry; panel does not exist in script
```

## 7. Read it

Run:

```text
python scripts/build_preview.py 1
```

It builds one issue. Run `python scripts/build_preview.py` with no number to
build every issue. When it is right it says:

```text
Built build/issue-01.html
```

Open `build/issue-01.html` in a browser. It shows each page and panel with the
script text, the panel image or `missing`, and the lettering entry or
`No lettering entry.` The `build/` folder is ignored by git.

If there are no issues yet it says:

```text
OK: no issues to preview
```

If the issue script is missing it says:

```text
Error: script/issue-01/script.md is not found
```

On every green CI run, the workflow uploads the `build/` folder as the
artifact `preview-<run_id>-<run_attempt>`. Download it from the Actions run.

## 8. Before a pull request

Run every check and all tests:

```text
python scripts/check_all.py
```

A green result prints one `PASS` line for each check and ends with:

```text
OK: all 15 checks passed
```

A failure prints `FAIL <name> (exit 1)` and ends with:

```text
FAILED: <n> check(s) failed: <names>
```

To see the counts, run:

```text
python scripts/book_summary.py
```

It prints one line, for example:

```text
Summary: 1 issue, 1 page, 2 panels scripted, 2 panels with art, 2 panels with lettering.
```

Then run the readiness report:

```text
python scripts/readiness.py
```

It prints `Readiness report for the first issue`, the canon counts, the roles
on both sides, the issue counts and then `Next steps:`. Each numbered line
under `Next steps:` names one blocker and the exact action to take. Do number
1, run the command again, then do number 2, and then number 3. When nothing
blocks the next step it prints:

```text
Next steps: none.
```

If the canon side cannot be reached it prints one line:

```text
Canon source: cannot be reached (KingVacua/VacuaInterval-Canon: <reason>).
```

It still prints the book side. Fix the connection and run it again. The report
exits 0 when it can report, and exits 1 only when it cannot read the book repo,
or when the Canon `roles.json` is missing or not valid JSON.

## 9. Check one issue

Run:

```text
python scripts/issue_status.py --issue 1
```

It prints one plain line for each fact about issue 1: pages and panels found,
panels with script, panels with pencil, ink and color art, panels with
lettering, canon references and whether they match canon, and whether the
preview would build now. Then it prints exactly one `Next:` line with the one
next thing to do and the exact command or file path. Run it with no issue
number to list every issue:

```text
python scripts/issue_status.py
```

The listing is sorted in numeric issue order, then other folder names by name.
`--issue` takes an issue number or an issue folder name. If a folder has that
exact name, it is used; otherwise a number maps to `issue-NN` (for example `3`
or `issue-3` maps to `issue-03`). Folder names with spaces or unicode are
plain lines too. A folder with no `script.md` gets a Next line with the exact
missing file path. A folder with panels or lettering but no `script.md` gets
the same Next line and does not crash. A file where an issue folder should be
prints one plain refusal line and exits 1.

Add `--json` for machine-readable output. The keys have a fixed order and the
output has no timestamps or changing paths. A missing or malformed issue
folder, a bad `--issue` value (missing, zero, negative, not a number, empty or
a path outside `script/`), an unknown extra argument, and `--json` with a
missing issue all print one plain `Error:` line and exit 1. They never print
JSON with the error. It never writes a file.
