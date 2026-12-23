# Ready Digest Audit

This audit covers `scripts/ready_digest.py`, its tests and the weekly
`.github/workflows/ready-digest.yml` workflow. The digest reads the readiness
reports that `scripts/issue_ready.py` already produces for each scripted issue
and turns them into one short table for Jermont. It changes no story text, names, canon or art.

Run the digest with `python scripts/ready_digest.py`. Run
`python scripts/ready_digest.py --write build/ready-digest.md` to print the
same table and save a copy inside the repository.

## Table and summary

The tool calls `scripts/issue_ready.py --issue` once per scripted issue and
does not copy its rules. It
prints one Markdown table with columns for the issue id, ready yes/no/unknown,
the page count as found/expected, canon as `ok` or the missing baseline name,
the first missing thing and the page image names found under
`pages/<issue>/`. A ready issue shows `none` for the first missing thing. A
missing page image folder shows `none` for the page images. The `Pages` column
shows the found page count and the layout sheet count, for example `1/2` when
one image exists for a two-page layout sheet. The `Canon` column shows `ok`
or the first canon name that has no baseline entry, for example `ashen`.

These are the exact lines for one ready issue and one not-ready issue:

```text
| Issue | Ready | Pages | Canon | First missing | Page images |
| --- | --- | --- | --- | --- | --- |
| issue-01 | yes | 1/1 | ok | none | page-01.jpg |
| issue-02 | no | 1/1 | ok | lettering: lettering/issue-02.md: issue-02 page 1 panel 1: missing lettering entry (script has caption, dialogue) | page-01.jpg |

Pages with art: 2
Pages without art: 0
Panels without a script id: 0

Summary: 1 of 2 issues ready; closest to ready: issue-01 (ready)
```

These are the exact lines for one unknown issue when the canon source cannot
be reached:

```text
| Issue | Ready | Pages | Canon | First missing | Page images |
| --- | --- | --- | --- | --- | --- |
| issue-01 | unknown | 1/1 | ok | canon references: canon source cannot be reached: file:///missing-canon.zip: path does not exist | page-01.jpg |

Pages with art: 1
Pages without art: 0
Panels without a script id: 0

Summary: 0 of 1 issues ready; closest to ready: issue-01 (first unknown is canon references: canon source cannot be reached: file:///missing-canon.zip: path does not exist)
```

Before the summary, three plain lines report the whole book counts: pages with
art, pages without art, and panels without a script id. A planned page has art
when its `pages/<issue>/page-NN.png` or `page-NN.jpg` image exists. These
counts come from the same page plan as `scripts/page_plan_check.py`.

The summary line gives the ready count out of the total and names the issue
closest to ready. Readiness items are checked in a fixed order: script, panel
spec, dialogue budget, page images, pages, print rules, lettering, canon
references, canon and backup. An issue whose first missing item comes later in
that list is closer to ready. A ready issue is closest. Ties go to the lower
issue number.

## Empty state and exit codes

The digest exits 0 when it prints the digest, even when an issue is not ready
or when `pages/`, `script/` or an issue folder is missing or empty. In that
state it prints a plain line for each thing missing, then the counts. The real
repository today has no `pages/` folder and no issue folders under `script/`,
so it prints exactly:

```text
No pages yet.
No script yet.

Pages with art: 0
Pages without art: 0
Panels without a script id: 0
```

When issue scripts exist but `pages/` is missing, the digest prints
`No pages yet.` with the issue table and counts. When `script/` is missing or
has no issue scripts, it prints `No script yet.` with the zero counts. No table
or summary is printed when there are no issue scripts.

It exits 1 with one plain `Error:` line and no table for a real fault:

- Broken page plan:
  `Error: script/issue-01/script.md: page 1 is repeated.`
- Unreadable script file:
  `Error: script/issue-01/script.md: cannot read: permission denied`
- Unsupported file in an issue folder:
  `Error: pages/issue-01/notes.txt: unsupported file in issue folder`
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

Its workflow-level `concurrency:` group is
`ready-digest-${{ github.ref }}-${{ github.sha }}` with
`cancel-in-progress: false`, so two different commits do not share one queue.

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
existing test step runs the ready digest tests. They cover the ready,
not-ready and unknown tables, page counts as found/expected and canon names
carried into the table, the summary counts and closest issue, both page and
script unsupported-file refusals, the empty and missing pages and script
states with exit 0, the broken page plan and unreadable script file refusals,
`--write`, bad arguments, and the workflow shape.

Run the full gate with `python scripts/check_all.py`.
