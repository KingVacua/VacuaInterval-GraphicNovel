# CI Failure Causes and Prevention Rules

This page records causes found while adding the check audit
(`tests/test_check_audit.py`). Each cause has a prevention rule so the same
gap does not come back.

## 2026-12-27 - report checks passed on missing or broken input (K-145) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: report checks passed on missing or broken input.

Cause (K-145): `scripts/readiness.py` printed an unknown line and exited 0 when the Canon `roles.json` was missing or not valid JSON. `scripts/book_summary.py` printed zeros and exited 0 when the `script/` folder was missing or an issue folder held files but no script file. `scripts/build_preview.py` printed `OK: no issues to preview` for a missing `script/` folder. `scripts/canon_ref_check.py` passed when the `script/` folder was missing.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-145): a check must exit 1 with a plain `Error:` line that names add one break to `tests/test_check_audit.py` for each check

Status: closed.

## 2026-12-27 - reporting check could not fail on a broken rule (K-146) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: reporting check could not fail on a broken rule.

Cause (K-146): `scripts/book_summary.py` never failed on any input, so `scripts/check_all.py` could report `PASS book summary` for a script whose `Page count` line disagreed with its pages.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-146): every check in `scripts/check_all.py` must have at least one keep the check table in `docs/CROSS-CHECK.md` in step with

Status: closed.

## 2026-12-27 - panel art check proved only that a file existed (K-147) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: panel art check proved only that a file existed.

Cause (K-147): `scripts/art_check.py` passed any file with a panel image name, even a text placeholder or a 1x1 pixel image. Tests and the audit fixture used 1x1 PNG bytes, so they could not show that an image was a real PNG or JPEG at the size the page layout needs. The layout sheet also held its page numbers only inside CSS text, so a panel spec could drift from it.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-147): a stage image must be a valid PNG or JPEG, at least the set read the page layout values from one place art test fixtures must be real PNG or JPEG images at the a helper script under `scripts/` that is not a check must

Status: closed.

## 2026-12-27 - some checks had no direct proof they fail on their own break (K-148) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: some checks had no direct proof they fail on their own break.

Cause (K-148): `tests/test_check_audit.py` broke each check through `scripts/check_all.py`, but some check test files proved only the passing path. `scripts/book_summary.py` had no direct test for a bad `Page count` line. `scripts/build_preview.py` had no direct test for a `build` path that is not a folder. `scripts/readiness.py` had no direct test for a bad Canon `roles.json`. `scripts/doc_truth_check.py` had no direct test for a broken Markdown link or stale check table. The proposal doc test did not show a wrong status failing in a temp copy. The `tests` check had no small direct test that a failing test file makes it fail.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-148): every check in `scripts/check_all.py` must have a direct keep the direct failure tests fast. Use small fixtures or a keep the check audit (`tests/test_check_audit.py`). It proves when a check gains a new rule, add or extend a direct

Status: closed.

## 2026-12-27 - checks trusted hostile inputs and skipped broken files (K-149) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: checks trusted hostile inputs and skipped broken files.

Cause (K-149): The readiness and canon checks followed symlinks outside the repo, accepted empty or invalid UTF-8 files as empty text, read oversized archives into memory, and accepted duplicate or wrong-type JSON fields. A broken issue file could stop checks on other issues, and bad flags printed usage dumps. The shared helpers in `scripts/panel_spec.py` already refused some of these, but the five readiness and canon checks did not apply them to every input.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-149): reuse `scripts/panel_spec.py` safe reads and path helpers, a check must refuse missing, empty, unreadable, invalid validate JSON with duplicate-key detection, known fields, validate archives before use: entry count, per-entry and every hardened check must give byte-identical sorted canon and story text are owned by Jermont, who alone sets

Status: closed.

## 2026-12-27 - check runner trusted rule output and inputs (K-150) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: check runner trusted rule output and inputs.

Cause (K-150): `scripts/check_all.py` passed through child tracebacks and garbage, had no per-rule timeout, and copied the repo without handling unreadable files. `scripts/ci_check.py`, `scripts/doc_truth_check.py`, `scripts/issue_script_check.py` and `scripts/roles_check.py` could crash or turn bad arguments, symlinked paths, oversized files, invalid UTF-8, bad JSON or broken rule scripts into tracebacks, usage dumps or silent passes. `scripts/doc_truth_check.py` ran documented commands without validating the script first and without stopping bytecode writes.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-150): a rule that crashes, times out, prints garbage or exits validate every input path for traversal, symlinks, missing run checks on a temp copy with `PYTHONDONTWRITEBYTECODE=1`

