---
id: D-008
title: Keep the registered fetch until the next run
status: accepted
date: 2026-12-17
commits: [c8dcf79]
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

If the next run still prints anonymous instance names (D-007's `falsified_if` met), D-008 cannot
be evaluated from that run: whether a path touches instr_r or the fetch mux cannot be read. Then no
revert follows from that run; the decision is re-run in a GDS run with readable names before
D-003 is reverted or kept.

Coverage of the evidence: the start/end list that `.github/workflows/gds.yaml` prints
(`grep -E "^(Startpoint|Endpoint)|slack \(" ... | head -60`, three lines per path) covers only the
first 20 paths of the nom_slow max.rpt. Start and end points alone do not show whether a path
passes through the fetch mux; that needs the full path, and the full max.rpt is printed only up
to its first 40000 bytes (`head -c 40000`). A path outside those limits cannot be checked from the
log.
(Added 2026-12-17, second review.)

How such a path is judged (added 2026-12-17, research-reviewer on bb8c7f6): a top-20 path whose
full text lies beyond the first 40000 bytes of max.rpt cannot be checked from the log for the
fetch mux. Its Endpoint line (in the start/end list) still shows whether it ends at `instr_r`, and
its Startpoint line whether it starts there; either counts toward `falsified_if`. Whether it passes
through the fetch mux cannot be read, so it is recorded as "not checked", not as passing. The
Outcome lists the not-checked paths by number; if any exist, the prediction "no top-20 path passes
through instr_r or the fetch mux" is not met in full and is stated as unconfirmed for those paths.

## Alternatives rejected
Reverting D-003 in the same commit as D-004..D-007: rejected because it adds a fifth change to one
run and the regression's cause is not established.

## Outcome

## Audit
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minor on this record: anonymous instance names. Other minors on D-001, D-002, D-003, D-004, D-005, D-009.
2026-12-17 research-reviewer APPROVE on bb8c7f6, with minor findings (see 'How such a path is judged (added 2026-12-17, research-reviewer on bb8c7f6)' in Decision).
