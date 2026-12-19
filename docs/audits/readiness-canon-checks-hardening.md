# Readiness and Canon Checks Hardening Audit

This audit covers `scripts/readiness.py`, `scripts/wiring_check.py`,
`scripts/canon_live_check.py`, `scripts/canon_ref_check.py` and
`scripts/canon_sources_check.py` on temp copies and hostile inputs. Each row is
one risk: checked and already safe, or fixed in this change.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Missing, empty or zero-byte required files | fixed | Missing issue scripts in a non-empty issue folder, empty scripts, empty rewrite inputs and zero-byte required canon source files used to be skipped or read as empty text. Each now gives a plain `Error:` line naming the file and exits 1 while other files stay checked. Empty issue folders remain allowed. |
| Unreadable files or folders | fixed | Mode checks now refuse unreadable scripts, status inputs, workflow files, book folders and canon entries with a plain line naming the path, without relying on the user account. Other files still run. |
| Invalid UTF-8 text inputs | fixed | Scripts, roles JSON, lettering files, Markdown docs, changelog files and canon archive entries now decode strictly. Invalid bytes give one plain line naming the file instead of replacement characters. |
| Wrong file or folder types | fixed | A directory where a file is expected, or a file where a folder is expected, is refused with a plain line naming the path. This includes script, roles, panels, lettering, workflow, test, canon entry and changelog paths. |
| Symlinks pointing outside the repo | fixed | Symlinked book files, folders, workflow files, test files, panels, lettering, canon archive paths and canon character entries are refused with a plain line naming the link. Symlinks are never followed and the outside target is untouched. |
| Oversized files and archives | fixed | Caps apply before content is read: bounding text files, panel images, downloaded archives, archive member count, per-entry size and total uncompressed size. Oversized inputs fail with a plain line naming the file or archive. |
| Hostile archive layout | fixed | Archives with traversal paths, absolute paths, backslashes, control or non-ASCII entry names, duplicate entries, symlink entries, bad sizes, empty archives or too many entries are refused with a plain line. Other repositories and entries continue to be checked where possible. |
| Bad JSON fields and types | fixed | Roles JSON now rejects duplicate keys, unknown top-level, role and member fields, missing fields, null or wrong-type values, empty names, bad role and member names, unknown member roles, duplicate permissions, long values and numeric text in name, title and permission fields. Story prose unicode remains allowed. |
| Bad Canon IDs and references | fixed | Character entries require exactly one valid unique Canon ID, reject template, duplicate, empty, numeric, unicode, control and malformed IDs, and reject duplicate IDs across files. Script references reject malformed or duplicate fields, null or list values, traversal paths, bad Canon ID tokens and invalid reference tokens. |
| Unicode and control characters | fixed | Metadata fields, IDs, archive entry names and reference fields reject unicode or control characters as required. Control characters and very long lines in story, canon, changelog and lettering text are refused with the line number. Unicode story prose is still accepted. |
| Numbers written as text | fixed | Role names, titles, permission names and member roles that look numeric or boolean/null words are refused in book and canon roles JSON. Status fields with numeric text are refused. Numeric IDs without the required `CHR-` form are refused. |
| Broken canon archive or roles inputs | fixed | Unreachable network sources still print the report line; corrupt, empty, oversized, unreadable, symlinked or structurally invalid local archives and invalid canon roles fail with a plain `Error:` line. |
| One broken file must not hide others | fixed | Issues, book folders, canon entries, archive repositories and workflow/test files keep being checked after a broken input. Sorted plain errors name every broken input, and valid issues still appear in the readiness report. |
| Real faults fail, valid data passes | pass | All five checks pass on the real book tree and a local checkout of the canon repo. The canon repo currently has roles only and no character or faction entries; readiness reports that as a real blocker rather than a fault. No check was weakened. |
| Deterministic output and order | fixed | All five checks give byte-identical stdout under two different `PYTHONHASHSEED` values. Error, issue, entry and repository output is sorted. |
| Plain argument errors | fixed | Bad flags, missing option values, empty option values, duplicate positionals and extra arguments now give one plain `Error:` line and exit 1 with no usage text. A sole help flag prints usage and exits 0. |
| Read-only on inputs | pass | A snapshot of every input path, mode and byte before and after all five checks is unchanged. No build files, cache files or bytecode appear; `sys.dont_write_bytecode` is set before local imports. |
| Existing checks and canon ownership | pass | Existing tests and all 15 checks stay green. No canon or story text, issue script, or role ownership was changed; canon faults are reported as findings for Jermont, who alone sets LOCKED. |

The hardening test coverage is in the new adversarial test suite. Run the full
gate with `python scripts/check_all.py`.
