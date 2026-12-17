---
id: D-005
title: Remove synthesis buffers before design repair (DESIGN_REPAIR_REMOVE_BUFFERS)
status: proposed
date: 2026-12-17
commits: []
sources: [P3, P4]
metric: longest run of cascaded sg13cmos5l_buf_* cells and their summed cell delay on the slow-corner worst paths printed from nom_slow_1p08V_125C checks.rpt / max.rpt; timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48198015937 (62a9664) - path _42887_ -> _42895_ (slack -6.481599, arrival 23.562822 ns) has 22 cascaded buffers from _42887_/Q, 8.683 ns cell delay in that chain, 35 buffers and 13.564 ns of buffer delay on the whole path; the worst path uio_in[2] -> _42911_ has a longest run of 8 buffers
predicted: no worst slow-corner path has more than 6 cascaded buffers (fanout limit 8: a 4-level tree serves up to 4096 sinks, plus up to 2 long-wire repeaters)
falsified_if: more than 8 cascaded buffers on the worst slow-corner path, or more than 4 ns of buffer delay on it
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

Prediction derivation: with a fanout limit of 8, a buffer tree of 4 levels serves up to
8^4 = 4096 sinks; add up to 2 repeaters for long wires, so at most 6 cascaded buffers on one path.
The sink count of the net driven by _42887_/Q is unknown: the run prints no fanout report for it
(the printed path shows only the fanout of each stage).

## Decision
`src/config.json`: `DESIGN_REPAIR_REMOVE_BUFFERS` 1, so design repair removes the synthesis
buffers and builds the buffer trees on placed wires.

Ships in one commit and one GDS run together with D-004, D-006 and D-007; their effects on timing,
area and wirelength cannot be separated in that run.

## Alternatives rejected
- Relying on post-GRT repair alone (D-002): it was on in run 48198015937 and the 22-buffer chain remained.
- Register duplication in RTL (P5): not part of this change.

## Outcome

## Audit
