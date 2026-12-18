---
id: D-005
title: Remove synthesis buffers before design repair (DESIGN_REPAIR_REMOVE_BUFFERS)
status: accepted
date: 2026-12-17
commits: [60f143c]
sources: [P3, P4]
metric: longest run of cascaded sg13cmos5l_buf_* cells and their summed cell delay on the slow-corner worst paths printed from nom_slow_1p08V_125C checks.rpt / max.rpt; timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48198015937 (62a9664) - path _42887_ -> _42895_ (slack -6.481599, arrival 23.562822 ns) has 22 cascaded buffers from _42887_/Q, 8.683 ns cell delay in that chain, 35 buffers and 13.564 ns of buffer delay on the whole path; the worst path uio_in[2] -> _42911_ has a longest run of 8 buffers
predicted: no worst slow-corner path has more than 10 cascaded buffers (fanout limit 8: up to 4 tree levels for up to 4096 sinks, plus up to 6 long-wire repeaters for a 400 um wire limit across the 2434.8 um die half-perimeter)
falsified_if: on the worst slow-corner path, the longest run of cascaded buffers has more than 10 buffers or more than 4 ns of summed buffer cell delay (the run, not the whole path; baseline longest run 22 buffers / 8.683 ns, whole path 35 / 13.564 ns)
---
## Context
Run 48198015937, max.rpt section for nom_slow_1p08V_125C (the reg-to-reg path is printed in
max.rpt; checks.rpt prints only the uio_in[2] path). Path _42887_ -> _42895_: from _42887_/Q
(1.491313 ns) to fanout1137/X (10.366605 ns) the signal passes 22 cascaded buffers: synthesis
buffers _24760_, _25004_, _25015_, _28871_, _33587_, _33588_, _33590_, _34378_ alternating with
14 repair buffers (wire3068, fanout3066, fanout2642, wire2293, fanout1995, wire1997, wire1996,
fanout1771, wire1773, wire1772, fanout1508, fanout1291, wire1292, fanout1137). Summed cell delay of
those 22: 8.683 ns. Later on the same path: 2 more (wire577, _34524_, 0.916 ns) and 11 more
(_34535_ ... fanout80, 3.965 ns). Whole path: 35 buffers, 13.564 ns.
Counted from the printed path: buffer cells (sg13cmos5l_buf_*, clock buffers excluded) between
non-buffer cells, summing the Delay column.

The Yosys.Synthesis final stat in the same run lists buf_1 2565, buf_2 607, buf_4 211, buf_8 67,
buf_16 2. The run's repair_design commands carry no remove-buffers option, and post-GRT repair
(D-002) was on: the chain remained.

P3 gives an algorithm that places buffers on a given routing tree to minimise Elmore delay; it
does not compare against buffers chosen before routing. Our inference, not P3's: buffers should be
chosen once the tree is known, so the synthesis buffers should go and design repair should build
the trees on placed wires. P4: a high-fanout net needs about log4(fanout) stages; x1 gates driving
long wires are the worst case.

OpenROAD `repair_design` is rule-driven, not P3's dynamic program: it buffers to meet a fanout
limit, max slew, max cap and a max wire length. In run 48198015937 the fanout limit is 8
(`report_check_types -max_fanout` in the nom_slow checks: "Limit 8", three pins at fanout 9), and
the RepairDesignPostGPL step used `-max_wire_length 400.0` (D-002).

Prediction derivation (revised 2026-12-17, see below):
- Fanout buffers: with a fanout limit of 8, a buffer tree of 4 levels serves up to 8^4 = 4096
  sinks. Assumption, not measured: no net has more than 4096 sinks. The sink count of the net
  driven by _42887_/Q (`core.g_sm[1].u.arg[0]`) is unknown: the run prints no fanout report for it
  (the printed path shows only the fanout of each stage).
