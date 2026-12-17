---
id: D-006
title: Timing-driven global placement (PL_TIMING_DRIVEN)
status: proposed
date: 2026-12-17
commits: []
sources: []
metric: timing-driven messages of OpenROAD gpl in the global-placement log; route__wirelength; route__drc_errors
baseline: run 48198015937 (62a9664) - global placement ran `global_placement -density 0.35 -routability_driven ...` and the log has no timing-driven line (`grep -i 'timing-driven'` finds nothing); route__wirelength 2391761, route__drc_errors 0 (iterations 95, 16, 7, 0, 0)
predicted: the global-placement log of the next run shows that gpl's timing-driven mode ran (its timing-driven messages appear); detailed-route route__wirelength within +10% of 2391761 (at most 2630937)
falsified_if: route__wirelength above +15% of 2391761 (more than 2750525), or route__drc_errors above 0 after the final iteration
---
## Context
In run 48198015937 global placement ran `global_placement -density 0.35 -routability_driven ...`
with no timing-driven option; LibreLane leaves `PL_TIMING_DRIVEN` off by default.

The mechanism is OpenROAD global placement's timing-driven mode: net weights from timing analysis
during placement. None of the ten papers in `docs/research/papers.md` describes it (P6, RePlAce,
lists timing-driven global placement only as future work), so this decision has no paper source
and its prediction is empirical.

The earlier prediction "slow-corner WS better than -6.554933 ns" was dropped (2026-12-17): it would
be met by D-004 alone, because the -6.554933 ns path starts at input port uio_in[2], and D-004
puts two flops on that pad. The prediction now names only what D-006 affects: whether timing-driven mode ran, and
wirelength.

## Decision
`src/config.json`: `PL_TIMING_DRIVEN` 1. Routability mode (`-routability_driven`, cell inflation as
described in P6) stays on.

Ships in one commit and one GDS run together with D-004, D-005 and D-007; their effects on timing,
area and wirelength cannot be separated in that run.

## Alternatives rejected
Turning routability mode off: not done; congestion was the problem D-001 addressed.

## Outcome

## Audit
