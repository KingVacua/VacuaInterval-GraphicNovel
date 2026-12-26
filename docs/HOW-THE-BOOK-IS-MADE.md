# How the Book Is Made

This page gathers the folders, roles, commands and canon rule from this repo.

## Folders and what belongs in each

- `script/` — one folder per issue (`issue-01`, `issue-02`, ...), created from
  `_ISSUE_TEMPLATE.md`. Each issue folder holds its `script.md`. Empty issue
  folders are allowed while an issue is being started.
- `panels/` — pencils, inks and colors for each issue in `panels/issue-01/`,
  with subfolders `pencils/`, `inks/` and `colors/`. Large files go through Git
  LFS. Image names follow `issue-NN_pPP_<stage>.<ext>` (for example
  `issue-01_p03_inks.png`), where `PP` is the panel number in reading order
  across the issue and stage is `pencils`, `inks`, `colors` or `flats`. Every
  scripted panel needs at least one image, and every image must be a valid PNG
  or JPEG at the panel size in [docs/PANEL-ART-SPEC.md](PANEL-ART-SPEC.md).
  When a script says `Status: final`, every panel also needs a `colors` image.
- `lettering/` — balloons, captions, SFX and the font list per issue. Each issue
  has one file, `lettering/issue-NN.md`, with one `## Page N` / `### Panel N`
  heading for each panel that has lettering. Each field line must be non-empty
  and at most 200 characters, and a panel entry can appear only once. Lettering
  begins only after the page art is approved.
- `story-bible/` — series arcs, pacing, issue outlines and themes. It also holds
  the narrative standard.
- `roles.json` — who may change what.
- `scripts/` and `tests/` — the checks, the preview builder, the issue starter,
  the status page writer and their tests. `.github/workflows/ci.yml` runs the
  checks and tests, and `.github/workflows/status.yml` runs the status page writer.
  `ci.yml` has two jobs: `checks` runs the offline checks and tests, and `network`
  runs the steps that fetch the canon archive (`Canon reference checks`, `Canon
  source checks` and `Readiness report`). Both jobs run on every push and pull
  request.

## Workflow

1. Outline in `story-bible/`, script in `script/issue-XX/`.
2. Art in `panels/issue-XX/`, lettering after art is approved.
3. Everything lands through pull requests approved by the owner.
4. If a story beat changes canon, open the change in the Canon repo first and
   note it in `CANON-CHANGELOG.md`.

## Who may change what

`roles.json` defines the roles and permissions. `scripts/roles_check.py`
enforces these areas:

| Area | Permission | Roles that may change it |
| --- | --- | --- |
| `script/` or `issues/` | `script.write` | writer, editor (`*`), founder (`*`) |
| `story-bible/` | `outline.write` | writer, editor (`*`), founder (`*`) |
| `panels/` art (`pencils/`, `inks/`, `colors/`, `flats/`) | `panels.write` | penciller, inker or colorist for that stage, editor (`*`), founder (`*`) |
| `lettering/` | `lettering.write` | letterer, editor (`*`), founder (`*`) |
| `roles.json`, `.github/workflows/` and repo root | `*` | editor (`*`), founder (`*`) |
| `docs/` and `tests/` | any listed role | anyone listed in `members` |
| any other file (fallback) | `*` | editor only (founder `*` also passes) |

Current members in `roles.json`: `KingVacua` is the founder and holds `*`. No
other members are listed. `editor` also holds `*`. `guest` has `repo.read` only
and can change only `docs/` and `tests/`.

## Commands

Start a new issue:

`python scripts/new_issue.py <number>` (for example `python scripts/new_issue.py 1`).

It creates `script/issue-01/script.md` from `_ISSUE_TEMPLATE.md` with empty
fields and no pages yet.

Run every check and all tests:

`python scripts/check_all.py`

It runs in a fixed order, prints one line per check, and exits 1 if any check
fails.

Watch pinned canon sources for changes:

