---
id: D-012
title: Keep the GDS diagnostics step from failing the job
status: accepted
date: 2026-12-18
commits: [a40ea5e]
sources: []
metric: in the next GDS run after this record, the status of the step "Print timing and congestion summary" and the gds job conclusion, read with `gh run view <id> -R harkiret01/loom-protocol-emulator`
baseline: run 50216780292 (commit a2c7945) - job "X gds", steps "X Build GDS" then "✓ Print timing and congestion summary"; run conclusion failure (`gh run view 50216780292 -R harkiret01/loom-protocol-emulator`, 2026-12-18)
predicted: the diagnostics step shows ✓ and the job conclusion is the Build GDS step's result (X when Build GDS fails, ✓ only when it succeeds). Written after run 50216780292 (back-filled evidence); the prediction concerns the next run
falsified_if: the job reports success while Build GDS failed, or the diagnostics step fails the job (shows X while Build GDS succeeded)
---
## Context
D-009 (de55b9d) made two changes. Its `loom/model.py` half (`Loom.hw_reset()`) is refuted (D-009
Outcome, 2026-12-18) and is replaced by D-011. Its other half,
`exit 0   # diagnostics only: never fail the job` as the last line of the step "Print timing and
congestion summary" in `.github/workflows/gds.yaml` (line 34 on 4e3c212), is still in the design and
had no record saying why it is kept (decision-auditor REJECT on 4e3c212, major). The line was added
in de55b9d (`git log -S'exit 0   # diagnostics only' --format=%h -- .github/workflows/gds.yaml`
gives de55b9d only) and has not changed since.

Before de55b9d the step ended with `[ -n "$f" ] && grep -E '...' "$f"`, whose non-zero status (no
`metrics.csv`, or no matching line) was the step's exit status; the step has `if: always()` and
`set +e` and no `continue-on-error`, so in that case it failed the job (D-009 `baseline`,
`git show de55b9d^:.github/workflows/gds.yaml`).

Evidence, written after the run (back-filled): in run 50216780292 the job shows "X Build GDS" then
"✓ Print timing and congestion summary" (`gh run view 50216780292 -R harkiret01/loom-protocol-emulator`),
and the job and run are still X. So the diagnostics ran after a failed build, printed, and did not
mask the build's failure. In that run the build's only error is
"##[error]Process completed with exit code 1." in the Build GDS step
(`grep -n "Process completed with exit code" /tmp/run_50216780292.log`, log saved with
`gh run view 50216780292 -R harkiret01/loom-protocol-emulator --log`, line 40218).

Correction 2026-12-18 (decision-auditor on a40ea5e): "the build's only error is
'##[error]Process completed with exit code 1.'" above is wrong. The Build GDS step also logs
LibreLane's errors before it: line 40209 "ERROR    The following error was encountered while
running the flow: One or more deferred errors were encountered: Setup violations found in the
following corners: * nom_slow_1p08V_125C" (lines 40209-40215), line 40216 "ERROR    LibreLane will
now quit.", and line 40217 "ERROR    - harden failed"; line 40218 is the step's exit-code line
(`grep -n "ERROR\|##\[error\]" /tmp/run_50216780292.log`). As in the D-004..D-008 Outcomes, the
error is LibreLane's deferred setup violation in nom_slow_1p08V_125C; the exit code 1 follows from
it.

Limit of that evidence: in run 50216780292 the step found `metrics.csv` and the final grep matched
(the step prints `timing__setup__ws__corner:nom_slow_1p08V_125C,-3.4311310319667636` and the
route lines, `/tmp/run_50216780292.log` lines 41195-41219), so the grep's own status was 0 and the
step would have shown ✓ without `exit 0` too. The run does not exercise the case `exit 0` exists
for (no metrics file, or no matching line). Also, a step's success never turns a job whose earlier
step failed into a success in GitHub Actions, so the first half of `falsified_if` tests the
workflow as a whole rather than `exit 0` itself.

## Decision
Keep `exit 0   # diagnostics only: never fail the job` at the end of the diagnostics step in
`.github/workflows/gds.yaml`, as added in de55b9d. No file change: this record gives the reason for
a line already in the design. The diagnostics step only prints reports for reading (the start/end
list, `summary.rpt`, `metrics.csv` keys); whether the design passes is decided by the Build GDS
step and the later jobs, not by whether these greps find something.

## Alternatives rejected
None recorded in de55b9d. The alternative this record weighs is removing `exit 0`; per the
pre-de55b9d step above, a missing `metrics.csv` or a grep with no matching key would then fail the
step, and with it the job, even when Build GDS succeeded.

## Outcome

## Audit
2026-12-18 decision-auditor REJECT on a40ea5e (format only: gate not run on the caller's instruction; no blocker or major in the log) with minors (a) D-012 Context said the build's only error was "Process completed with exit code 1." while the log also has LibreLane ERROR lines 40209-40217 (dated correction in D-012 Context), (b) D-009 Outcome said D-011 "supersedes" its model half with no `supersedes:` field in any record (dated correction in D-009 Outcome: D-011 replaces the model half's behaviour).
2026-12-18 decision-auditor APPROVE on a40ea5e after running the gate itself (all checks pass, rtl_compare 664/664, chip 17/17, coverage 84/84); minors (a), (b) non-blocking, corrected in this follow-up.
