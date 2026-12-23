# Canon Drift Watch

This audit describes the canon drift watch, its baseline, and what to do when
it reports a change.

## What it watches

`scripts/canon_drift_check.py` watches the pinned source files listed in
`scripts/canon_sources_check.py`. It imports that script. The source list and
the default archive URLs live in one place, the `REPOS` data in
`scripts/canon_sources_check.py`. It reads the same environment overrides:
`VACUAINTERVAL_ARCHIVE_URL` for `KingVacua/VacuaInterval` and
`CANON_ARCHIVE_URL` for `KingVacua/VacuaInterval-Canon`. It uses the same
archive size limits and safe archive checks as `canon_sources_check.py`.

For each pinned path in both repositories, the watch hashes the file content
with sha256 and compares it with `docs/CANON-BASELINE.json`. The baseline is a
sorted JSON object. Each pinned path key is `<repo>/<path>` and its value is
the sha256 hash. The baseline also holds `generated_at` (a UTC date) and
`source_urls` (the two archive URLs used to make it).

A default run reads only. It prints one plain line for each state:

- `Changed: <repo>/<path>` — the pinned file content hash differs from the baseline.
- `Added: <repo>/<path>` — the pinned file is not in the baseline.
- `Removed: <repo>/<path>` — the baseline has a path that is no longer pinned.
- `Missing upstream: <repo>/<path>` — a pinned file is missing from the source archive. This is a real break and exits 1.

A run with no differences prints `No canon drift` and exits 0. Drift lines
exit 0 so the scheduled workflow can open or update the tracking issue. Bad
arguments, bad JSON, wrong baseline field types, missing baseline fields,
unreadable or oversized archives, and bad archive content print one plain
`Error:` line, exit 1, and show no traceback and no local path. Output is
sorted and deterministic under different `PYTHONHASHSEED` values. A normal run
writes no file.

Each repository fetch has a fixed time limit: 120 seconds by default. The
whole run therefore ends well inside the workflow's 10-minute job limit even
when a source never answers or sends bytes slowly. One attempt is made per
repository; there is no unbounded retry loop. A timeout prints one plain
`Error:` line, exits 1, and is not reported as drift: it prints no `Changed`,
`Added`, `Removed` or `Missing upstream` line, so the workflow does not count
a slow or failed fetch as a clean run or as a drift result.

Hostile upstream data is refused. A source file that is empty, larger than
8 MB, or not valid UTF-8 gets a plain `Error:` line and exit 1. An archive
entry that is not a regular file, a symlink, a bad zip archive, an archive
over 64 MB, or an HTTP 200 response that is an HTML error page instead of the
zip file is also refused. None of these cases is treated as no drift or as a
drift result, and `--update` refuses to write the baseline when any of them
happens.

Baseline trouble is refused with one plain `Error:` line, exit 1, no
traceback, and no echo of an untrusted key or local path. This covers a
missing or empty baseline, invalid JSON, a duplicate key, an entry with no
valid hash, and a path key that is absolute, contains `..`, or has characters
outside the pinned path format.

## The scheduled workflow

`.github/workflows/canon-drift.yml` runs every Monday at 09:41 UTC and on
demand with `workflow_dispatch`. It uses the built-in `GITHUB_TOKEN` with
`issues: write` on the `canon-drift` job; workflow-level permissions keep only
`contents: read`, and the job also keeps `contents: read` for checkout. It
needs no new secret. The weekly minute is odd so it does not pile onto other
jobs.

The `concurrency:` group (`canon-drift-${{ github.ref }}-${{ github.sha }}`,
`cancel-in-progress: false`) serializes runs for the same ref and commit, so a
manual run waits for a scheduled run instead of running at the same time. Two
different commits do not share one queue. The issue path is also guarded for a second runner that
reaches it after the first. An issue opened by the watch has a plain
`Canon drift watch managed issue` marker line and a `Last handled:` UTC
timestamp. If a managed issue was handled in the last 15 minutes, a second run
skips the issue path and prints a `Decision: skipped ...` line: a clean second
run does not close the issue, and a drift second run does not edit it. This
covers a queued run that starts right after the first run finishes, because
the job limit is 10 minutes and the skip window is 15 minutes.

On drift it opens one managed issue titled `Canon sources changed upstream`,
or edits the oldest open managed issue if it is older than the skip window,
with the sanitized state lines. On a clean run it closes only open managed
issues older than the skip window. It never closes an issue with the title
that lacks the managed marker, such as one opened by hand. The workflow's
last line is always a `Decision:` line that says what it did: opened, updated,
closed, skipped a recent issue, left an unowned issue open, found no managed
issue to close, or left the issue unchanged because the check failed.
`Missing upstream` still opens or updates the managed issue, then fails the
job.

Issue body paths are sanitized before they are written. Each path is reduced
to plain ASCII letters, digits, `.`, `_`, `/` and `-`, and capped at 500
characters. The body uses a plain indented block, with no backticks, angle
brackets, mentions, HTML or links from the path. The body contains only the
sanitized state lines, the fixed review note, the managed marker and the
`Last handled:` timestamp.

## Refresh the baseline by hand

`python scripts/canon_drift_check.py --update` is the only command that
rewrites `docs/CANON-BASELINE.json`. It reads the current archives, checks
every pinned path, and refuses to write when any pinned path is missing
upstream or any input is bad. When it writes, it writes JSON to a temp file
in `docs/`, flushes it, and renames it over the baseline. On failure the old
baseline stays whole and the temp file is removed. It refuses a symlinked
baseline or a baseline path outside the repo.

To refresh after a reviewed canon change:

1. Run `python scripts/canon_drift_check.py --update`.
2. Check the printed `Updated: docs/CANON-BASELINE.json` line.
3. Review `git diff docs/CANON-BASELINE.json`. Check that the changed hashes
   match the canon change you expect.
4. Run `python scripts/canon_drift_check.py` and confirm `No canon drift`.
5. Commit the baseline change in the same pull request as the review note.

Never edit the baseline by hand. Never run `--update` to hide an unexpected
change.

## What the owner should do when the issue opens

1. Open the issue and read the plain `Changed:`, `Added:`, `Removed:` or
   `Missing upstream:` lines.
2. Review the named files in `KingVacua/VacuaInterval` or
   `KingVacua/VacuaInterval-Canon`. Check the canon change and the changelog.
   A `Missing upstream` line is a break: check whether a file was renamed or
   deleted by mistake.
3. Decide whether the change is accepted. If it is not accepted, fix or
   revert the upstream change first. Do not update the baseline.
4. If the change is accepted, run the refresh steps above, commit the new
   baseline through a reviewed pull request, and let the next clean watch run
   close the issue. You can also close the issue after the clean run.

Tests for the watch live in the test module under `tests/` named
`test_canon_drift_check`. They use local archive fixtures through the same
environment overrides and cover no drift, changed, added, removed, missing
upstream, corrupt and oversized archives, hostile upstream data (large,
empty, non-UTF-8 and HTML 200 responses), bad arguments, bad and hostile
baselines, fetch timeouts and slow fetches, no writes without `--update`,
atomic writes, symlinked baselines, deterministic output, sanitized issue
text, managed issue ownership, clean-run decisions, skipping a second recent
run, and the workflow concurrency and issue action wiring.