`python scripts/canon_drift_check.py` compares the pinned files from
`scripts/canon_sources_check.py` with `docs/CANON-BASELINE.json` and prints
one plain `Changed:`, `Added:`, `Removed:` or `Missing upstream:` line per
state, or `No canon drift`. It reads only unless you pass `--update`.
`python scripts/canon_drift_check.py --update` is the only way to rewrite the
baseline; it writes atomically and refuses a missing upstream path or a
symlinked baseline. The weekly workflow `.github/workflows/canon-drift.yml`
runs every Monday at 09:41 UTC and on demand. It opens or updates the issue
`Canon sources changed upstream` on drift and closes it on a clean run. See
[docs/audits/canon-drift-watch.md](audits/canon-drift-watch.md).

Print the panel image spec for an issue:

`python scripts/panel_spec.py 1` prints the pixel size for each panel in
issue 1, from the page layout rules in `scripts/layout_sheet.py`. With no
number it prints every issue. See [docs/PANEL-ART-SPEC.md](PANEL-ART-SPEC.md).
It refuses symlinked inputs and files outside the repo, and validates script
headings and spec fields before printing. A missing, empty, unreadable,
oversized, invalid UTF-8 or wrong-type input, or a bad field such as a wrong
type, unknown field, negative size, control character or very long value,
prints plain lines naming the file or field. Bad arguments print one plain
`Error:` line and exit 1 with no usage dump; a sole `--help` or `-h` prints
usage.

List the panels that still have no art:

`python scripts/art_review.py` prints one block per issue with each missing
panel by page, panel id and required pixel size, a `Missing panels: N` line for
the issue, and one `Total missing panels: N` line. It reads the script panel
order and the file names under `panels/<issue>/`, writes no file and prints no
story text.

`python scripts/art_review.py --write` regenerates
`docs/art-review/missing-panels.md` from the scripts and the art folder. Each
panel row has issue, page, panel id, required size and Status: `present`,
`bad size`, `bad format` or `missing`. The list ends with the missing panel
count for each issue and the total. Do not edit the file by hand.
`python scripts/art_review.py --check` fails when the committed list is out of
date; it runs in the `Panel art checks` step of `.github/workflows/ci.yml` and
in the `panel art` gate entry of `scripts/check_all.py`. See
[docs/PANEL-ART-SPEC.md](PANEL-ART-SPEC.md).

Run the panel art and lettering checks:

`python scripts/art_check.py` checks that every scripted panel has an image at
the exact size for its panel, that every image belongs to a scripted panel and
that no stage image is duplicated. `python scripts/lettering_check.py` checks
that every panel with speech, a caption or SFX has a lettering entry. A
lettering entry must have a non-empty field line, and each caption, dialogue,
SFX and lettering line must be at most 200 characters; duplicate panel ids and
missing or extra entries fail.

Both checks refuse symlinked scripts, lettering files, panel folders and images,
and never read outside the repo. Missing, empty, unreadable, oversized, invalid
UTF-8 or wrong-type inputs give plain lines naming the file. They also validate
the script spec fields and panel fields with `scripts/panel_spec.py`, and print
all problems in a stable order. They write no file, do not create bytecode and
accept no arguments. Bad arguments print one plain `Error:` line and exit 1 with
no usage dump; a sole `--help` or `-h` prints usage.

Build the preview:

`python scripts/build_preview.py` builds every issue.
`python scripts/build_preview.py [issue-number]` builds one issue.

It writes HTML at `build/issue-NN.html` (ignored by git) through a temp file
and a rename, and replaces an existing preview file. It refuses a symlinked
`build/` folder or output file, a read-only output file or folder, and a failed
write leaves the old file whole with no temp file. Story text, titles, issue
folder names, captions, lettering and alt text are escaped as plain text. The
page uses inline styles and local images only and loads no remote resource. An
empty issue folder builds a page with `No pages yet.`. When building every
issue, a missing script in a folder with other files, a symlinked script, an
invalid UTF-8 script or a script that cannot be read prints one plain `Error:`
line naming the folder, skips that issue, builds the rest, and exits 1. A
missing, unreadable, zero-byte, non-image or symlinked panel image shows
`missing`; the art check still reports bad art. Bad arguments print one plain
`Error:` line and exit 1, with no usage text; a sole `--help` or `-h` prints
usage. On every green run, `ci.yml` uploads the `build/` folder as the workflow
artifact `preview-<run_id>-<run_attempt>` for download from the Actions run.

