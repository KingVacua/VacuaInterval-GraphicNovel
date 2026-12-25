_Source: owner's canon map write-up from his repos; this page is a map only and adds no canon._

# What is canon for the book

This page joins the pieces that already exist in Jermont's repos. It states no new canon. Every rule below is quoted or taken from a file in a repo, with the path so anyone can check it.

## The short answer

Canon for the book is set in one place: `KingVacua/VacuaInterval/canon/BRAIN.md`. It is marked ACTIVE, owner Vacua, operator Apollyon. Everything else is either working material under it, or the shared-universe source that the book reads from.

The living world is working material inside the book's own section. It is where the world, its people and their divine law are written down while they are still OPEN. It becomes canon only when a line is promoted to LOCKED by Jermont.

## The sources, in order of authority

### 1. The canon master: `KingVacua/VacuaInterval` -> `KingVacua/VacuaInterval/canon/BRAIN.md`

- "This is the one file. Every project uses it. Projects do not read each other."
- The Law, among its ten rules: only Vacua sets LOCKED or RETIRED; Apollyon may propose; "Do not invent canon to fill a gap."
- Every change is a patch with `status: OPEN`, and one of four moves: ADD, DEEPEN, HYBRID, RETIRE-PROPOSAL. DEEPEN keeps the old line. HYBRID keeps both parents and adds one new element.
- Sections are sealed from each other and open only when Jermont names the other project in the same message.
- Current state of the book's sections:
  - `BOOK-VACUA` (The Book of Vacua): SEALED, facts: none, 11 OPEN patches (BOOK-VACUA-0001 to 0011).
  - `BOOK-GRAPHIC` (the graphic novel): SEALED, facts: none, patches: none.
- `KingVacua/VacuaInterval/canon/BOOK-VACUA-TRUSTED-INJECTIONS.md` is the operating rules for a session that works on the book. It is subordinate to BRAIN.md and is "not story canon".

### 2. The living world and the working bible: `KingVacua/VacuaInterval` -> `projects/BOOK-VACUA/`

These are the living, open pages of the book. None of them is LOCKED canon yet, and each says so in its own header.

- `WORKING-BIBLE.md`: "The Book of Vacua Living Working Bible". Header: "Authority: OPEN working material; not LOCKED canon and not part of BRAIN.md." "All entries are proposals and user statements, not LOCKED canon." GitHub is the live working source.
- `LIVING-WORLD-AND-DIVINITY-ADDENDUM.md` (record BOOK-VACUA-WORLD-20261105-A): the living world side. Status: "OPEN working material; not LOCKED canon." It is a companion addendum to the Working Bible, "not a replacement canon master". Its move is DEEPEN: keep the parents.
  - What it asks the world and story to carry: independent people, animals, communities, institutions and artifacts beyond the protagonist's attention, with their own goals, limits and reasons to act, refuse or stay out of it. Incidental people stay incidental. Ordinary life and rest are valid outcomes. It also covers calculated chances and what changes when Vacua reaches divinity: he commands some world laws across spiritual, mental and physical domains, and not which ones.
- Other addenda sit beside it and follow the same rule: `THREE-PRESENCES-ADDENDUM.md`, `FITTER-AND-CHARACTER-ECOSYSTEM-ADDENDUM-20261118.md`, `BLACK-ARMY-AND-VHAEROK-ADDENDUM-20261121.md`, `HELENA-ARC-RECOVERY-20261031.md`, `HILT-LORE-RECOVERY.md`, `NEPHRA-RECOVERY-20261031.md`, `RHORIC-DEVELOPMENT-AND-ESCAPE-20261031.md`, `WORLD-INTEGRATION-20261031.md`, `WORKING-BIBLE-HILT-CONFLICT.md`.
- `contexts/BOOK-VACUA/` holds the working shelves: characters, scenes, sources, conflicts, visual, patches. Its own index says: "These are working shelves, not a second canon master." Its canon room holds pointers only, never a copy.

### 3. The shared universe source: `KingVacua/VacuaInterval-Canon`

This repo serves both the graphic novel and the game.

- README: "Single source of truth for the VacuaInterval universe." Rules: canon changes go through pull requests approved by the owner; every change gets a changelog entry; "Downstream repos (GraphicNovel, Unacceptable Online) read from here and never redefine canon locally."
- `BOUNDARIES.md` sets who owns what, how a source tag works, and the change process. It says:
  - Canon owns character identity, factions, world rules, timeline and the visual style guide. The graphic novel reads them and owns issue scripts, pages, panels, lettering, arcs and pacing.
  - Every entry carries one scope tag: shared, book-only or game-only. Each may carry a Reveal line and an Alt-continuity line.
  - When sources conflict, precedence runs: 1. LOCKED facts in KingVacua/VacuaInterval/canon/BRAIN.md, 2. approved entries in this repo, 3. published graphic novel pages, 4. shipped game content, 5. drafts in any repo. "The owner (Vacua) resolves disputes and records the outcome in CANON-CHANGELOG.md."
- Canon index: https://github.com/KingVacua/VacuaInterval-Canon/blob/main/docs/CANON-INDEX.md lists every canon entry by type, with its status and summary.
- `characters/_TEMPLATE.md` and `factions/README.md` define the fields; `CANON-CHANGELOG.md` records every change; `roles.json` lists who may change what. The content folders are empty today.
- Since this week the repo also checks each entry: required fields, a unique `Canon ID` of the form CHR-NNN, scope, and a changelog line.
- Run `python scripts/canon_live_check.py --canon ../VacuaInterval-Canon` from the book repo with a local clone path to check every referenced canon file, its Canon ID and its changelog line; when no clone is available it prints one line and exits 0.

### 4. The book's own working rules: `KingVacua/VacuaInterval-GraphicNovel`

- Reads canon from the other two and never writes it. `story-bible/` holds arcs, pacing and outlines. `story-bible/NARRATIVE-DIALOGUE-VISUAL-STANDARD.md` is an editorial standard, and says of itself: "It is an editorial standard, not a set of canonical events."
- `docs/HOW-THE-BOOK-IS-MADE.md` lists the folders, commands and rules. The book's checks now prove: an issue has the template sections and ordered panels; lettering matches the script; panel art exists; roles are respected; every canon reference points to a real entry in the Canon repo.

## Where the living world touches canon

- The living world addendum is a DEEPEN patch under BOOK-VACUA. It does not replace the Working Bible lines. It becomes canon only through a LOCKED fact in BRAIN.md, set by Jermont.
- A book script may cite only what exists in the Canon repo. Today that repo has no entries, so any non-empty canon reference fails the book's check. Blank or "none" passes.
- The game draws the same shared canon and never redefines it. Its own living world work (the server clock, townspeople, market) is game content and adds no canon text.

## The clash is decided

Jermont decided on 2026-12-16: BRAIN wins over canon.

1. LOCKED facts in `KingVacua/VacuaInterval/canon/BRAIN.md` come first.
2. Approved entries in `KingVacua/VacuaInterval-Canon` come after BRAIN.md.
3. When they disagree, the Canon entry is corrected to match BRAIN.md or marked, and the change is recorded in `CANON-CHANGELOG.md`.

## What this page is

A map, not a rule. It adds no canon and changes no file in either canon repo. When either side changes, the map must be corrected in the same change.
