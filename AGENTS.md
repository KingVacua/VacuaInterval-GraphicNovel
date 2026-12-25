# AGENTS.md - KingVacua/VacuaInterval-GraphicNovel

## Process rules

- Work on a branch; never commit to `main`.
- Open a pull request; merge only when every job passed (green). Never merge red.
- Never weaken, skip or remove a check, a rule, a guard or a gate count.
- Leave deploy workflows, other workflows and branch protection alone unless the task names them.
- Leave canon and story files alone; Jermont alone sets LOCKED.
- Add every CI cause or new rule to `plans/knowledge/ci-causes.md` (a Cause section and Prevention rule lines).
- Change a generated file at its source only; the `status` branch holds the status snapshots.
- No bypass, no token in argv, no force-push, no `--no-verify` in CI, no `|| true` on a push.

## Local checks before push

- All checks and tests: `python scripts/check_all.py`.
- Fast repo, canon and role checks: `python scripts/ci_check.py`.
- Docs and workflow name checks: `python scripts/doc_truth_check.py`.
- Wiring and build checks: `python scripts/wiring_check.py`.

## When a job fails

- Read the failing job log and the matching cause in `plans/knowledge/ci-causes.md`.
- Reproduce locally with `python scripts/check_all.py`, fix the cause, never silence the job, then push and wait for every job to pass.

## Required checks on main

- `backup`, `checks`, `network`, `canon-live`, `status`, `audit`.