Status: closed.

## 2026-12-27 - stale-run concurrency group keyed on the commit id cancelled nothing (K-151) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: stale-run concurrency group keyed on the commit id cancelled nothing.

Cause (K-151): `ci.yml`, `pre-push-audit.yml` and `book-backup.yml` set `group: ${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}` with `cancel-in-progress: true`. Each new commit made a new group, so an old run for the same branch kept running after a new push and kept burning minutes. No test failed: P74 requires the commit id only when `cancel-in-progress` is true, and the old shape passed both P13 and P74.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-151): cancel stale pull request runs with keep every job, step and required check unchanged when a

Status: closed.

## 2026-12-27 - checks job asked for contents write only to seed LFS objects (K-152) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: checks job asked for contents write only to seed LFS objects.

Cause (K-152): `ci.yml` gave the `checks` job `contents: write` and pushed panel art to LFS storage from the `c0-panels` branch on every run. All 48 panel objects were already in LFS storage, so the write scope was not needed. The workflow checker failed with P73 and P79: the job granted `contents: write` but its steps only read repository content.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-152): materialize LFS files with a read-only `git lfs pull` upload new LFS objects when the branch is pushed with

Status: closed.

## 2026-12-27 - status workflow pushed straight to protected main (K-153) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: status workflow pushed straight to protected main.

Cause (K-153): The `.github/workflows/status.yml` workflow committed `docs/STATUS.md` and `docs/layout-sample.html` on `main` and ran `git push` with no branch. `main` is protected, so a push with the built-in token is refused, and process rule P88 in `KingVacua/pre-push-audit` reports the workflow as a direct writer to a protected branch.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-153): a push-triggered or manual writer commits to a short-lived keep the workflow triggers, timeout and written payload the run the process guard from `KingVacua/pre-push-audit` after a

Status: closed.

## 2026-12-27 - panel art list could drift from the art folder (K-154) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: panel art list could drift from the art folder.

Cause (K-154): `docs/art-review/missing-panels.md` started as a hand-ticked fill-in list. Art arrives from outside the repo, so a hand-ticked Status column goes stale and no check notices. A wrong-size or wrong-format image would also look present if the list only checked that a file name existed.

Evidence: Recorded in the repository old hardening table in plans/knowledge/ci-causes.md; see the checks and tests named in Prevention.

Fixed by: The checks, tests and generated lists named in Prevention now guard this cause in the repository.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-154): generate the panel art list from the scripts and the art keep a `--check` mode that rebuilds the list in memory and add a direct test for each status and for stale-list failure,

Status: closed.

## 2026-12-27 - partial art failed the art and review checks (K-155) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: the first drawn panels of issue-02 failed the panel art and review checks.

Cause (K-155): `scripts/art_check.py`, `scripts/body_check.py`, `scripts/cinematic_check.py` and `scripts/build_reader.py` treated an issue as complete as soon as any image existed. The first three drawn panels made the gate demand all 40 issue-02 images and a pass result for every panel.

Evidence: `python scripts/art_check.py` reported 37 missing images as problems, `body_check.py` and `cinematic_check.py` failed every unreviewed panel once art started, and `build_reader.py` refused the missing issue-02 page 1 panel 4 image.

Fixed by: The checks now follow each drawn panel. Each drawn panel must pass its art and body review with a reviewer and date. An undrawn panel stays draft, with an unset review result allowed. The art, body, cinematic and reader test files cover the partial issue case and the drawn panel that still fails when unset.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-155): gate review results on the panel image on disk, not on whether the issue has any art; keep a missing image as an error for a reviewed panel in the art, body, cinematic and reader checks, and add tests for a partly drawn issue and an unreviewed drawn panel.

Status: closed.

## 2026-12-28 - rehearsal compared the planner's exact success sentence (K-156) - VacuaInterval-GraphicNovel

Seen: 2026-12-28

Symptom: a wording change in the page plan check success line could fail the empty-repo rehearsal.

