---
id: D-007
title: Readable instance names (SYNTH_AUTONAME) and start/end points in the GDS diagnostics step
status: accepted
date: 2026-12-17
commits: [60f143c]
sources: []
metric: Yosys.Synthesis num_cells (last stat block in the GDS log); flop names in the slow-corner timing report
baseline: run 48198015937 (62a9664) - Yosys.Synthesis num_cells 23829; printed slow-corner paths name flops only as _42911_, _42887_, _42895_, _42902_
predicted: cell count within 0.5% (once the cells D-004 adds are counted) and no timing effect; timing reports name RTL registers
falsified_if: the timing report still shows anonymous _NNNNN_ flop names
---
## Context
Run 48198015937 prints its slow-corner paths with anonymous instance names (_42911_, _42887_,
_42895_, _42902_), so a path cannot be tied to an RTL register from the log. The run artifacts
cannot be downloaded from here (6718574 message), so the log is the only report.

## Decision
- `src/config.json`: `SYNTH_AUTONAME` 1.
- `.github/workflows/gds.yaml`: the diagnostics step also prints the `Startpoint`, `Endpoint` and
  `slack (` lines of the nom_slow max.rpt (first 60 lines). The step still cannot fail the job.

Ships in one commit and one GDS run together with D-004, D-005 and D-006; their effects on timing,
area and wirelength cannot be separated in that run, so "no timing effect" cannot be checked on
its own there.

## Alternatives rejected
Mapping anonymous names back by hand from the netlist: needs the run artifacts, which cannot be
downloaded from here.

## Outcome

## Audit
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): no finding named for this record. Minors on D-001, D-002, D-003, D-004, D-005, D-008, D-009.
