---
id: D-003
title: Register the instruction fetch to take the 32:1 imem read off the slow-corner path
status: reverted
date: 2026-12-08
commits: [62a9664, de55b9d, cc651ec]
sources: [P1, P9]
metric: timing__setup__ws__corner:nom_slow_1p08V_125C and timing__setup__ws__corner:nom_typ_1p20V_25C
baseline: run 48169668663 (0e86583) - slow -3.8721862368090236 ns, typ 3.5863917295487755 ns, fast 7.6936308390655075 ns; worst slow path _42102_ -> _42161_, arrival 21.178350 ns
predicted: about 4.0 ns of PC -> imem delay removed from the worst slow-corner path (62a9664 message), so slow-corner WS better than -3.87 ns
falsified_if: slow-corner setup WS not better than the baseline -3.872 ns (written when back-filled; 62a9664 stated none)
---
## Context
Back-filled 2026-12-17; only the direction stated in the original commit message predates the measurement.
The 62a9664 message (written before run 48198015937) states the direction: take the 32:1 imem read
(about 4.0 ns) off the slow-corner path. `predicted`'s number, `falsified_if` and the -3.872 ns
threshold were written on 2026-12-17, after run 48198015937 existed.

Back-filled on 2026-12-17 from commits 62a9664 and de55b9d and GDS runs 48169668663 and 48198015937.

From the 62a9664 message: after D-002 the slow corner was at WS -3.87 ns (typ +3.59, fast +7.69 ns,
hold positive everywhere, utilization 30.9%). The worst path still started at the PC: about 4.0 ns
from the PC flop through its fanout buffers and the 32:1 imem read before the instruction bits fan
out into decode and the shifter.

## Decision
`src/loom_core.v` holds each SM's instruction in a register `instr_r` that always equals
`imem[pc]`: loaded from the address the PC moves to (issue or restart, `fetch`/`fetch_pc` from
`src/loom_sm.v`) and forwarding host writes to that address. No change to behaviour or the ISA; the
model is unchanged; simulation checks the invariant every clock (`LOOM_SIM_CHECKS`). Cells 16,521 ->
16,879, flops 1,757 -> 1,779 (62a9664 message). de55b9d added tests for the reset reload of
`instr_r` and defined `LOOM_SIM_CHECKS` in the cocotb build (no hardware change).

## Alternatives rejected
None recorded in 62a9664.

## Outcome
Run 48198015937 (commit 62a9664; the only design change from run 48169668663). The run for de55b9d
(48201182135) was cancelled; de55b9d has no hardware change.
Command: `gh run view 48198015937 -R harkiret01/loom-protocol-emulator --log > /tmp/run_48198015937.log`,
then `grep -E 'timing__setup__ws|timing__hold__ws|utilization|wirelength|Startpoint|Endpoint|slack \('`.

Timing (metrics.csv):
- timing__setup__ws__corner:nom_slow_1p08V_125C -6.554932782100185 (baseline -3.8721862368090236; fmax 43.3246 MHz, baseline 48.8468)
- timing__setup__ws__corner:nom_typ_1p20V_25C 0.8601759548112571 (baseline 3.5863917295487755)
- timing__setup__ws__corner:nom_fast_1p32V_m40C 5.281501607769519 (baseline 7.6936308390655075)
- timing__hold__ws fast/typ/slow 0.10703077616026914 / 0.2843217963764318 / 0.6025103919653602
- design__instance__utilization 0.310554 (baseline 0.308967); route__wirelength 2391761 (baseline 2395935)

Printed slow-corner paths (checks.rpt / max.rpt, nom_slow_1p08V_125C):
- worst: input port uio_in[2] -> _42911_, arrival 23.763229 ns, slack -6.554933 (input external
  delay 3.32 ns, then input6, mux2 _24660_ and a logic cone into the SM).