Cause (K-156): `scripts/book_rehearsal.py` `run_empty_repo_break` compared the planner stdout with the exact sentence `ok (0 pages, 0 panels checked)`. Any change to the human wording, spacing or page count word made the rehearsal fail even when the planner reported the right counts. A check must test a rule or a marker, never exact content text.

Evidence: `scripts/book_rehearsal.py` compared `plan_line == "ok (0 pages, 0 panels checked)"`; `run_step_page_plan` matched the success line by its prefix and suffix.

Fixed by: `scripts/page_plan_check.py` now prints a stable machine-readable marker line `PAGE_PLAN pages=<n> panels=<n>` after the human line on success. The rehearsal reads the planner exit code and the counts from that marker line, so changed human wording passes and wrong counts fail. `run_step_page_plan` also requires the marker. The book rehearsal tests cover changed wording with the same counts and wrong counts; the page plan check tests cover the marker output.

Did not work: No separate failed attempt was recorded; the new checks and tests in Prevention closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-156): decide from the exit code and a tagged marker line with parsed counts, never the human sentence; add tests for changed wording and wrong counts.

Status: closed.

## 2026-12-28 - new panel intake left the art drift report stale (K-157) - VacuaInterval-GraphicNovel

Seen: 2026-12-28

Symptom: after `scripts/art_intake.py` landed new issue-02 panels, the panel art gate failed because the committed art reports were stale, even though the intake check passed.

Cause (K-157): `scripts/art_intake.py` rebuilds the draw queue, review records and pose records, but it does not rebuild the committed art drift report or the missing-panels report. Its `--check` validates image size, records and queue only. The panel art gate also runs `scripts/art_drift.py --check` and checks `docs/art-review/missing-panels.md`, which compare the new drawn panel count with those committed reports.

Evidence: `python scripts/art_intake.py --check` printed `OK: art intake check passed: 64 drawn panels, 0 problems` while the gate failed with `docs/art-review/art-drift.json is out of date; run python scripts/art_drift.py --write` and `docs/art-review/missing-panels.md is out of date; run python scripts/art_review.py --write`.

Fixed by: run `scripts/art_drift.py --write` and `scripts/art_review.py --write` after the intake lands the panels, then run the panel art gate. Both reports record the new panels and stay in step with disk. Check each drawn image against its declared shot and angle before landing; neither intake nor drift can see that a picture shows the wrong framing.

Did not work: No separate failed attempt was recorded; rebuilding the drift report closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-157): after landing drawn panels with intake, rebuild the art drift report and the missing-panels report before opening the PR; do not treat the intake check line alone as the panel art gate; compare every image with its declared shot and angle before landing because the checks read records, not picture content.

Status: closed.

## 2026-12-29 - panel records did not assert the fault facts the briefs claimed (K-158) - VacuaInterval-GraphicNovel

Seen: 2026-12-29

Symptom: drawn panels showed faults the written records did not catch: grey hair on Vharia where the character rule says dark hair, dusk light where the brief says deep night, blood that reads as a small dark mark, an iron well lid that reads as radial bars instead of a horn shape, arms and hands that drift from the recorded pose, a padded strap that reads as a flat band, and faces that read older than the stated age.

Cause (K-158): the sidecar record had no checkable field for those facts. `proportions_notes`, `anatomy_notes` and `camera_notes` were free text, the pose record only held `figures[].hands`, and nothing compared a fact claimed in the scene brief with a field that asserted it. A record could pass intake, review and drift while never stating the hair colour, the time of day, the blood amount, the lid pattern, the hand pose, the strap padding or the stated age that the brief claimed.

Evidence: `scripts/art_intake.py --check` and `scripts/art_drift.py --check` passed on all 124 drawn panels, yet the new scan flags panels where the brief claims a fault fact and no checkable field asserts it.

Fixed by: added `scripts/art_record_fault_scan.py` with a fixed checkable field for each of the seven fault types (`fault_checks.<type>` or the matching record field), a report at `docs/art-review/art-fault-scan.json` and `.md`, a `--check` mode and tests for each fault type, a good record and an unreadable record. The `--check` mode runs in the `panel art` gate of `scripts/check_all.py`; the gate stays at 15 checks.