Build the reader:

`python scripts/build_reader.py`

It writes one self-contained HTML file at `build/reader.html` (ignored by
git) with a cover, every page in reading order with its panels in script order,
the page and issue section breaks the scripts define, and an end page. Panel
images are embedded from `panels/` as data URLs, so the file needs no network.
It uses inline styles, inline JavaScript, system fonts, no outside assets and
no links out. The reader shows one screen at a time on a phone: it prints the
page count, has Previous and Next buttons, a tap on the left or right half of
a page and a swipe left or right on the page move one screen at a time, and a
page-number selector jumps to any page. Each page fits the screen width with
no sideways scroll: images keep their shape and wide pages scale down, panels
are never cut, and long text wraps. Controls have 48 px minimum height and
wrap on narrow screens. Body text is 18 px, captions and body text meet WCAG
AAA contrast in both light and dark, and the light and dark reading options
follow the device setting. All JavaScript is inline; no script tag may load
from an outside address and no outside asset may appear. It is byte-for-byte
reproducible. It prints one line with the page count, image count and output
size. It refuses with one plain `Error:` line and exit 1 when a page is missing
its image, a page file is empty, an image is not an allowed PNG or JPEG type,
or the output would pass 20 MB. To open the reader from a run, open the run in
Actions, download the `reader-<run_id>-<run_attempt>` artifact, unzip it and
open `reader.html` in the phone browser. The existing preview artifact stays
unchanged beside it.

Build the EPUB:

`python scripts/build_epub.py`

It writes one self-contained EPUB file at `build/unacceptable.epub` (ignored by
git) beside the reader. It reads the same issues, pages and panels as the
reader, in the same order. The EPUB has a cover, every page in order, the page
and issue breaks, the end page, and every panel image inside the zip. It has a
mimetype entry first and uncompressed, a container file, a package file, a
navigation file with a readable title for each page, and one document per page.
The book title and language come from `README.md` (the first `#` heading and
the `Language:` line), not from a hardcoded builder string. The zip has sorted
entries, fixed timestamps and fixed permissions, so two builds of the same
pages are byte-for-byte identical. It contains no outside file, no script and
no remote font. It prints one line with the page count, image count and output
size. It refuses with one plain `Error:` line and exit 1, naming the page where
it applies, when a page is missing, a page is empty, a panel image is missing
or is not an allowed PNG or JPEG type, the book title or language is missing,
or the output would pass 40 MB (40,000,000 bytes). To open the EPUB from a run,
open the run in Actions, download the `epub-<run_id>-<run_attempt>` artifact
and save `unacceptable.epub` to a device or reader app. The existing preview
and reader artifacts stay unchanged beside it.

Build a layout sheet:

`python scripts/layout_sheet.py 1` builds `build/layout-issue-01.html` from one
issue script. `python scripts/layout_sheet.py script/issue-01/script.md` uses a
script path. `python scripts/layout_sheet.py --sample --output
docs/layout-sample.html` builds the sample sheet used by the status workflow.
The sheet prints only mechanical labels and never prints story text. It writes
through a temp file and a rename, and replaces an existing output file at the
chosen path. It refuses to write inside `script/`, `.git`, `story-bible/`,
`lettering/`, `panels/` or `canon/`, refuses `roles.json`, and refuses a
symlink output or parent. A read-only output or folder fails with one plain
`Error:` line and leaves the old file whole. An empty issue folder builds a
sheet with `No pages.`; a missing script in a folder with other files or a
symlinked or outside script prints one plain `Error:` line naming the folder.
Bad arguments print one plain `Error:` line and exit 1, with no usage text; a
sole `--help` or `-h` prints usage.

