# Status and Summary Hardening Audit

This audit covers `scripts/book_summary.py` and `scripts/write_status.py` on
temp copies of the repo tree. Each row is one risk: checked and already safe,
or fixed in this change.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Odd issue folders with spaces or unicode names | pass | Summarized with no traceback. Names stay plain in lines and counts. |
| Folder with only `script.md` | pass | Counted normally. No extra files are needed. |
| Folder with extra unrelated files | pass | Extra files are ignored and stay untouched. |
| Folder with panels but no script | pass | An empty issue folder is skipped by the summary; folders with other files and no script keep the documented plain `Error:` line and exit 1. The status page excludes it and still builds. |
| `issue-10` beside `issue-2` | fixed | The old folder sort was text order, so `issue-10` came before `issue-2`. Both scripts now sort issue folders by number, then by name for ties, then other names by name. |
| File named like an issue folder | pass | Ignored by summary counts and status counts, with no traceback. Checks still report it as a failing issue check. |
| 500 issues | pass | Summary counted all 500 quickly and gave byte-identical text on repeat. Issue list order is numeric. |
| Ref to a missing canon file | pass | The status page lists a plain line with the ref and issue folder, keeps the rest of the page, and counts all valid issues. |
| Malformed `Canon references` line | fixed | A line that starts with `Canon references` but has no colon was ignored. Both scripts now give one plain line naming the folder, keep counting the issue, and continue with the rest. |
| Script that is not valid UTF-8 | fixed | The summary used replacement characters and the status writer read replacement text. Both now refuse the broken script with one plain line naming the folder and continue with the other issues. |
| Script symlink pointing outside the repo | fixed | Both scripts followed the symlink and read outside text. They now refuse the symlink, give one plain line naming the folder, skip its counts and keep the outside file untouched. |
| Read-only `STATUS.md` | fixed | A temp file plus rename would replace a read-only file in a writable folder. The writer now refuses a read-only status file with one plain `Error:` line and leaves the old file whole. |
| Read-only status folder | fixed | Writing an existing writable file inside a read-only folder could change it. The temp file cannot be made there, so the old file stays whole and one plain `Error:` line prints. |
| Failed write or rename | fixed | The writer now builds the new text in a temp file in the output folder, flushes it, then renames it. Any failure removes the temp file and keeps the old status file whole. |
| Repeat run with the same text | fixed | The old writer rewrote the file every time and changed its modification time. It now compares the text first, prints `Unchanged ...`, and leaves the bytes and modification time alone. |
| Repeat run with changed text | fixed | Only the status file changes. The checks run on a temp copy and bytecode writing is off, so no build files or cache files appear in the book. |
| Stable output and fixed section order | pass | Two runs on the same tree give byte-identical summary text and status text. Status sections stay in fixed order; problem lines are sorted by issue folder. |
| Writes only the status file or `--output` | fixed | The old status writer wrote preview HTML and bytecode in the book through its checks. Checks now run on a temp copy with bytecode off; the writer touches only the documented output path and its temp file. |
| Story text, canon, roles, story-bible and script contents | pass | A full snapshot of files, sizes and modification times stayed the same except the status file. The status options only read the book and canon and write the status file. |
| Bad summary arguments | fixed | Unknown or extra arguments used to be ignored, and help anywhere hid the error. They now print one plain `Error:` line and exit 1, with no usage text or JSON. A sole help flag still prints usage. |
| Bad status arguments | fixed | Argument errors used to print usage text on stderr and exit 2. They now print one plain `Error:` line on stdout and exit 1, with no usage text or JSON, like the issue status tool. |

The test coverage is in the new summary and status test file. Run the full gate
with `python scripts/check_all.py`.
