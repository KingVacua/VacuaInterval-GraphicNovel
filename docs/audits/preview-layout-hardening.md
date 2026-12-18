# Preview and Layout Sheet Hardening Audit

This audit covers `scripts/build_preview.py` and `scripts/layout_sheet.py` on
temp copies of the repo tree. Each row is one risk: checked and already safe,
or fixed in this change.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Issue folder name with HTML characters | fixed | The preview did not show the issue folder name when a script had a title. It now prints the folder name as escaped plain text, and the title fallback stays escaped. |
| Script line, caption, lettering and title with `< > & " '` | pass | All dynamic preview text is escaped with `html.escape(..., quote=True)`. The test parses the page and checks the text appears as plain text. |
| Full `<script>` tag or `onerror` attribute in story text | pass | Story text is escaped inside `<pre>` and text nodes. The test parses the page and asserts no script tag, event attribute or raw story tag exists. |
| Alt text and attributes | pass | The alt text is fixed mechanical text and is escaped. The test checks attributes contain no raw markup, event handler or remote URL. |
| JSON blob embedded in the page | pass | Neither builder emits JSON or a script block. The parsed page contains only the allowed HTML tags. |
| Layout sheet story text | pass | The layout sheet prints only mechanical labels and warnings. Malicious titles, captions, dialogue and folder names do not appear in its HTML. |
| Very long line, unicode and emoji | pass | Both builders keep long lines and UTF-8 text without a traceback. |
| Blank line and panel with no caption | pass | The preview keeps the panel and renders an empty script block without a traceback. |
| Script with only a title | pass | The preview builds a page with `No pages yet.`; the layout sheet builds a sheet with `No pages.`. |
| Empty issue folder | fixed | The preview skipped an empty issue folder, and the layout sheet failed on it. Both now build a page or sheet with no pages. |
| Missing `script.md` | fixed | In all-issues mode the preview stopped at the first missing script. It now prints one plain `Error:` line naming the folder, skips that issue, builds the rest, and exits 1. A single issue or layout sheet path still prints one plain `Error:` line naming the folder. |
| Missing panel image | pass | The preview shows `missing` and keeps building. |
| Unreadable, zero-byte or non-image panel file | fixed | The preview used to emit an `<img>` for any matching file. It now skips files that are unreadable, empty, not PNG or JPEG, or not a real image and shows `missing`. The art check still reports bad art. |
| Symlinked script or image outside the repo | fixed | The preview followed symlinked scripts and images and read or linked outside the repo. It now refuses symlinked scripts and skips symlinked images and lettering, with no outside read. The layout sheet refuses symlinked or outside script paths. |
| Output inside `script/`, `.git`, `story-bible/` or `lettering/` | fixed | The layout sheet could write into any folder. It now refuses those folders, plus `panels/`, `canon/` and `roles.json`, before creating any folder. |
| Output through a symlink | fixed | Both builders could write through a symlinked output file or parent folder. They now refuse a symlink target or parent component. |
| Overwrite existing output | pass | The documented default rebuild replaces its output file, and `--output` replaces its target. A read-only file or folder is refused, and the old file stays whole. |
| Failed write leaves no half file | fixed | Both builders wrote directly. They now write a temp file in the output folder, flush it, and rename it. A failure removes the temp file and keeps the old file whole. |
| Bad arguments | fixed | The layout sheet used argparse usage text and exit 2, and the preview accepted help with other arguments. Both now print one plain `Error:` line and exit 1 with no usage text. A sole help flag prints usage. |
| Remote resources | pass | The preview uses inline CSS and local relative image paths only. The layout sheet uses inline CSS only. The test parses tags and finds no remote URL or script, link or iframe tag. |
| Repeat runs byte-identical | pass | Two runs on the same tree give byte-identical preview and layout sheet files. |
| Source folders and canon files untouched | pass | A snapshot of `script/`, `panels/`, `lettering/`, `story-bible/`, `roles.json` and canon files stays the same. Only the documented output path changes. |
| Checks and tests leave no repo leftovers | pass | The new tests run in temp roots. The existing full check runs the preview into the documented, ignored `build/` folder. |

The test coverage is in the new preview and layout test file. Run the full gate
with `python scripts/check_all.py`.