Print the book summary:

`python scripts/book_summary.py`

It prints one `Summary:` line with issues, pages, panels scripted, panels with
art and panels with lettering. Issue folders are read in numeric order, so
`issue-2` comes before `issue-10`, and other folder names follow by name. It
reports without failing on an empty repo. A script that is a symlink, is not
valid UTF-8, cannot be read or has a malformed `Canon references` line prints
one plain `Error:` line naming its folder, and the summary for the rest still
prints. A missing `script.md` in an issue folder that holds other files or a
`Page count` mismatch prints one plain `Error:` line and exits 1. An unknown or
extra argument prints one plain `Error:` line and exits 1, with no usage text;
`--help` prints usage.

Write the book status page:

`python scripts/write_status.py`

It writes `docs/STATUS.md`, or the path passed with `--output`, from the book
and canon counts, check results and next steps. `--root` sets the book root and
`--canon` sets a local canon clone. It writes through a temp file and a rename
in the output folder. A read-only status file, a read-only folder or a failed
write leaves the old file whole and prints one plain `Error:` line. When the
text is unchanged it does not rewrite the file, prints `Unchanged ...` and
keeps its modification time. When it writes, only the status file changes; the
checks run on a temp copy, so `build/` and bytecode do not appear in the book.
A broken script (a symlink, invalid UTF-8 or a malformed `Canon references`
line) gets one plain line naming its folder in `Next steps`, and the rest of
the status page still builds. Bad arguments print one plain `Error:` line and
exit 1, with no usage text or JSON.

Print the next step for one issue:

`python scripts/issue_status.py --issue 1` prints one plain line per fact for
issue 1 and one `Next:` line with the next thing to do. With no issue number it
lists every issue in numeric order, with other folder names after them by name.
`--issue` accepts an issue folder name or a number: an exact folder name wins,
and a number with no exact folder maps to `issue-NN`. Bad arguments and missing
issues print one plain `Error:` line and exit 1, with no JSON. `--json` prints
the same facts in a fixed key order, with relative paths only. It never writes
a file. A full listing reads canon references once, so a book with 500 issues
stays quick.

Back up and restore the book's working files:

`python scripts/book_backup.py --out backup.zip` copies the content folders
that exist (`script/`, `panels/`, `lettering/`, `story-bible/`) plus
`roles.json` into one `.zip` or `.tar.gz` archive. It adds a JSON manifest with
each file path, size and sha256, sorted. It skips `.git`, caches and files
outside those paths, and refuses an `--out` path inside a copied folder. It
refuses to replace an existing archive unless `--force` is given. It skips
symlinked files, folders and content folders, and refuses a symlink at
`roles.json`. It builds the archive in a temp file and replaces the output only
after it is complete. It prints one summary line.

`python scripts/book_restore.py --from backup.zip --into restored/` restores
into a folder that is empty or does not exist. It checks every file's size and
sha256 against the manifest before writing any file. It refuses paths that
would land outside the target, missing or bad manifests, duplicate or unsorted
manifest paths, unsupported archive entries and oversized manifests or files.
It prints one plain line per refused problem and leaves the target unchanged on
refusal. It writes only into the folder you pass.

`python scripts/backup_roundtrip_check.py` builds a temp copy with a fake issue,
backs it up, restores it to a second temp folder and compares every file byte
for byte. It prints `PASS` or the first gap. `python scripts/check_all.py` runs
it as the `backup roundtrip` check.

## Story and canon

Shared lore lives in the `VacuaInterval-Canon` repo
(`KingVacua/VacuaInterval-Canon`) and is never redefined here. Characters,
factions, timeline and style rules come from that repo. The continuity checks in
`script.md` ask that characters and timeline match Canon files and that new canon
facts are logged in `CANON-CHANGELOG.md`.
