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

## The scheduled workflow

`.github/workflows/canon-drift.yml` runs every Monday at 09:41 UTC and on
demand with `workflow_dispatch`. It uses the built-in `GITHUB_TOKEN` with
`issues: write` on the `canon-drift` job; workflow-level permissions keep only
`contents: read`, and the job also keeps `contents: read` for checkout. It
needs no new secret. The weekly minute is odd so it does not pile onto other
jobs.

On drift it opens one issue titled `Canon sources changed upstream`, or edits
that issue if it is already open, with the plain state lines. On a clean run
it closes any open issue with that title. `Missing upstream` still opens or
updates the issue, then fails the job.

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
upstream, corrupt and oversized archives, bad arguments, bad baseline JSON,
no writes without `--update`, atomic writes, symlinked baselines and
deterministic output.
