---
id: D-008
title: Keep the registered fetch until the next run
status: refuted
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
Run 50216780292 (commit a2c7945, 2026-12-18). Conclusion failure: the only error in the log is
LibreLane's deferred "Setup violations found in the following corners: * nom_slow_1p08V_125C".
Baseline run 48198015937 (62a9664).
Shared run: D-004, D-005, D-006, D-007 and D-008 shipped in this run together with D-010 (a
program change, no file under `src/`). Their effects on timing cannot be separated; this Outcome
reports only the start and end points this record's metric names. Names are readable (D-007's
`falsified_if` not met), so the run can be used for this decision.

Commands: `gh run view 50216780292 -R harkiret01/loom-protocol-emulator --log > /tmp/run_50216780292.log`;
`python3 scripts/gds_summary.py /tmp/run_50216780292.log --paths 20` (working tree on b3eac7d;
prints the diagnostics step's start/end list); `git show HEAD:src/loom_core.v`,
`git show HEAD:src/loom_sm.v` for the name mapping (`git diff --stat a2c7945 HEAD -- src/` is empty,
so HEAD's src is the run's).

Name mapping (src at a2c7945): `src/loom_core.v` holds `reg [15:0] instr_r [0:N_SM-1]` and connects
`.instr(instr_r[s])` to `loom_sm u` in `g_sm[s]`; `src/loom_sm.v` declares `input wire [15:0] instr`
and splits it with wires `op = instr[15:13]`, `fld = instr[12:8]`, `arg = instr[7:0]` (no register
in loom_sm is named instr, fld or arg). So `core.g_sm[s].u.instr[k]`, `.fld[k]` and `.arg[k]` are
bits k, 8+k and k of `instr_r[s]`. `in_base = pinctrl[24:20]` in loom_sm, with `pinctrl` the
host-written configuration register `reg [29:0] pinctrl [0:N_SM-1]` in loom_core; so
`core.g_sm[0].u.in_base[3]` is `pinctrl[0][23]`. Each flop is named after its Q net
(`core.g_sm[1].u.arg[1]_sg13cmos5l_dfrbpq_1_Q` drives `core.g_sm[1].u.arg[1] (net)` in checks.rpt).
The D input of `instr_r[s]` is `wdata[15:0]` (host write), `fresh = imem[... fetch_pc[s]]` (the imem
fetch mux) or `instr_r[s]` (src/loom_core.v, the `instr_r[s] <=` statement).

Top-20 slow-corner violating paths (start/end list of the nom_slow max.rpt), slack in ns:
1 arg[1] -> instr[15] -3.431131 (sm1); 2 arg[1] -> arg[4] -3.362191 (sm1); 3 arg[1] -> instr[13]
-3.290257 (sm1); 4 arg[1] -> arg[0] -3.163608 (sm1); 5 in_base[3] -> arg[4] -3.112696 (sm0);
6 in_base[3] -> fld[0] -3.044182 (sm0); 7 in_base[3] -> instr[15] -2.947587 (sm0); 8 in_base[3] ->
instr[13] -2.945022 (sm0); 9 in_base[3] -> arg[6] -2.924535 (sm0); 10 in_base[3] -> arg[0] -2.853629
(sm0); 11 arg[1] -> fld[1] -2.833154 (sm1); 12 arg[1] -> arg[6] -2.824642 (sm1); 13 arg[1] -> fld[0]
-2.781245 (sm1); 14 in_base[3] -> arg[7] -2.773844 (sm0); 15 in_base[3] -> fld[1] -2.715254 (sm0);
16 in_base[3] -> arg[5] -2.653803 (sm0); 17 in_base[3] -> fld[4] -2.259172 (sm0); 18 arg[1] ->
arg[5] -2.064946 (sm1); 19 in_base[3] -> fld[3] -1.778705 (sm0); 20 in_base[3] -> fld[2] -1.775062
(sm0). Names abbreviated: `core.g_sm[s].u.<name>_sg13cmos5l_dfrbpq_1_Q`, s = 1 for sm1, 0 for sm0.

- Start at instr_r: paths 1-4, 11-13 and 18 (8 paths) start at `instr_r[1]` bit 1. The other 12
  start at `pinctrl[0][23]`.
- End at instr_r: all 20 end at a bit of `instr_r[0]` or `instr_r[1]`.
- Through the fetch mux: not checked. Only path 1 is printed in full, and its cell names do not
  identify the imem mux cells; paths 2-20 lie beyond the first 40000 bytes of max.rpt (not checked,
  per the rule in Decision).

Prediction (no top-20 path passes through instr_r or the imem fetch mux): missed; all 20 end at
instr_r and 8 start there. `falsified_if` met: 8 of the top 20 start at instr_r, which meets its wording
directly; the 20 that end at instr_r also count under "How such a path is judged" in Decision.

Status refuted (2026-12-18). As the Decision states, D-003 is reverted in the following commit; that
revert is in preparation and not yet committed. D-003 becomes `reverted` once that commit exists.

Correction 2026-12-18 (decision-auditor on cc651ec): "that revert is in preparation and not yet
committed" is false. The revert is commit cc651ec ("Take the registered instruction fetch back
out (D-008 revert rule)", trailers `Decision: D-008` and `Decision: D-003`), the same commit that
added this Outcome. `git show --stat cc651ec` lists `src/loom_core.v` and `src/loom_sm.v`;
`git diff 62a9664^ cc651ec -- src/loom_sm.v` is empty, and `git diff 62a9664^ cc651ec -- src/loom_core.v`
shows only the D-004 synchronizer (`ext_s1`/`ext_s2`), no `instr_r`. D-003 is `reverted` as of
cc651ec.

## Audit
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minor on this record: anonymous instance names. Other minors on D-001, D-002, D-003, D-004, D-005, D-009.
2026-12-17 research-reviewer APPROVE on bb8c7f6, with minor findings (see 'How such a path is judged (added 2026-12-17, research-reviewer on bb8c7f6)' in Decision).
2026-12-18 decision-auditor REJECT on cc651ec (Outcomes of D-004..D-008 from run 50216780292): refuted confirmed; finding on this record: the Outcome says the revert is not yet committed, but cc651ec carries it (Correction 2026-12-18 in Outcome). Other findings on D-003, D-004, D-005, D-007.
