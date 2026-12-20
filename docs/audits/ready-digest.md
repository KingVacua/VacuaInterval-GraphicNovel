# Ready Digest Audit

This audit covers `scripts/ready_digest.py`, its tests and the weekly
`.github/workflows/ready-digest.yml` workflow. The digest reads the readiness
report that `scripts/issue_ready.py --all` already produces and turns it into
one short table for Jermont. It changes no story text, names, canon or art.

Run the digest with `python scripts/ready_digest.py`. Run
`python scripts/ready_digest.py --write build/ready-digest.md` to print the
same table and save a copy inside the repository.

## Table and summary

The tool calls `scripts/issue_ready.py --all` and does not copy its rules. It
prints one Markdown table with columns for the issue id, ready yes/no/unknown,
the first missing thing and the page image names found under
`pages/<issue>/`. A ready issue shows `none` for the first missing thing. A
missing page image folder shows `none` for the page images.

These are the exact lines for one ready issue and one not-ready issue:

```text
| Issue | Ready | First missing | Page images |
| --- | --- | --- | --- |
| issue-01 | yes | none | page-01.jpg |
| issue-02 | no | lettering: lettering/issue-02.md: issue-02 page 1 panel 1: missing lettering entry (script has caption, dialogue) | page-01.jpg |

Summary: 1 of 2 issues ready; closest to ready: issue-01 (ready)
```

These are the exact lines for one unknown issue when the canon source cannot
be reached:

```text
| Issue | Ready | First missing | Page images |
| --- | --- | --- | --- |
| issue-01 | unknown | canon references: canon source cannot be reached: file:///missing-canon.zip: path does not exist | page-01.jpg |

Summary: 0 of 1 issues ready; closest to ready: issue-01 (first unknown is canon references: canon source cannot be reached: file:///missing-canon.zip: path does not exist)
```

The summary line gives the ready count out of the total and names the issue
closest to ready. Readiness items are checked in a fixed order: script, panel
spec, dialogue budget, page images, print rules, lettering, canon references
and backup. An issue whose first missing item comes later in that list is
closer to ready. A ready issue is closest. Ties go to the lower issue number.

## Refusals and exit codes

The digest exits 0 when it prints the table, even when an issue is not ready.
It exits 1 with one plain `Error:` line and no table for these cases:

- Missing `pages/` folder: `Error: pages/: folder is missing`
- Unsupported file in an issue folder:
  `Error: pages/issue-01/notes.txt: unsupported file in issue folder`
- Empty issue list: `Error: issue list is empty: no issue folders under script/`
- A bad option, a path outside the repository, or a digest file it cannot
  write.

The script makes no network calls, calls no GitHub command and prints no
token, secret or personal name. Its subprocess output is captured and reduced
to a plain line, and unexpected exceptions print only the class name.

## Weekly workflow

`.github/workflows/ready-digest.yml` runs weekly on Monday at 09:52 UTC with
cron `52 9 * * 1` and also supports `workflow_dispatch`. It runs
`python scripts/ready_digest.py --write build/ready-digest.md`, then uses the
built-in token `${{ github.token }}` to open or update one issue titled
`Book readiness` with the label `report`.

The workflow-level permission is `contents: read` only. The job adds
`issues: write` beside `contents: read`, so the write scope sits on the job and
not on the workflow. Before creating anything, the workflow searches all
issues by title first. It updates the matching issue in place, reopens a
closed matching issue when issues are not all ready, and closes the matching
issue when every issue is ready. It has one `gh issue create` path, used only
when no matching issue exists, so it never opens a second issue. It uses no
other token or secret.

## Gate and wiring

`scripts/wiring_check.py` lists `ready_digest.py` as a helper script, so it is
not a separate gate check and `scripts/check_all.py` stays at 15 checks. The
existing test step runs `tests/test_ready_digest.py`. The tests cover the
ready, not-ready and unknown tables, the summary counts and closest issue,
both page and script unsupported-file refusals, the missing `pages/` refusal,
the empty issue list refusal, `--write`, bad arguments, and the workflow
shape.

The existing test step runs `tests/test_ready_digest.py`. Run the full gate
with `python scripts/check_all.py`.