Did not work: No separate failed attempt was recorded; the new scan closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-158): give every fault fact the brief can claim a checkable record field, assert hair colour, time of day, blood amount, lid pattern, hand pose, strap padding and stated age when the brief claims them, and run the art record fault scan before landing panels; read the report because the check never fails on picture content and a missing field is a reported flag, not a check failure.

Status: closed.

## 2026-12-29 - pose and age rules read fields that never carried the fact (K-159) - VacuaInterval-GraphicNovel

Seen: 2026-12-29

Symptom: the art record fault scan reported 0 flags for arm_hand_pose and 0 for age, yet issue-03 p33 had a hand open palm up while rain fell and issue-03 p38 showed Vharia older than her forties. The two rules matched nothing, and the scan output had no way to turn flags into repair work.

Cause (K-159): the arm_hand_pose rule accepted any non-empty `figures[].hands` value, so a pose record that said `hand open` passed even when `anatomy_notes` said `hand open palm up`. The age rule looked for an age claim in the scene brief only, but the age claim lived in the review record's `camera_notes` (`in her forties`), which was not an assertion field. The scan report also had no repair queue, so each fault still had to be sorted by hand.

Evidence: issue-03 p33 and p38 produced no scan flag before the fix; after the fix p33 is flagged for arm_hand_pose and p38 is flagged for age, with fixture tests for both mismatches.

Fixed by: the arm_hand_pose rule now reads the pose record `figures[].hands` and requires it to assert every hand detail claimed in the brief and in `anatomy_notes`. The age rule now also reads age claims from the record prose (`camera_notes`, `proportions_notes`, `anatomy_notes`) and still requires the asserted age in `proportions_notes` or `anatomy_notes` or in `fault_checks.age`. Added `scripts/art_repair_queue.py` to write `docs/art-review/art-repair-queue.json` and `docs/art-review/art-repair-queue.md` grouped by fault, with a `--check` mode in the `panel art` gate (gate stays at 15), tests, and docs.

Did not work: No separate failed attempt was recorded; the fixture tests and refreshed scan reports closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-159): make a fault rule read the field that actually carries the fact, not just any non-empty field, and check the rule with a mismatch fixture before trusting a zero count. After the scan changes, rebuild the scan report and the repair queue and run both `--check` modes so the queue stays current with the scan.

Status: closed.

## 2026-12-29 - light and lid rules compared against the wrong source (K-160) - VacuaInterval-GraphicNovel

Seen: 2026-12-29

Symptom: the art record fault scan flagged 56 panels for light and 5 for lid_pattern. Most light flags came from time words in the brief weather that were never required by the scene's stated light, and the lid rule flagged a box lid and a well with no stated pattern while demanding the horn shape for every mention of `lid`.

Cause (K-160): the light rule searched every field of the scene brief for time-of-day words and checked only `camera_notes`, so a record that stated the scene's light in `location`, `staging` or the stated `vibes.light` field was still flagged. The lid rule triggered on any occurrence of `lid` and did not separate a stated pattern from a lid mention. The scan report also had no page that turned the flags into a yes/no decision for Jermont.

Evidence: before the fix light flagged 56 panels (issue-01 36, issue-02 20, issue-03 0) and lid_pattern flagged 5; after the fix light flags 4 true disagreements (issue-02 p10, p23, p27; issue-03 p01) and lid_pattern flags 3 missing patterns (issue-02 p18; issue-03 p26, p32). The scan tests include a true mismatch and a matching pair for both rules.

Fixed by: the light rule now reads the one stated light field per scene, `vibes.light`, and flags a record only when the record states a conflicting light source or time of day. The lid rule now reads the one stated iron well lid pattern per scene and compares each record field for the horn shape and against radial bars. Added `docs/art-review/art-decisions.md`, generated by `scripts/art_repair_queue.py` from the repair queue, with one plain row per flagged panel ordered by issue and panel and the cost of each choice; `--check` fails when the page is stale against the queue, in the `panel art` gate (gate stays at 15), with tests.

Did not work: No separate failed attempt was recorded; the fixtures and refreshed reports closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-160): compare a panel record against one stated source per scene (the scene brief light field for light, the stated lid pattern for lid_pattern), do not collect claim words from every brief field, and add a true mismatch fixture and a matching pair before trusting the counts. Rebuild the scan and the repair queue after a rule change so the decision page stays current.

