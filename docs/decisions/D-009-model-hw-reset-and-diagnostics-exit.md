---
id: D-009
title: Model hw_reset() for mid-run resets; GDS diagnostics step cannot fail the job
status: accepted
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

## Audit
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minors on this record: a truncated sentence; the meaning of `accepted` for back-filled records (D-001, D-002, D-009). Other minors on D-003, D-004, D-005, D-008.
