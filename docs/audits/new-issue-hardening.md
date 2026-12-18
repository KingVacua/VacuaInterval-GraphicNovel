# New Issue Hardening Audit

This audit covers `scripts/new_issue.py` and the template it reads on temp
folders. Each row is one risk: checked and already safe, or fixed in this
change.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Path escape, slash, `..` or `.` name | pass | Refused with one plain `Error:` line and exit 1. No folder is made outside `script/`. |
| `issue-` or empty name | pass | Refused with one plain `Error:` line and exit 1. No folder is made. |
| Name with spaces at the start or end | fixed | The tool used to trim the value, so ` 1 ` created issue 1. Spaces are no longer trimmed and the value is refused with one plain line. |
| Unicode or a space in the middle of a name | pass | Refused consistently: the tool accepts only a positive whole number, not a folder name. This is stated in `docs/FIRST-ISSUE.md`. |
| Name with a newline or control character | fixed | The old error echoed the raw value, so a newline split the message into two lines. The error now shows an escaped value on one plain line. |
| Name longer than the filesystem allows | fixed | A long numeric value reached `mkdir` and raised a traceback, or hit the integer digit limit. A folder-name byte cap is checked before conversion, with one plain line and no folder. |
| Existing folder, file or symlink | pass | The target is refused with one plain line naming `script/issue-NN`. Existing content is unchanged. A symlink to a folder or file and a dangling symlink are both refused without being followed. |
| Missing template | pass | One plain `Error:` line and exit 1. No issue folder is left behind. |
| Read-only template | pass | The template is readable, so the folder is complete and its file matches the template. |
| Unreadable or non-UTF-8 template | fixed | A decode error raised a traceback. It now prints one plain `Error:` line and leaves no issue folder. |
| Failed folder creation or file write | fixed | A read-only `script/` folder raised a traceback. A failed file write now removes the partial file and new folder. Both failures print one plain `Error:` line and leave nothing behind. |
| Unknown extra argument or missing number | fixed | Errors used to contain `usage:` text. They now print one plain `Error:` line and exit 1, with no usage text and no JSON. |
| Writes only the new issue folder | pass | A full temp snapshot showed only `script/issue-NN/script.md` was added. The template, roles, story-bible, panels, lettering and canon files stayed the same. |
| Template content and next stage | pass | The created file matches the template with the issue number filled in, without pages or the placeholder paragraph. It passes the issue script check, and `issue_status.py` then reports zero pages and the Next line to add pages and panels. |
| Numbering with other folders | pass | The number is supplied by the caller; the tool does not pick a number. With `issue-10`, `notes` and `issue-99x` present, `10` is refused, `11`, `99` and `100` create their exact `issue-NN` folders without touching the odd folders, and a repeat number is refused. |

The test coverage is in the new issue test file. Run the full gate with
`python scripts/check_all.py`.