Status: closed.

## 2026-12-29 - new records checked only after the fact and answers had no place (K-161) - VacuaInterval-GraphicNovel

Seen: 2026-12-29

Symptom: the art record fault scan ran only after a panel image and its records were already written, so a new record could land with one of the seven fault gaps and be caught late. Jermont's 35 decision rows also had no file where one answer could cover a whole issue and fault group, and no report showing which rows were answered or the work each choice added up to per issue.

Cause (K-161): panel landing in `scripts/art_intake.py` checked only record completeness, image size and the draw queue. It did not call the fault scan rules before writing. The decisions page had one row per panel and no input format for group answers, and no check tied answers back to the repair queue.

Evidence: `scripts/art_intake.py` now calls the shared `record_fault_issues` check in `scripts/art_record_fault_scan.py` before it stages any file. A record whose `camera_notes` states a flashlight against the scene brief stated `one work lamp` is refused with the field and stated value named, while a record with the stated light passes. `docs/art-review/art-decisions-answers.json` is read by `scripts/art_decisions_report.py`, which reports 35 open rows now and fails `--check` when an answer names an issue, panel or fault not in the queue.

Fixed by: added the shared per-record check in `scripts/art_record_fault_scan.py`, reused it from both the report scan and `scripts/art_intake.py` so there is no second copy of the rules. Added `docs/art-review/art-decisions-answers.json` as an empty answers list and `scripts/art_decisions_report.py` to print answered rows, open rows and work counts per issue for each choice, with a read-only `--check` in the `panel art` gate of `scripts/check_all.py` (gate stays at 15), tests, and docs. No art or records were changed.

Did not work: No separate failed attempt was recorded; the intake refusal test, matching clean-record test and answers report tests closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-161): run the same scan rule function before a record is written, not only in the after-the-fact report, and refuse with the field and the scene brief stated value. Keep answers in a plain issue and fault group format checked against the queue, and report answered, open and per-issue work counts without applying any answer.

Status: closed.

## 2026-12-29 - records never compared a character against their canon sheet (K-162) - VacuaInterval-GraphicNovel

Seen: 2026-12-29

Symptom: the art record fault scan compared each panel record only with its scene brief. It never compared a named character's stated age, hair, build or fixed marks with the canon character sheet, so drift such as Nephra reading older than 36, Vharia reading about 65 or younger than her forties, and Vacua shown with short dark hair instead of a shaved head stayed out of the report.

Cause (K-162): the scan had one rule per scene fact type and no source for character identity across panels. The canon sheets in `canon/CHR-001.md` to `canon/CHR-005.md` state the character facts, but no check read them against `docs/art-review/issue-NN.json`.

Evidence: `scripts/art_character_check.py` reads the sheets and panels for issue-01 to issue-03. It reports 16 flagged rows: 11 Vacua hair rows in issue-03, 2 Nephra age rows in issue-01, and 3 Vharia age rows in issue-01. Fields the panel does not state are reported as unstated, not flagged. `scripts/art_character_check.py --check` fails when the two report files are stale.

Fixed by: added `scripts/art_character_check.py` to write `docs/art-review/art-character-check.json` and `docs/art-review/art-character-check.md`, grouped by character with issue, panel, field, sheet value and panel value, read-only and using the shared safe writer. Added a test fixture with a matching panel, an age mismatch panel and an age-unstated panel, with the unstated panel kept out of the flagged list. Wired `--check` into the `panel art` gate of `scripts/check_all.py` (gate stays at 15), plus wiring lists, template fixtures, docs and tests. No art, record or canon was changed.

Did not work: No separate failed attempt was recorded; the fixture tests and refreshed report closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-162): compare a named character in a panel record against one canon sheet, treat the sheet as the only source, flag only stated or implied disagreement, and report silence as unstated. Add a matching panel, a mismatching panel and an unstated panel to the tests, then rebuild the report with `--write` and run `--check`.

Status: closed.

## 2026-12-29 - scene and character art decisions lived on two pages (K-163) - VacuaInterval-GraphicNovel

Seen: 2026-12-29

Symptom: the 35 scene fault rows were on `docs/art-review/art-decisions.md`, but the 16 character fact rows were only in `docs/art-review/art-character-check.md`. Jermont had to answer on two pages. The answers file and `scripts/art_decisions_report.py` only knew issue and fault rows, so character rows had no choice, no group answer and no open-row report.