- Long-wire repeaters: RepairDesignPostGPL ran `repair_design -max_wire_length 400.0`
  (`src/config.json` `DESIGN_REPAIR_MAX_WIRE_LENGTH` 400, unchanged in 60f143c) and reported
  "Found 697 long wires" and "Inserted 3167 buffers in 2215 nets"; it also warned
  "[RSZ-0065] max wire length less than 4688u increases wire delays". The die is
  1724.16 x 710.64 um ("Die BBox: ( 0.000 0.000 ) ( 1724.160 710.640 ) um" in the same log), so a
  driver-to-sink route across it is at least 1724.16 + 710.64 = 2434.8 um; split into pieces of at
  most 400 um that is 7 pieces and 6 repeaters (2434.8 / 400 = 6.087). (RepairDesignPostGRT ran
  with `-max_wire_length 0.0`, so the 400 um limit applies to the post-placement repair only.)
- Sum: at most 4 + 6 = 10 cascaded buffers. This is an estimate, not a bound: a buffered route can
  be longer than the Manhattan span, and the sink-count assumption is unchecked.
- Observed in the baseline chain: 7 of its 22 buffers are `wire*` repeaters (wire3068, wire2293,
  wire1997, wire1996, wire1773, wire1772, wire1292) and 7 are `fanout*` buffers; 7 fanout levels in
  series would mean far more than 4096 sinks, so they are separate trees, one per synthesis-buffer
  net. That is the series that removing the synthesis buffers is meant to collapse into one tree.
- Delay check: the 22-buffer chain averaged 8.683 / 22 = 0.395 ns per buffer; 10 buffers at that
  average is about 3.95 ns, just under the 4 ns limit in `falsified_if`, so the delay condition
  leaves almost no room at the predicted maximum count.

Prediction changed 2026-12-17 (second review), before any GDS run of the change: 48c91fb, 60f143c
and c8dcf79 are not pushed and `gh run list --workflow gds -R harkiret01/loom-protocol-emulator`
shows no run after 48201182135 (de55b9d, cancelled). The earlier prediction ("no more than 6
cascaded buffers: 4 tree levels plus up to 2 long-wire repeaters"; falsified above 8) had no
basis for "up to 2 repeaters": the baseline chain alone had 7 `wire*` repeaters, and the die
half-perimeter at a 400 um limit allows up to 6. The count threshold in `falsified_if` moved from
8 to 10 with it; the 4 ns delay condition is unchanged.

Clarified 2026-12-17 (research-reviewer on bb8c7f6), before any GDS run of the change: "more than
4 ns of buffer delay on it" could be read as the whole path (baseline 35 buffers, 13.564 ns) or the
longest cascaded run (baseline 22 buffers, 8.683 ns). It means the longest cascaded run, the same
quantity as the metric and as the delay check above (10 buffers x 0.395 ns); `falsified_if` now
says so. The thresholds (10 buffers, 4 ns) are unchanged.

## Decision
`src/config.json`: `DESIGN_REPAIR_REMOVE_BUFFERS` 1, so design repair removes the synthesis
buffers and builds the buffer trees on placed wires.

Ships in one commit and one GDS run together with D-004, D-006 and D-007; their effects on timing,
area and wirelength cannot be separated in that run.

## Alternatives rejected
- Relying on post-GRT repair alone (D-002): it was on in run 48198015937 and the 22-buffer chain remained.
- Register duplication in RTL (P5): not part of this change.

## Outcome
Run 50216780292 (commit a2c7945, 2026-12-18). Conclusion failure: the only error in the log is
LibreLane's deferred "Setup violations found in the following corners: * nom_slow_1p08V_125C".
Baseline run 48198015937 (62a9664).
Shared run: D-004, D-005, D-006, D-007 and D-008 shipped in this run together with D-010 (a
program change, no file under `src/`). Their effects on timing, area and wirelength cannot be
separated; this Outcome reports only what this record's own metric shows. The worst path is a
different path from the baseline's (baseline worst path uio_in[2] -> _42911_; this run's worst path
is flop to flop), so the comparison is worst path against worst path, as the metric defines.

Commands: `gh run view 50216780292 -R harkiret01/loom-protocol-emulator --log > /tmp/run_50216780292.log`;
`python3 scripts/gds_summary.py /tmp/run_50216780292.log --paths 20` (working tree on b3eac7d; it
counts sg13cmos5l_buf_* cells between non-buffer cells on each printed path, clock buffers excluded,
and sums the Delay column); the buffer delays were also added by hand from the path rows.

