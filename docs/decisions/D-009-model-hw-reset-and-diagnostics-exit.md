---
id: D-009
title: Model hw_reset() for mid-run resets; GDS diagnostics step cannot fail the job
status: refuted
date: 2026-12-08
commits: [de55b9d]
sources: []
metric: tb/test_rtl.py::test_reset_mid_run_reloads_fetch_rtl (added in de55b9d, mid-run reset compared with the model) passing against the model and the RTL; GDS job result not changed by the diagnostics step
baseline: before de55b9d - reset applied only at time 0 in tb, no model call for a mid-run reset; the diagnostics step in .github/workflows/gds.yaml ended with `[ -n "$f" ] && grep ...`, whose non-zero status (no metrics file or no match) was the step's exit status, so the step, which has no continue-on-error, failed the job in that case (`git show de55b9d^:.github/workflows/gds.yaml`)
predicted: a mid-run rst_n pulse matches between model and RTL every cycle; the diagnostics step exits 0 whatever its greps find (de55b9d stated these as facts, no number)
falsified_if: a mid-run reset test fails in tb/compare.py, or a GDS job fails in the diagnostics step (written when back-filled; de55b9d stated none)
---
## Context
Back-filled 2026-12-17; only the direction stated in the original commit message predates the measurement.

From the de55b9d message: review of 62a9664 found that nothing exercised the `instr_r` reset load;
tb applied reset only at time 0. de55b9d added a stimulus bit that holds rst_n low for a clock,
with the model getting `hw_reset()`. The message also says "gds.yaml: the diagnostics step can no
longer fail the job". D-003 lists de55b9d for its tests; this record covers the two guarded files
de55b9d touched that D-003 does not describe.

## Decision
- `loom/model.py`: new `Loom.hw_reset()` ("rst_n low for a clock: every register to its reset
  value; instruction memory is kept"): SMs, IRQ state, `pin_out` and `pin_oe` to reset values,
  `level` re-resolved, imem kept. It models rst_n for the mid-run reset tests.
- `.github/workflows/gds.yaml`: `exit 0   # diagnostics only: never fail the job` at the end of the
  diagnostics step, so the step cannot fail the job.
Source: `git show de55b9d -- loom/model.py .github/workflows/gds.yaml`.

## Alternatives rejected
None recorded in de55b9d.

## Outcome
Status: stays `accepted` permanently. `predicted` and `falsified_if` were written on 2026-12-17,
after de55b9d and its tests existed, so the record cannot pass decision-auditor check 5
(predictions made first) and cannot become `verified`.

Correction 2026-12-17: the `baseline` field was cut off after "was the step's"; completed to
"... was the step's exit status, so the step, which has no continue-on-error, failed the job in
that case". Source: `git show de55b9d^:.github/workflows/gds.yaml` (the step runs with `set +e`
and `if: always()`, and its last command is that `[ -n "$f" ] && grep ...` line).

2026-12-18 (verification-auditor REJECT on cc651ec, blocker): `falsified_if` ("a mid-run reset test
fails in tb/compare.py") is met. The auditor's tests, commit a33353e on branch
`audit/fetch-cc651ec`, cherry-picked to main as 9819f91 (`git diff a33353e 9819f91 --
tb/test_audit_fetch.py test/test_audit.py` is empty), include
`tb/test_audit_fetch.py::test_audit_config_reset_values_rtl[mid_run_reset]`: configure SM 0, pulse
rst_n, enable SM 0 again without rewriting its configuration; `set pins, 1` then drives pin 16 in
the model and no pin in the RTL. Measured on 9819f91 (an exported copy of HEAD, working tree not
included) with `python3 -m pytest -p no:cacheprovider -q tb/test_audit_fetch.py -k config_reset`:
"2 failed", `[mid_run_reset]` "AssertionError: cycle 6: pin_out: model 0x10000 rtl 0x0" (and
`[power_on]` "cycle 0: pin_out: model 0x10000 rtl 0x0", which is not a mid-run reset). Cause:
`hw_reset()` puts each SM's configuration to `SMConfig()` defaults (bases 16, counts 1), while
`src/loom_core.v` resets PINCTRL to 0 and EXECCTRL to 25'h0007C00, so "every register to its
reset value" did not hold for the configuration registers. The direction de55b9d stated ("a
mid-run rst_n pulse matches between model and RTL every cycle") predates this measurement, so the
record becomes `refuted` (README, "Status meanings"); this replaces "stays `accepted`
permanently" above. The metric test
`tb/test_rtl.py::test_reset_mid_run_reloads_fetch_rtl` passed all along: it also re-enables the SM
at reset values, but its program uses only `set x` and `jmp`, so the pin mapping, where model and
RTL differed, never showed. The defect predates cc651ec. Its fix is
D-011. Status refuted (2026-12-18).

2026-12-18 (decision-auditor REJECT on 4e3c212): D-011 supersedes this record's `loom/model.py`
half (`hw_reset()` now gives each SM `reset_config()`, the RTL's reset values). D-012 records why
this record's other half, `exit 0   # diagnostics only: never fail the job` in
`.github/workflows/gds.yaml`, is kept. This record stays `refuted`; its status field is not
`superseded` because only one half is replaced.

Correction 2026-12-18 (decision-auditor on a40ea5e): "D-011 supersedes this record's
`loom/model.py` half" above should read "D-011 replaces the model half's behaviour". No record
carries a `supersedes:` field for D-009, and this record's status is not `superseded`.

## Audit
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minors on this record: a truncated sentence; the meaning of `accepted` for back-filled records (D-001, D-002, D-009). Other minors on D-003, D-004, D-005, D-008.
2026-12-18 decision-auditor REJECT on 4e3c212: major on this record: refuted for its hw_reset half, but its other change, `exit 0` in the gds.yaml diagnostics step, is still in the design with no record explaining it (D-012 written; dated note in Outcome). Minors on D-011 (`predicted` not marked back-filled) and D-004 (`commits` lacks c8ee076).
2026-12-18 decision-auditor REJECT on a40ea5e (format only: gate not run on the caller's instruction; no blocker or major in the log) with minors (a) D-012 Context said the build's only error was "Process completed with exit code 1." while the log also has LibreLane ERROR lines 40209-40217 (dated correction in D-012 Context), (b) D-009 Outcome said D-011 "supersedes" its model half with no `supersedes:` field in any record (dated correction in D-009 Outcome: D-011 replaces the model half's behaviour).
2026-12-18 decision-auditor APPROVE on a40ea5e after running the gate itself (all checks pass, rtl_compare 664/664, chip 17/17, coverage 84/84); minors (a), (b) non-blocking, corrected in this follow-up.
