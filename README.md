# VacuaInterval Graphic Novel

Production repo for the VacuaInterval graphic novel. Runs in parallel with the Rift Wardens game. Shared lore lives in the VacuaInterval-Canon repo and is never redefined here.

## Structure
- `script/` one folder per issue, written from `_ISSUE_TEMPLATE.md`
- `panels/` pencils, inks, colors (large files tracked with Git LFS)
- `lettering/` balloons, captions, SFX, fonts list
- `story-bible/` arcs, pacing, issue outlines (characters and factions come from Canon)
- `roles.json` who may change what

## Workflow
1. Outline in `story-bible/`, script in `script/issue-XX/`.
2. Art in `panels/issue-XX/`, lettering after art is approved.
3. Everything lands through pull requests approved by the owner.
4. If a story beat changes canon, open the change in the Canon repo first and note it in CANON-CHANGELOG.md.
