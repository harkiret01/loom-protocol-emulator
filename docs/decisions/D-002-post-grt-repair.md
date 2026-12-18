---
id: D-002
title: Design repair and resizer timing after global routing; buffer wires longer than 400 um
status: accepted
date: 2026-12-08
commits: [0e86583]
sources: []
metric: timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48134468843 (6718574) - slow -6.527994329868808 ns, typ 1.9183926101777034 ns, fast 7.089384391307442 ns
predicted: slow-corner setup WS better than the baseline once the fanout-buffer chain (about 12 ns of the 23.7 ns arrival) is repaired with routed wire loads (0e86583 stated a direction only, no number)
falsified_if: slow-corner setup WS not better than -6.53 ns (written when back-filled; 0e86583 stated none)
---
## Context
Back-filled 2026-12-17; only the direction stated in the original commit message predates the measurement.
Back-filled on 2026-12-17 from commit 0e86583 and GDS runs 48134468843 and 48169668663.

From the 0e86583 message: after D-001 the typical and fast corners met 60 MHz (setup WS +1.92 /
+7.09 ns, hold +0.28 / +0.11 ns); the slow corner failed at WS -6.53 ns (hold +0.60 ns,
utilization 29.3%). The printed worst path was a chain of fanout buffers, mostly buf_1, inserted by
repair_design before placement. Each drove about 0.19-0.28 pF of routed wire with 1.0-1.7 ns slew
and cost about 1-1.4 ns, roughly 12 ns of the 23.7 ns arrival. The max slew checker flagged the
same nets. Post-CTS repair saw no violations because it used estimated parasitics.

## Decision
`src/config.json`: `RUN_POST_GRT_DESIGN_REPAIR` 1, `RUN_POST_GRT_RESIZER_TIMING` 1,
`DESIGN_REPAIR_MAX_WIRE_LENGTH` 400.

## Alternatives rejected
Relying on post-CTS repair alone: rejected because it used estimated parasitics and saw no
violations (0e86583 message). No other alternative recorded.

## Outcome
Run 48169668663 (commit 0e86583; the only design change from run 48134468843).
Command: `gh run view 48169668663 -R harkiret01/loom-protocol-emulator --log > /tmp/run_48169668663.log`,
then `grep -E 'timing__setup__ws|timing__hold__ws|utilization|wirelength|route__drc|RSZ-0065|RSZ-0037|RSZ-0038|RSZ-0098|repair_design -verbose'`.

Timing (metrics.csv):
- timing__setup__ws__corner:nom_slow_1p08V_125C -3.8721862368090236 (baseline -6.527994329868808; fmax 48.8468 MHz)
- timing__setup__ws__corner:nom_typ_1p20V_25C 3.5863917295487755 (fmax 76.8426 MHz)
- timing__setup__ws__corner:nom_fast_1p32V_m40C 7.6936308390655075 (fmax 117.4004 MHz)
- timing__hold__ws fast/typ/slow 0.10737078197117661 / 0.28543956894923717 / 0.6046910920920033
- design__instance__utilization 0.308967 (baseline 0.292775); route__wirelength 2395935
  (baseline 2378550); route__wirelength__max 1391.735 (baseline 2769.055); route__drc_errors 0
- Worst slow-corner path _42102_ -> _42161_, arrival 21.178350 ns.

Prediction (direction): met. Slow-corner WS improved by 2.66 ns but still fails 60 MHz.

400 um wire length (RSZ-0065 check):
- RepairDesignPostGPL ran `repair_design -verbose -max_wire_length 400.0 ...` and logged warning
  RSZ-0065 "max wire length less than 4688u increases wire delays". The same step logged RSZ-0037
  "Found 763 long wires" and RSZ-0038 "Inserted 3172 buffers in 2219 nets", so the 400 um limit
  was used there; RSZ-0065 is a warning, not an override.
- RepairDesignPostGRT ran `repair_design -verbose -max_wire_length 0.0 -slew_margin 10.0 -cap_margin 10.0`:
  the 400 um limit was not applied after global routing.
- CTS logged RSZ-0058 "Using max wire length 4688um".
- ResizerTimingPostGRT `repair_timing -setup` logged RSZ-0098 "No setup violations found", while
  post-route STA reports slow-corner WS -3.872 ns.

Points to verified for the stated direction.

