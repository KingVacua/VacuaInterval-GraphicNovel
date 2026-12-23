# Test Runtime Audit 4: Two-Core Suite Under 700 Seconds

This audit covers B83. The goal was to bring the full book test suite back
under 700 seconds on two cores with the same tests and assertions. No test was
skipped, removed, merged, hidden or weakened. No workflow file changed, the
900 s rule timeout did not change, and the gate stays at 15 checks with
`OK: all 15 checks passed`.

## Before and after

Both runs used the same command on two pinned cores:

`taskset -c 0,1 python3 -B -m unittest discover -s tests -v --durations=30`

| Run | Unittest time | Shell elapsed |
| --- | --- | --- |
| Before | 731.963 s | 733 s |
| After | 625.674 s | 626 s |

The test method count stayed the same at 705. Both runs ended with `OK`.

## Hot spots found

- Repeated interpreter starts: the art/lettering, issue status and ready
  digest tests started a new Python process for every small CLI check. The
  slowest cases ran dozens of short processes per test.
- Repeated full pack runs: the publish hardening tests ran a full
  `publish_pack.py` or `publish_check.py` for each test even when the test
  only needed one good pack folder as its starting point.
- Blocking temp-file sync: writer helpers called `os.fsync` on every small
  temp file. On a busy two-core machine this added large, uneven waits to the
  many fixture builds, publish runs and rehearsals in the suite.

## What changed

- The art/lettering, issue status and ready digest test helpers now run the
  real tool entry point in-process with the same arguments, current folder,
  environment, captured stdout/stderr and exit code. Each call still checks
  the same output, error lines and exit codes.
- The publish hardening tests share one good pack run and one clean publish
  check run per class. Tests that need a ready packed folder copy
  that workspace instead of repeating the whole pack. The tests still assert
  the same folder contents, lines and cleanup.
- Writer helpers now use `os.fdatasync` instead of `os.fsync` for the temp
  file before the atomic replace where the platform provides it. The shared
  `scripts/panel_spec.py` import path swaps `os.fsync` to `os.fdatasync`, and
  `scripts/issue_ready.py` and `scripts/build_preview.py` call `os.fdatasync`
  directly. The test that forces an `fsync` failure still patches `os.fsync`
  and passes. Atomic replace, temp cleanup, old-folder restore and every error
  line are unchanged.

## Checks

- Every existing unittest method and assertion is kept.
- `scripts/ci_check.py` passes.
- `scripts/doc_truth_check.py` passes.
- The full gate still prints `OK: all 15 checks passed`.
