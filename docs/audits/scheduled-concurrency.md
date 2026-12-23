# Scheduled Concurrency Audit (K-92)

K-92 is the cause for rule P78 in KingVacua/pre-push-audit. A scheduled
workflow can also run from `workflow_dispatch` or a branch. If its
workflow-level `concurrency.group` is a fixed name with no ref key, a manual
run on a branch and the scheduled run on the default branch share one queue.
GitHub keeps one run waiting behind the other, and a newer pending run can
replace an older pending run. The runs then block or cancel each other even
though they are for different commits.

## Prevention rule

Every workflow with a `schedule:` trigger and a workflow-level `concurrency:`
block must put a ref key in `concurrency.group`, for example
`group: <name>-${{ github.ref }}-${{ github.sha }}`. Keep
`cancel-in-progress` as intended, and do not use one fixed group name for every
run of the workflow.

The fix for the two book workflows changed only their group keys:

- `.github/workflows/canon-drift.yml` uses
  `canon-drift-${{ github.ref }}-${{ github.sha }}`.
- `.github/workflows/ready-digest.yml` uses
  `ready-digest-${{ github.ref }}-${{ github.sha }}`.

Both keep `cancel-in-progress: false`, their schedules and their triggers.