- next: _42887_ -> _42895_ (reg to reg), arrival 23.562822 ns, slack -6.481599, through a chain of
  22 cascaded buffers (see D-005).
- next: input port uio_in[3] -> _42902_ (slack not printed; report cut at 40000 bytes).

Prediction: missed. Slow-corner WS got worse by 2.68 ns (-3.872 -> -6.555) and typ by 2.73 ns
(3.586 -> 0.860). Points to refuted.

The change is still in the design. D-005 targets the cause found in this run (synthesis buffer
chains on the reg-to-reg path); D-004 targets the new worst path, which starts at an input port.

Correction 2026-12-17: the sentence above that D-005 "targets the cause found in this run" is
wrong. The baseline run 48169668663 already had a 20-buffer chain on its worst path
(_42102_ -> _42161_: _34894_ ... fanout643, 5.175761 -> 13.901515 ns, summed cell delay 8.563022 ns;
counted from the nom_slow max.rpt path in `/tmp/run_48169668663.log`, buffer cells sg13cmos5l_buf_*
between non-buffer cells, clock buffers excluded). Buffer chains were present before and after
62a9664, so they do not explain the 2.68 ns regression. The cause of the regression is not
established. D-005 and D-004 address the worst paths of run 48198015937, not the regression.

Status refuted (2026-12-17): the measured slow-corner WS -6.554932782100185 ns is worse than the
baseline -3.8721862368090236 ns, which meets `falsified_if`. Because `falsified_if` was back-filled,
the refutation rests on the direction in the 62a9664 message (slow-corner path shorter, so WS
better), which predates the run and was missed. The fetch register is still in the design; D-008
records why it is kept for the next GDS run.

Added 2026-12-17: the nom_slow_1p08V_125C row of the stapostpnr summary.rpt moved the other way
from WS. Run 48169668663 -> run 48198015937: setup TNS -334.39 -> -125.74 ns (both cut off after
two decimals in the printed table), setup violations 298 -> 52, reg-to-reg setup violations
298 -> 15, reg-to-reg setup WS -3.8722 -> -6.4816 ns. Fewer endpoints fail and the total is
smaller, while the worst path got worse. Source: the `57-openroad-stapostpnr/summary.rpt` table in
`/tmp/run_48169668663.log` and `/tmp/run_48198015937.log` (from
`gh run view <id> -R harkiret01/loom-protocol-emulator --log`), row `nom_slow_1p08V_125C`. This
does not change the status: `predicted` and `falsified_if` are about WS.

Reverted 2026-12-18: the fetch register was taken out in cc651ec ("Take the registered instruction
fetch back out (D-008 revert rule)", trailers `Decision: D-008` and `Decision: D-003`), as D-008
specified once its `falsified_if` was met in run 50216780292 (D-008 Outcome). `git show --stat cc651ec`
lists `src/loom_core.v` and `src/loom_sm.v`; `git diff 62a9664^ cc651ec -- src/loom_sm.v` is empty
and `git diff 62a9664^ cc651ec -- src/loom_core.v` shows only D-004's synchronizer, so the RTL of
62a9664 is gone. The sentence "The fetch register is still in the design" in the status paragraph
above is superseded by this line. Status set from refuted to reverted on decision-auditor's ruling
on cc651ec; the refutation recorded above stands. de55b9d's tests stay (cc651ec message).

## Audit
Measured; awaiting decision-auditor.
2026-12-17 decision-auditor REJECT on 60f143c: outcome meets falsified_if; status must be refuted; no record explained keeping the change.
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minor on this record: TNS and violation counts. Other minors on D-001, D-002, D-004, D-005, D-008, D-009.
2026-12-18 decision-auditor REJECT on cc651ec (Outcomes of D-004..D-008 from run 50216780292): finding on this record: D-003 should be reverted (cc651ec takes the fetch register out; status, commits and a dated Outcome line added 2026-12-18). Other findings on D-004, D-005, D-007, D-008.