Status (2026-12-17): stays `accepted` permanently; "points to verified" above does not apply. `predicted`'s threshold and `falsified_if` were written on
2026-12-17, after run 48169668663 existed, so the record cannot pass decision-auditor check 5
(predictions made first) and cannot become `verified`. Only the direction in the 0e86583 message
was stated before the measurement.

Correction 2026-12-17 (decision-auditor on bb8c7f6, re-checked in /tmp/run_48169668663.log,
/tmp/run_48134468843.log and /tmp/run_48198015937.log): the direction was met, but not by the
predicted mechanism. The title and `predicted` name post-GRT repair with routed wire loads; in run
48169668663 that repair changed nothing:
- RepairDesignPostGRT (`repair_design -verbose -max_wire_length 0.0 -slew_margin 10.0 -cap_margin 10.0`):
  every row of its table, `final` included, reads Resized 0, Buffers 0, Nets repaired 0.
- ResizerTimingPostGRT (`repair_timing -verbose -setup`): RSZ-0098 "No setup violations found";
  its hold pass logged RSZ-0033 "No hold violations found."
- The only one of the three settings that changed the netlist was the 400 um limit in
  RepairDesignPostGPL (`repair_design -verbose -max_wire_length 400.0 -slew_margin 20.0 ...`):
  RSZ-0037 "Found 763 long wires", RSZ-0038 "Inserted 3172 buffers in 2219 nets". In baseline run
  48134468843 the same step ran with `-max_wire_length 0.0` and logged RSZ-0035 "Found 1665 fanout
  violations", RSZ-0038 "Inserted 1666 buffers in 1665 nets".
So the slow-corner WS gain (-6.527994329868808 -> -3.8721862368090236 ns) is attributable to the
post-placement wire-length repair (and to what later steps did with the netlist it produced), not
to the post-GRT steps. The same holds in run 48198015937 (62a9664): RepairDesignPostGRT `final` row
Resized 0, Buffers 0, Nets repaired 2 (RSZ-0034 "Found 2 slew violations"); ResizerTimingPostGRT
RSZ-0094 "Found 1 endpoints with setup violations", RSZ-0051 "Resized 1 instances", 0 inserted.
Commands: `grep -nE "Running 'OpenROAD\.(RepairDesignPostGPL|RepairDesignPostGRT|ResizerTimingPostGRT)'"`
to find each step, then `grep -E ' final \||RSZ-00'` within each step's lines. Status stays
`accepted` (back-filled). The title is left as written (`docs/decisions/README.md` gives no rule for
changing a title); this correction states what it gets wrong.

Correction 2026-12-18 (decision-auditor on 3cc0876, re-checked in /tmp/run_48169668663.log and
/tmp/run_48134468843.log): the correction above omits that RepairDesignPostGPL in run 48169668663
also fixed the fanout violations the baseline step fixed. Its RSZ lines are RSZ-0035 "Found 1665
fanout violations.", RSZ-0037 "Found 763 long wires." and RSZ-0038 "Inserted 3172 buffers in 2219
nets."; the same step in baseline run 48134468843 (`-max_wire_length 0.0`) logged RSZ-0035 "Found
1665 fanout violations." and RSZ-0038 "Inserted 1666 buffers in 1665 nets.". So the part of that
step that differs with the 400 um limit is 3172 - 1666 = 1506 buffers in 2219 - 1665 = 554 nets
(differences of the logged totals; the log does not say which buffers were inserted for which
reason). Command: `grep -nE 'RSZ-003[5-8]|max_wire_length' /tmp/run_48169668663.log /tmp/run_48134468843.log`
(each file's RepairDesignPostGPL lines). Status stays `accepted` (back-filled).

## Audit
Measured; awaiting decision-auditor.
2026-12-17 decision-auditor REJECT on 60f143c: falsified_if and numeric thresholds were written after the measurements existed (back-filled); the record must say so.
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minor on this record: the meaning of `accepted` for back-filled records (D-001, D-002, D-009). Other minors on D-003, D-004, D-005, D-008, D-009.
2026-12-18 decision-auditor REJECT on bb8c7f6: major on this record: the D-002 mechanism (see Correction 2026-12-17 in Outcome). Minors on D-004 and D-010.
2026-12-18 decision-auditor APPROVE on 3cc0876: minor on this record: the D-002 correction omits that the PostGPL step also fixed 1665 fanout violations, so the part that differs with the 400 um limit is 1506 buffers in 554 nets (Correction 2026-12-18 in Outcome). Other minors: D-004 'not yet committed' wording stale; Audit sections incomplete.
