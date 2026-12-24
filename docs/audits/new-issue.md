# New issue audit

## What changed

`scripts/new_issue.py` now starts one issue with a safe issue name such as
`issue-02`. It creates two files through `scripts/safe_write.py` only:

- `script/<issue>/script.md` with empty sections: `## Logline`, `## Pages`,
  `## Panel beats`, `## Lettering notes`, `## Continuity`.
- `lettering/<issue>.md` with the `# Lettering: <issue>` title and a commented
  example row that the lettering check ignores until pages and panels exist.

It prints one line for each file written and one final line. It never creates
or changes page images and never overwrites existing files.

## What it refuses

- A name that is not `issue-` plus digits: `Error: issue name must look like issue-01`
- A name with `..`, a path separator or a null byte:
  `Error: issue name must look like issue-01`
- An issue folder that already exists, including a file or symlink:
  `Error: script/issue-01 already exists; refusing to overwrite`
- An existing lettering file or symlink:
  `Error: lettering/issue-01.md already exists; refusing to overwrite`
- A write fault from the shared helper: one `Error:` line naming the file,
  with any new folder or first file removed.

The status page in `docs/STATUS.md` names the `issue-01` command in its next
steps.

## Example run

```text
$ python scripts/new_issue.py issue-02
Created script/issue-02/script.md
Created lettering/issue-02.md
NEW ISSUE: issue-02 ready: 2 files written
```
