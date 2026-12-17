---
id: D-006
title: Timing-driven global placement (PL_TIMING_DRIVEN)
status: proposed
date: 2026-12-17
commits: []
sources: [P6]
metric: route__wirelength, route__drc_errors and timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48198015937 (62a9664) - route__wirelength 2391761, route__drc_errors 0 (iterations 95, 16, 7, 0, 0), slow-corner WS -6.554932782100185 ns
predicted: route__wirelength within +10% of 2391761 (at most 2630937); slow-corner WS better than -6.554933 ns
falsified_if: route__wirelength above +15% of 2391761 (more than 2750525), or route__drc_errors above 0 after the final iteration
---
## Context
In run 48198015937 global placement ran `global_placement -density 0.35 -routability_driven ...`
with no timing-driven option; LibreLane leaves `PL_TIMING_DRIVEN` off by default. P6: global
placement can weight timing-critical nets (timing-driven mode) and inflate cells in congested areas
(routability mode).

## Decision
`src/config.json`: `PL_TIMING_DRIVEN` 1. Routability mode stays on (P6 row in `docs/research/papers.md`).

Ships in one commit and one GDS run together with D-004, D-005 and D-007; their effects on timing,
area and wirelength cannot be separated in that run.

## Alternatives rejected
Turning routability mode off: not done; congestion was the problem D-001 addressed.

## Outcome

## Audit