Cause (K-163): the decisions page was built from the repair queue alone, and the answer schema had one row shape. The character check wrote a separate report with no link to the page or the answers. A guard that checked the queue and page without the character report could also miss a stale character check or an answer that named a removed character row.

Evidence: `scripts/art_repair_queue.py --write` now writes the repair queue, the character check report and the single `docs/art-review/art-decisions.md`. The page has 35 scene fault rows first and 16 character fact rows after, each with the plain question, the brief or sheet value, the panel value and the cost of each choice. `scripts/art_decisions_report.py` prints 51 open rows grouped by issue and accepts character and field answers; one `character: Vacua`, `field: hair` answer covers all 11 Vacua hair rows. `scripts/art_repair_queue.py --check` fails when the queue, character check or page is stale, or when an answer names a missing row; a character answer with field `eyes` is refused.

Fixed by: added shared row building and answer checking for scene and character rows in `scripts/art_decisions_report.py`, with a row `kind` of `scene_fault` or `character_fact`, the same `correct_record` or `redraw` choice, and character plus field group matching. Updated `scripts/art_repair_queue.py` to build one page from both sources and one stale guard that checks the queue, character report, page and answers. Added tests for a character group answer, a bad character field, a removed character row, a stale page and a stale character check. Kept the `panel art` gate at 15 checks with no check removed or weakened. No art, record or canon was changed.

Did not work: No separate failed attempt was recorded; the fixture tests and refreshed page closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-163): keep all art decision rows on one generated page from the queue and character check, and check the page, both sources and the answers in one guard against the current records. Accept both scene and character row shapes in the answer schema, test a whole-group character answer and a bad field, and rebuild with `--write` before `--check`.

Status: closed.

## 2026-12-31 - answering art decision rows needed hand-written JSON (K-164) - VacuaInterval-GraphicNovel

Seen: 2026-12-31

Symptom: the 51 art decision rows in `docs/art-review/art-decisions.md` had to be answered by hand in `docs/art-review/art-decisions-answers.json` with issue and fault, or character and field, plus choice and panels. A short reply in a text message had no stable handle to a row, and list order gave no number that stayed with the row across rebuilds.

Cause (K-164): the answers file had no short stable key per row. Row identity came from issue, panel, fault or character and field, and nothing stored a stable number across rebuilds. A reply like "12 redraw" had no checked-in map to one row.

Evidence: `scripts/art_answer_sheet.py --write` builds `docs/art-review/art-decisions-numbered.md` with 51 numbered rows: 35 scene fault rows and 16 character fact rows. The number for each row is stored in `docs/art-review/art-decision-numbers.json`. `--from-answers` reads lines like `12 redraw`, `13 correct_record` and `14 skip` and writes the normal answers JSON. It refuses an unknown number, a retired number, a duplicate number and a bad choice, and names the line number. `--check` fails when the numbered sheet is stale, a live row has no number, or an answer number is not live.

Fixed by: added `scripts/art_answer_sheet.py` with `--write`, `--from-answers FILE [--replace]` and `--check`, and the checked-in number map in `docs/art-review/art-decision-numbers.json`. A row that disappears retires its number and a new row takes the next unused number. Added tests for a full round trip through `scripts/art_decisions_report.py`, a retired number, a duplicate number, a bad choice, an overwritten answer and a stale sheet. Wired `--check` into the `panel art` gate of `scripts/check_all.py` as another command under the same gate entry (gate stays at 15 checks), plus wiring lists, template fixtures, docs and tests. No art, record or canon was changed. No row was marked answered and no default choice was chosen.

Did not work: No separate failed attempt was recorded; the fixture round-trip tests closed the gap.

Guard: manual - no current P rule covers this repository-specific cause; the tests or checks named in Prevention guard it.

Prevention (K-164): give every decision row a checked-in stable number and retire the number when the row disappears. Accept short numbered text lines and write the normal answers JSON, refusing unknown, retired and duplicate numbers and bad choices with the line number. Check the numbered sheet, live numbers and answer numbers against the rows in one guard, test a full round trip through the report plus all refusals, and rebuild with `--write` before `--check`.

Status: closed.
