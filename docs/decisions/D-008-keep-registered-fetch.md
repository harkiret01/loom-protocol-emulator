---
id: D-008
title: Keep the registered fetch until the next run
status: proposed
date: 2026-12-17
commits: []
sources: []
metric: start and end points of the top-20 slow-corner violating paths (nom_slow_1p08V_125C max.rpt / checks.rpt) of the next GDS run, read for core.instr_r and the imem fetch mux (names readable with D-007)
baseline: run 48198015937 (62a9664) - slow-corner WS -6.554932782100185 ns; printed paths name flops only as _42911_, _42887_, _42895_, _42902_, so whether they touch instr_r or the fetch mux cannot be read
predicted: no top-20 slow-corner violating path passes through instr_r or the imem fetch mux
falsified_if: any of the top-20 slow-corner violating paths starts at instr_r or passes through the imem fetch mux; then D-003 is reverted in the following commit
---
## Context
D-003 (registered instruction fetch, 62a9664) is refuted: in run 48198015937 the slow-corner setup
WS went from -3.8721862368090236 ns (run 48169668663) to -6.554932782100185 ns. The cause of that
regression is not established (D-003 Outcome, correction of 2026-12-17: buffer chains were on the
worst path before and after 62a9664). Commit 60f143c carries D-004, D-005, D-006 and D-007, which
ship in one GDS run whose effects already cannot be separated.

## Decision
The fetch register (`instr_r` in `src/loom_core.v`) stays in the design for the next GDS run.
Removing it in the same run as D-004..D-007 would add a fifth change to a run whose effects already
cannot be separated, and the cause of D-003's regression is not established. With readable instance
names (D-007), the next run's slow-corner paths show whether instr_r or the fetch mux is on them.
If `falsified_if` is met, D-003 is reverted in the following commit.

## Alternatives rejected
Reverting D-003 in the same commit as D-004..D-007: rejected because it adds a fifth change to one
run and the regression's cause is not established.

## Outcome

## Audit
