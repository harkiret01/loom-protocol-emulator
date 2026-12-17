---
id: D-005
title: Remove synthesis buffers before design repair (DESIGN_REPAIR_REMOVE_BUFFERS)
status: proposed
date: 2026-12-17
commits: []
sources: [P3, P4]
metric: longest run of cascaded sg13cmos5l_buf_* cells and their summed cell delay on the slow-corner worst paths printed from nom_slow_1p08V_125C checks.rpt / max.rpt; timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48198015937 (62a9664) - path _42887_ -> _42895_ (slack -6.481599, arrival 23.562822 ns) has 22 cascaded buffers from _42887_/Q, 8.683 ns cell delay in that chain, 35 buffers and 13.564 ns of buffer delay on the whole path; the worst path uio_in[2] -> _42911_ has a longest run of 8 buffers
predicted: no slow-corner worst path contains more than 4 cascaded buffers; buffer delay on the worst path under 3 ns
falsified_if: the worst path still has more than 6 cascaded buffers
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

P3: buffers chosen on the routed tree beat buffers chosen before the wires are known. P4: a
high-fanout net needs about log4(fanout) stages; x1 gates driving long wires are the worst case.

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
