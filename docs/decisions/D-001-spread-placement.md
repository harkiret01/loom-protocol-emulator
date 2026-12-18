---
id: D-001
title: Spread placement (PL_TARGET_DENSITY_PCT 60 -> 35) to relieve routing congestion
status: accepted
date: 2026-12-08
commits: [6718574]
sources: []
metric: routing congestion (GPL-0042 overflowed tiles, GRT-0096 total overflow, detailed-routing violations and runtime); post-route timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48072025921 (f131ad8) - GPL-0042 overflowed tiles peak 1713 (20.26%), last 1278 (12.85%); GRT total overflow 10850 with GRT-0115 congestion warning; detailed routing 195 min, first pass 35535 violations; slow-corner fmax 41.5529 MHz (typ 66.1871, fast 102.8644)
predicted: less routing congestion than the baseline (6718574 stated a direction only, no number); the config comment links the congestion to the slow post-route timing
falsified_if: global-routing overflow not lower than the baseline (written when back-filled; 6718574 stated none)
---
## Context
Back-filled 2026-12-17; only the direction stated in the original commit message predates the measurement.
Back-filled on 2026-12-17 from commit 6718574 and GDS runs 48072025921 and 48134468843.

From the 6718574 message: the f131ad8 run met setup after CTS (pre-route STA about 140 MHz at the
slow corner) but routing was congested: about 20% of tiles overflowed, detailed routing took 195 min
and needed 35k -> 527 -> 0 violation passes, and the max slew/cap checkers flagged long nets.
Post-route the slow corner fell to about 41.6 MHz (typ 66, fast 103) and failed setup at 60 MHz.
Cells fill about 25% of the die, but PL_TARGET_DENSITY_PCT 60 packed them into the middle.

Log check (run 48072025921): the "about 20%" is the global-placement routability estimate
(GPL-0042, peak 1713 tiles = 20.26%, last iteration 1278 = 12.85%). Global routing itself ended
with total overflow 10850 (GRT-0096 final congestion report) and warning GRT-0115 "Global routing
finished with congestion". Post-route fmax table: slow 41.5529 MHz, typ 66.1871, fast 102.8644.

## Decision
`src/config.json`: `PL_TARGET_DENSITY_PCT` 60 -> 35. The same commit added a step to
`.github/workflows/gds.yaml` that prints the post-route slow-corner timing reports and final
metrics to the log (run artifacts cannot be downloaded here); that step does not change the design.

## Alternatives rejected
None recorded in 6718574 beyond keeping the template value 60 (the template comment says values up
to 80 worked for other users).

## Outcome
Run 48134468843 (commit 6718574; the only design change from run 48072025921).
Command: `gh run view 48134468843 -R harkiret01/loom-protocol-emulator --log > /tmp/run_48134468843.log`,
then `grep -E 'GPL-0042|GRT-0096|GRT-0115|DRT-0199|timing__setup__ws|timing__hold__ws|utilization|wirelength|Frequencies'`.

Congestion:
- GPL-0042 overflowed tiles: peak 1444 (13.93%), last 744 (6.27%) (baseline peak 1713 (20.26%), last 1278 (12.85%)).
- GRT-0096 total overflow 0, no GRT-0115 warning (baseline 10850, GRT-0115).
- Global-route wirelength 2904487 um (baseline 3106922 um).
- Detailed routing 18:57:26 -> 20:01:51 = 64 min (baseline 13:53:43 -> 17:08:44 = 195 min);
  first pass 17912 violations (baseline 35535); route__drc_errors 0.

Timing (metrics.csv):
- timing__setup__ws__corner:nom_slow_1p08V_125C -6.527994329868808 (fmax 43.2376 MHz; baseline 41.5529 MHz)
- timing__setup__ws__corner:nom_typ_1p20V_25C 1.9183926101777034 (fmax 68.1124 MHz)
- timing__setup__ws__corner:nom_fast_1p32V_m40C 7.089384391307442 (fmax 105.1457 MHz)
- timing__hold__ws fast/typ/slow 0.10711665191365262 / 0.2845029292680222 / 0.6026382896614142
- design__instance__utilization 0.292775; route__wirelength 2378550; route__wirelength__max 2769.055
- Worst slow-corner path _42102_ -> _42200_, arrival 23.717451 ns.

Congestion prediction: met (global-routing overflow 10850 -> 0). Timing: the slow corner still
failed setup at 60 MHz (WS -6.528 ns; fmax 41.5529 -> 43.2376 MHz); typ and fast now meet 60 MHz.
The 6718574 prediction was about congestion only. Points to verified for the congestion claim; it
did not close slow-corner timing.

Correction note: the 0e86583 message reports "overflowed GRT tiles 20% -> 6%"; those figures are
the global-placement GPL-0042 estimate, not global routing (which went 10850 -> 0).

Status (2026-12-17): stays `accepted` permanently; "points to verified" above does not apply. `predicted`'s threshold and `falsified_if` were written on
2026-12-17, after run 48134468843 existed, so the record cannot pass decision-auditor check 5
(predictions made first) and cannot become `verified`. Only the direction in the 6718574 message
was stated before the measurement.

## Audit
Measured; awaiting decision-auditor.
2026-12-17 decision-auditor REJECT on 60f143c: falsified_if and numeric thresholds were written after the measurements existed (back-filled); the record must say so.
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minor on this record: the meaning of `accepted` for back-filled records (D-001, D-002, D-009). Other minors on D-003, D-004, D-005, D-008, D-009.