Measured:
- Repair Design (Post-Global Placement): "[INFO RSZ-0026] Removed 2483 buffers.", then
  `repair_design -verbose -max_wire_length 400.0 ...` with RSZ-0034 "Found 114 slew violations.",
  RSZ-0035 "Found 730 fanout violations.", RSZ-0036 "Found 1 capacitance violations.", RSZ-0037
  "Found 442 long wires.", RSZ-0038 "Inserted 3987 buffers in 1092 nets." Earlier, inside
  timing-driven global placement (iteration 1/2, D-006): RSZ-0035 "Found 1809 fanout violations.",
  RSZ-0038 "Inserted 1809 buffers in 1809 nets."
- Synthesis buffers before removal (last Yosys stat block): buf_1 2606, buf_2 603, buf_4 203,
  buf_8 57, buf_16 3 (baseline 2565, 607, 211, 67, 2).
- Worst slow-corner path (checks.rpt `report_checks -unconstrained`, and the first path of max.rpt,
  the same path): `core.g_sm[1].u.arg[1]_sg13cmos5l_dfrbpq_1_Q` ->
  `core.g_sm[1].u.instr[15]_sg13cmos5l_dfrbpq_1_Q`, data arrival 20.649414 ns, slack -3.431131.
  48 cells, 16 buffers, all named `fanout*` or `wire*` (inserted by repair, none by synthesis);
  summed buffer cell delay 7.043395 ns.
  Correction 2026-12-18 (decision-auditor on cc651ec): "48 cells" is the number of output-pin rows
  `scripts/gds_summary.py` counts on the whole report, and 10 of them are clock-tree buffers
  (`clkbuf_*`: 5 on the launch clock, 5 on the capture clock; `clkbuf_0_clk` appears on both).
  The data path has 38 cells: the launch flop and 37 cells up to the capture flop's D pin (the
  capture flop has no output row). Source: the path report at lines 40846-41021 of
  `/tmp/run_50216780292.log`. The buffer counts above (16 buffers, longest run 6) already exclude
  clock buffers and are unchanged.
- Longest cascaded run on it: 6 buffers, fanout6653, fanout6648, fanout6644, fanout6643,
  fanout6641, fanout6640 (all sg13cmos5l_buf_1), 15.050296 -> 17.244005 ns, summed cell delay
  2.184553 ns (0.364183 + 0.411815 + 0.393202 + 0.299783 + 0.307907 + 0.407663; gds_summary prints
  "longest buffer run 6 (2.185 ns) fanout6653 .. fanout6640"). Next longest: 4 buffers
  fanout9587 .. fanout9582 from the startpoint's Q, 1.978220 ns.
- Baseline (from `baseline` above): on path _42887_ -> _42895_ (slack -6.481599) a longest run of
  22 buffers / 8.683 ns, whole path 35 buffers / 13.564 ns; on the worst path uio_in[2] -> _42911_
  a longest run of 8 buffers.

Prediction (no worst slow-corner path with more than 10 cascaded buffers): met for the worst path
(6 buffers, 2.184553 ns). Only that path is printed in full (max.rpt is cut at 40000 bytes;
gds_summary reports "slow-corner paths printed: 1"), so no other path was checked. `falsified_if`
(more than 10 buffers or more than 4 ns in the longest run of the worst path) not met. Status stays
accepted until decision-auditor re-measures it.

## Audit
2026-12-17 research-reviewer REJECT on 60f143c.
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minor on this record: the prediction was loosened without saying so. Other minors on D-001, D-002, D-003, D-004, D-008, D-009.
2026-12-17 research-reviewer REJECT on c8dcf79.
2026-12-17 research-reviewer APPROVE on bb8c7f6, with minor findings (see 'Clarified 2026-12-17 (research-reviewer on bb8c7f6)' in Context).
2026-12-18 decision-auditor REJECT on cc651ec (Outcomes of D-004..D-008 from run 50216780292): status stays accepted; cannot be verified from a shared run (the result is shared with D-006's repair and D-004's logic). Finding on this record: "48 cells" counts 10 clock-tree buffers; the data path has 38 cells (dated correction 2026-12-18 in Outcome). Other findings on D-003, D-004, D-007, D-008.
