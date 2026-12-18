# Issue Status Hardening Audit

This audit covers `scripts/issue_status.py` and the shared check functions it
reuses on temp folders. Each row is one risk: checked and already safe, or
fixed in this change.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Issue folder with spaces or unicode in its name | pass | Listed and reported with one plain line and one Next line. Paths and commands stay plain; no traceback. |
| Folder named `issue-03` or `3` mixed with `issue-003` | fixed | An exact folder name now wins over numeric shorthand. A canonical label is used only for canonical `issue-NN` names. Each folder can be selected by its exact name, and next commands use the folder name. |
| Folder missing `script.md` | fixed | The plain Next line now names the exact missing path, `script/<folder>/script.md`, so a duplicate number cannot point to the wrong folder. |
| Folder with only `script.md` | pass | Reports script counts and the first missing art step with one Next line. |
| Folder with extra unrelated files | pass | Extra files and folders in the issue folder are ignored. Counts and Next line are unchanged. |
| Folder with panels or lettering but no script | pass | Reports zero pages and panels, then the plain Next line to add the script path. No traceback. |
| File named like an issue folder instead of a folder | pass | Default listing and `--issue` with plain or `--json` output give one plain refusal line and exit 1. |
| Default listing order | fixed | Listing now sorts numbered issue folders by number, then by folder name for ties, then other folder names by name. The old lexicographic order put `issue-10` before `issue-2`. |
| `--issue` missing number, zero, negative, non-number, escaping path or empty value | pass | Each gives one plain `Error:` line and exit 1. Paths with `/`, `\`, `..` or a leading `-` are refused. |
| `--issue .` accepted `script/` as an issue | fixed | The bare `.` value is now refused as an invalid issue with one plain line and exit 1. |
| `--json` with a missing issue | pass | Prints the same one plain `Error:` line as text mode and exits 1, with no JSON mixed in. |
| Unknown extra argument or missing option value | fixed | Argument parsing now prints one plain `Error:` line to stdout and exits 1, with no usage text and no JSON. |
| Next line matches the first missing step for each stage | pass | Checked missing script, no pages, broken script, no art, partial art, missing lettering, missing final colors and the done state. Each Next line matches the printed facts and the `--json` value. |
| JSON values, key order and repeat runs | pass | Text and JSON agree on counts and Next. Top-level and nested key order is fixed, paths are relative and repeat runs give byte-identical output. |
| Large book with 500 issue folders | fixed | The full listing now reads canon references once instead of rescanning every script for each issue. A 500-issue fixture drops from about 7.7 seconds to about 0.4 seconds and lists all 500 in numeric order with no recursion error. |
| Never writes a file | pass | Snapshot of every file path, size and mtime plus folder names matched before and after every listing, issue, JSON and error command. |

The test coverage is in the issue status test file. Run the full gate with
`python scripts/check_all.py`.
