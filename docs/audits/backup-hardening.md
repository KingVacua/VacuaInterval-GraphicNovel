# Backup Hardening Audit

This audit covers `scripts/book_backup.py` and `scripts/book_restore.py` on
temp folders and hostile archives. Each row is one risk: checked and already
safe, or fixed in this change.

| Risk | Result | What was found or fixed |
| --- | --- | --- |
| Tar symlink or hardlink entry | pass | Refused as an unsupported archive entry with one plain line and exit 1. Nothing writes outside the target. |
| Tar device, fifo or character device entry | pass | Refused as an unsupported archive entry with exit 1. |
| Tar absolute path or `./` path that escapes the target | pass | Refused as an unsafe path with exit 1. |
| Zip path duplicate after `./`, case or backslash | fixed | Case-insensitive duplicates and `./` duplicates are refused. Backslash paths are refused as unsafe. |
| Zip directory with the same name as a manifest file | fixed | Refused as a directory conflict. |
| Manifest entry missing from the archive | pass | Refused with exit 1. |
| Extra archive file not in the manifest | pass | Refused with exit 1. |
| Manifest unknown field or wrong field type | fixed | Unknown fields and bad field types are refused. |
| Empty manifest list | pass | Refused as having no content files. |
| Unsorted or duplicate manifest paths | fixed | Both are refused. |
| Hash in uppercase or wrong length | fixed | Only 64 lowercase hex characters are accepted. |
| Negative size | pass | Refused with exit 1. |
| Huge manifest or too many archive entries | fixed | Caps apply to manifest bytes, manifest entries and archive entries before content is read or written. |
| Stated file size far larger than the archive | fixed | File and total size caps are checked before reading content. |
| Hash failure in the third file leaves a partial target | pass | All hashes are checked before any file is written. The target stays absent or empty. |
| Backup `--out` inside a copied folder | pass | Already refused. |
| Backup `--out` over an existing file | fixed | Refused unless `--force` is given; the option is documented. |
| Unreadable source file leaves a partial archive | fixed | Prints one plain error line and exits 1. The archive is written through a temp file and removed on failure. |
| Source symlink behavior | fixed | Symlinked files, folders and content folders are skipped. A `roles.json` symlink is refused. Both are documented. |

The test coverage is in the backup and restore test file. Run the full gate
with `python scripts/check_all.py`.
