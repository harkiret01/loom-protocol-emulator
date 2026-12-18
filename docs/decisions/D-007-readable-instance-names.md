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
Run 50216780292 (commit a2c7945, 2026-12-18). Conclusion failure: the only error in the log is
LibreLane's deferred "Setup violations found in the following corners: * nom_slow_1p08V_125C".
Baseline run 48198015937 (62a9664).
Shared run: D-004, D-005, D-006, D-007 and D-008 shipped in this run together with D-010 (a
program change, no file under `src/`). Their effects on timing, area and wirelength cannot be
separated, so "no timing effect" cannot be checked from this run.

Commands: `gh run view 50216780292 -R harkiret01/loom-protocol-emulator --log > /tmp/run_50216780292.log`;
`python3 scripts/gds_summary.py /tmp/run_50216780292.log --paths 20` (working tree on b3eac7d);
`grep -n -E '[0-9]+ [0-9.E+]+ cells|AUTONAME|Renamed' <log>` for the Yosys stat blocks (same grep on
`/tmp/run_48198015937.log` for the baseline); a search of the diagnostics reports (log lines from
the checks.rpt header to the start/end list) for anonymous `_NNNNN_` names: 0 found.

Measured:
- Names: every Startpoint and Endpoint in the log names an RTL signal, e.g.
  `core.g_sm[1].u.arg[1]_sg13cmos5l_dfrbpq_1_Q`, whose Q net prints as `core.g_sm[1].u.arg[1] (net)`.
  No anonymous `_NNNNN_` instance in the printed reports. Synthesis log: "173. Executing AUTONAME
  pass." and "Renamed 46979 objects in module tt_um_harkiret01_loom."
- Diagnostics step: the start/end list of the nom_slow max.rpt is printed (20 paths, 60 lines).
- Cell count: last Yosys stat block "24394 3.11E+05 cells" (baseline "23829 3.09E+05 cells"):
  +565, +2.371%. Of these, sg13cmos5l_dfrbpq_1 1779 -> 1805 (+26) and sg13cmos5l_tiehi 1779 -> 1805
  (+26); without those 52 cells, +513, +2.153%. Any other logic D-004 adds cannot be counted from
  the log. This stat block is printed before the AUTONAME pass (step 173 follows it), so the count
  does not include anything that pass does.
  Correction 2026-12-18 (decision-auditor on cc651ec): the +565 cells (23829 -> 24394) come from
  D-004's RTL, not from D-007, so the cell-count clause of `predicted` measures nothing for D-007.
  The 24394 is from "172. Printing statistics." (log line 33494; count at line 33507), before
  "173. Executing AUTONAME pass." (line 33555), so SYNTH_AUTONAME cannot have changed it. Of the
  design inputs that changed between 62a9664 and a2c7945, the only one upstream of that stat block
  is `src/loom_core.v` (D-004's `ext_s1`/`ext_s2`); `DESIGN_REPAIR_REMOVE_BUFFERS` (D-005) and
  `PL_TIMING_DRIVEN` (D-006) act after synthesis
  (`git diff 62a9664 a2c7945 -- src/config.json`). The "missed" for the cell-count clause in the
  Prediction line below is therefore not a result for D-007; the readable-names result and the
  unmet `falsified_if` stand. Status stays accepted (decision-auditor ruling).

Prediction: readable names met; cell count within 0.5% missed (+2.371%, or +2.153% without the
flop and tiehi rows); no timing effect not checkable in a shared run. `falsified_if` (anonymous
_NNNNN_ flop names) not met. Status stays accepted until decision-auditor re-measures it.

## Audit
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): no finding named for this record. Minors on D-001, D-002, D-003, D-004, D-005, D-008, D-009.
2026-12-18 decision-auditor REJECT on cc651ec (Outcomes of D-004..D-008 from run 50216780292): status stays accepted. Finding on this record: the +565 synthesis cells (23829 -> 24394, Yosys step 172, before step 173 AUTONAME) come from D-004's RTL, so the cell-count clause measures nothing for D-007 (dated correction 2026-12-18 in Outcome). Other findings on D-003, D-004, D-005, D-008.
