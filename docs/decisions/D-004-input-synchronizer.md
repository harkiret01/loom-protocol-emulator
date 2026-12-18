---
id: D-004
title: Two-flop synchronizer on every input pad (outside levels seen two clocks late)
status: accepted
date: 2026-12-17
commits: [60f143c, c8dcf79, bb8c7f6, 3cc0876, 41febfc, c8ee076]
sources: [P7, P9, P1]
metric: slow-corner worst-path startpoint (nom_slow_1p08V_125C max.rpt / checks.rpt) and timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48198015937 (62a9664) - worst slow-corner path starts at input port uio_in[2], ends at _42911_, arrival 23.763229 ns, WS -6.554932782100185 ns; a path from uio_in[3] to _42902_ is also in max.rpt
predicted: no slow-corner setup path from a ui_in or uio_in port into SM or host-port logic; every ui_in/uio_in path ends at the first synchronizer flop (ext_s1, or sck_s/cs_s/mosi_s in loom_hostspi for ui_in[0..2]). rst_n is not synchronized and is outside this prediction
falsified_if: a reported slow-corner violating path starts at a ui_in or uio_in port and ends past the first synchronizer flop (a path from rst_n does not count: D-004 does not synchronize rst_n)
---
## Context
In run 48198015937 the worst slow-corner setup path starts at input port uio_in[2] (input external
delay 3.32 ns from base.sdc, then buffer input6, mux2 _24660_ and the SM logic cone) and ends at
_42911_ with slack -6.554933 ns. Loom's pins are asynchronous to `clk`. P7: inputs asynchronous to
the clock need a two-flop synchronizer; logic or wire delay between the first and second flop
subtracts from the resolution time; an asynchronous edge appears at the output one or two cycles
later; synchronizing a multi-bit value bit by bit can give a mix of old and new bits (handshakes and
Gray codes are the remedy). P9: any added latency must be fixed, documented in the ISA and
modelled cycle for cycle.

In the RTL no logic sits between the two flops: `ext_s1 <= pin_ext; ext_s2 <= ext_s1;` in
`src/loom_core.v` (ext_s1 -> ext_s2 direct). ui_in[0..2] also go to the host port
(`src/project.v`), which already had its own synchronizers (`sck_s`, `cs_s`, `mosi_s` in
`src/loom_hostspi.v`).

**rst_n is not synchronized.** It is an input port like the pads: run 48198015937 logs
"Setting input delay to: 3.32" for the design, and LibreLane's base.sdc applies `set_input_delay`
to all inputs except `clk` (`set_input_delay ... $all_inputs_wo_clk_rst`, where the lines that would
remove a reset port are commented out; checked in the base.sdc of librelane 3.1.0rc1). It feeds logic directly: `src/project.v` passes `rst_n` to `loom_core`
and `loom_hostspi`, and `src/loom_core.v` uses `!rst_n` in `pc_d`, `fresh` and `instr_r` and as the
synchronous reset of the pin latches and SM registers (`if (!rst_n)` in `always @(posedge clk)`;
likewise `src/loom_sm.v` and `src/loom_hostspi.v`). D-004 adds no flops on it.
Tiny Tapeout's documentation does not say that rst_n is synchronized to clk before it reaches a
project. https://tinytapeout.com/specs/gpio/ and https://tinytapeout.com/specs/clock/ (read
2026-12-17) say "Internally, both the `clk` and `rst_n` pins are handled like any other input
pins"; https://tinytapeout.com/hdl/important (read 2026-12-17) gives only "reset_n - low to reset".
None of the three mentions a reset synchronizer. So whether rst_n is synchronized could not be
confirmed, and Loom must assume it is not.
Risk: STA times rst_n as if it changed 3.32 ns after a clock edge. If the outside world releases
rst_n near a clock edge, flops it reaches through different delays can leave reset in different
clocks, or go metastable, so the SMs and the host port could start out of step. A reset
synchronizer (assert at once, release through two flops) would be a separate decision with its own
record; it is not part of D-004.

Resolution time of the synchronizer (P7: delay between the flops subtracts from it). Estimate
S = Tc - t_cq - t_setup at Tc = 16.6 ns (`CLOCK_PERIOD` in `src/config.json`), using the flop the
flow used: run 48198015937 maps all 1779 `$_DFF_PN0_` flops to `sg13cmos5l_dfrbpq_1`. Values from
the cell in `sg13cmos5l_stdcell_slow_1p08V_125C.lib` (time unit 1 ns; nom 1.08 V, 125 C), table
entries read directly, no interpolation, each chosen on the pessimistic side:
- t_cq: CLK -> Q (`rising_edge`), table TIMING_DELAY_7x7ds1 (index_1 input_net_transition,
  index_2 total_output_net_capacitance), entry index_1 = 0.174 ns (first index above the 0.15 ns
  clock transition set by base.sdc; the leaf clock slew printed at _42887_/CLK in the same run is
  0.053804 ns), index_2 = 0.0234 pF (first index above the one D pin ext_s1 drives, 0.00134516 pF):
  cell_rise 0.422251 ns, cell_fall 0.409041 ns; t_cq = 0.422251 ns.
- t_setup: D `setup_rising`, table CONSTRAINT_4x4 (index_1 constrained_pin_transition, index_2
  related_pin_transition), entry index_1 = 0.51636 ns (first index above the Q rise transition
  0.159419 ns at the t_cq entry), index_2 = 0.0186 ns (lowest clock slew; setup falls as clock slew
  rises): rise_constraint 0.39659 ns, fall_constraint 0.404077 ns; t_setup = 0.404077 ns.
- S = 16.6 - 0.422251 - 0.404077 = 15.773672 ns; with the 0.25 ns clock uncertainty from base.sdc,
  15.523672 ns. Clock skew between the two flops and any delay cell on ext_s1 -> ext_s2 reduce it
  further and are not in this estimate.
"Nothing between the flops" holds for the RTL only. Hold repair can insert delay cells on a direct
flop-to-flop path such as ext_s1 -> ext_s2: in run 48198015937 ResizerTimingPostCTS
(`repair_timing -hold`, hold margin 0.1 ns) found 1585 endpoints with hold violations and
"Inserted 1682 hold buffers". Whether any land on ext_s1 -> ext_s2 can be read only from the next
run's netlist or timing reports.
The liberty file gives no metastability time constant (tau) or window, and none of the papers in
`docs/research/papers.md` gives one for this process, so MTBF was not computed.

The same commit as the RTL, c8dcf79, also changed the model so that a pin the chip drives
(`uo_out`, `uio` with `oe` set) reads its output latch (`Loom._seen` in `loom/model.py`: `pin_out`
instead of the resolved `level`), as docs/ISA.md and the RTL already said. This fixed a model/RTL
mismatch that predates D-004 (a device pulling such a pin low made them disagree); source:
`git show c8dcf79 -- loom/model.py` and the c8dcf79 message.
Correction 2026-12-17 (decision-auditor on bb8c7f6): "the same commit as the RTL, c8dcf79" above
is wrong. The synchronizer RTL (`ext_s1`/`ext_s2` in `src/loom_core.v`) and the model's `ext_hist`
are in 60f143c (`git show --stat 60f143c`: `src/loom_core.v`, `loom/model.py`, `src/config.json`
among others). c8dcf79 touched no file under `src/`; in `loom/model.py` it changed only the
`_seen` line (`level` -> `pin_out`) and its docstring (`git show --stat c8dcf79`,
`git show c8dcf79 -- loom/model.py`).

Later model changes under this decision (added 2026-12-17; the 41febfc bullet, added 2026-12-18,
changes the comparison harness and ISA text, not the model):
- bb8c7f6 added `Loom.level_reg()` in `loom/model.py`, the model of register `0x43` (the pins as
  the SMs saw them in the clock just simulated); `tb/compare.py` gained a `("level",)` host op
  that reads `0x43` on the RTL and compares it with `level_reg()`
  (`git show bb8c7f6 -- loom/model.py tb/compare.py`). Test:
  `tb/test_input_sync.py::test_level_register_shows_outside_levels_two_clocks_late_rtl`.
- 3cc0876 (`Decision: D-004`):
  loom-reviewer on bb8c7f6 found (major) that model and silicon disagreed for a `uio` pin read
  within 2 clocks of its release, because a `uio` pad carries the chip's own drive and the real
  synchronizer samples that pad. Changes (`git show 3cc0876 -- loom/model.py tb/compare.py src/loom_core.v docs/ISA.md`):
  `Loom._ext` returns `self.level` (the resolved pad level: a device pulling low wins, else the
  pull-up, else the chip's drive) instead of only the outside devices' drive; `tb/compare.py`
  feeds the core `lm.level` as the pad level; `docs/ISA.md` "Input synchronization" adds "A `uio`
  pad carries the chip's own drive too, so for two clocks after a program clears a direction bit,
  the pin still reads the level the chip was driving."; `src/loom_core.v` changes only the comment
  on `pin_ext`. Tests: `tests/test_audit_spec.py::test_audit_open_drain_idiom` updated to this
  rule (one clock after release the pin reads 0, three clocks after it reads 1); new
  `tb/test_input_sync.py::test_released_uio_pin_reads_own_drive_for_two_clocks_rtl`. Both passed
  on the working tree (`python3 -m pytest -p no:cacheprovider -q <the two tests>`: "2 passed",
  2026-12-17).
  Correction 2026-12-18 (decision-auditor and research-reviewer on 3cc0876): this bullet began
  "Working tree on top of bb8c7f6 (not yet committed; its commit carries `Decision: D-004`)" and
  cited "`git diff` of the working tree". That was stale: the changes are in 3cc0876
  (`git show --stat 3cc0876`: `loom/model.py`, `tb/compare.py`, `src/loom_core.v`, `docs/ISA.md`,
  `tests/test_audit_spec.py`, `tb/test_input_sync.py` among others); the test run above was on the
  working tree before that commit.
  Source of "a `uio` pad carries the chip's own drive" (added 2026-12-18): the pad behaviour.
  `uio_in` is the output of the pad's input buffer, which senses the level on the wire whoever
  drives it, the chip included. No Tiny Tapeout document was found that states this for the IHP
  chip. The GPIO page (GitHub repository TinyTapeout/tinytapeout_www,
  `content/specs/gpio/_index.md`, fetched 2026-12-18 from raw.githubusercontent.com, branch main)
  lists `uio[7:0]` as "Bidir", describes the chip that uses the `sky130_ef_io_gpiov2_pad` pads, and
  does not say what `uio_in` reads while the chip drives the pin. research-reviewer on 3cc0876
  noted that the rule has no cited source and that the pull-up rise time is not modelled.
- 41febfc (`Decision: D-004`), answering the verification-auditor blocker on 3cc0876 (REJECT;
  as given in the 41febfc message): every setup clock fed the core ext = 0xFFFFFF and the model's
  synchronizer started from the same all-ones, so a pin the host drove low before the run and the
  program released in its first instruction read 1, 0, 1 in the model and the comparison instead
  of 0, 0, 1 (its own drive for two clocks, then the pull-up); the failing test was
  `tb/test_audit_sync.py::test_audit_run_start_released_pin_reads_own_drive_rtl` (added in
  98196cd). Changes (`git show 41febfc`): in `tb/compare.py`, `Harness.start_lines()` ends the
  setup with two idle clocks and the enable write carrying the pad levels (`lm.level`: pins the
  host set, devices attached) and starts the model's synchronizer from them (`lm.settle()` replaces
  `lm.settle(ext=0xFFFFFF)`); `Harness.run` calls it. In `tb/test_audit_corners.py`,
  `RestartHarness.run_with_ctrl` calls `start_lines` and feeds the pad levels every clock of its
  run instead of 0xFFFFFF. `docs/ISA.md` "Input synchronization" states the released-pin rule
  precisely (an undriven pin reads the pad as it was two clocks earlier; driven for fewer than two
  clocks, the older pad level shows through; a device pulling the pad low against the chip's 1
  reads 0; the model treats the pad as settling within the clock, while on a board a released line
  rises through its pull-up and the bus capacitance, which can take several clocks at 60 MHz), and
  the same-cycle rules add that a host write to PIN_OUT (`0x40`) or PIN_OE (`0x41`) replaces the
  whole register, so an SM pin or direction write in the same clock is lost. No change to `src/` or
  `loom/model.py`. The 41febfc message reports that the failing test now passes. 477b899 (test
  only, no trailer) makes `SyncHarness.run` in `tb/test_audit_sync.py` use `start_lines`.
  Correction 2026-12-18 (decision-auditor on cc651ec): the bullet above quotes ISA wording that
  c8ee076 replaced ("a host write to PIN_OUT (`0x40`) or PIN_OE (`0x41`) replaces the whole
  register, so an SM pin or direction write in the same clock is lost"). Since c8ee076
  (`git show c8ee076 -- docs/ISA.md`) `docs/ISA.md` says: "A host write to PIN_OUT (`0x40`) replaces
  the whole output latch, so an SM pin write in the same clock is lost; a host write to PIN_OE
  (`0x41`) does the same to SM direction writes. Each host write leaves the other register's SM
  writes alone." c8ee076 changed only that line of `docs/ISA.md` and no file under `src/` or
  `loom/model.py`.

## Decision
ISA change (`docs/ISA.md`, "Input synchronization"; register `0x43` note): every input pad passes
through two flip-flops before anything reads it. A level driven from outside reaches the SMs
(`in`, `mov ... pins`, `wait`, `jmp pin`, `wait match`) and the host pin-level register (`0x43`) two
clocks after the clock edge that first samples it (`ext_s1`), which is one to two clock periods
after the pad itself changes. Pins the chip drives itself (`uo_out`, and `uio` pins with `oe`=1)
are seen in the same clock from the output latch. rst_n is not covered (see Context).
- RTL: `src/loom_core.v`, `ext_s1`/`ext_s2` (24 bits each, no reset) sampling `pin_ext`; `level`
  takes `ext_s2` for `ui_in` and for `uio` with `oe`=0.
- Model: `loom/model.py`, `ext_hist` (two-entry history) and `settle()`.
This is a visible-cycle change made on purpose, not a retiming (P1 row in `docs/research/papers.md`).

Latency (P7): in the model and the RTL the latency is exactly two clocks after the clock edge that
first samples the pad (`ext_s1`). Relative to an asynchronous change on the pad itself it is
uncertain by one clock: one to two clock periods, depending on where the change falls in the
clock period.

Multi-pin reads (P7): each pad bit is synchronized on its own. When several input pins change at
about the same time, a read of more than one pin (`in pins` with n > 1, `mov ... pins`,
`wait match`, register `0x43`) can see a mix of old and new levels for one clock. Loom's protocols
are serial (one data pin sampled per clock); a parallel bus must be sampled after it has settled.
Correction 2026-12-17: an earlier version said here that `docs/ISA.md` was still being updated to
state both points and was not yet committed. That was stale: "Input synchronization" in c8dcf79
already states the one-clock uncertainty and the bit-by-bit mix (`git show c8dcf79 -- docs/ISA.md`).

Ships in one commit and one GDS run together with D-005, D-006 and D-007; their effects on timing,
area and wirelength cannot be separated in that run.

Revised 2026-12-17 (second review, before any GDS run of the change): `predicted` and
`falsified_if` narrowed from "an input port" to ui_in/uio_in, because rst_n is an input port that
D-004 does not synchronize; the Decision's latency wording made to match the rule above.

## Alternatives rejected
None recorded. The two flops sit directly on the pad levels with nothing between them (P7: logic
or wire between them subtracts from the resolution time).

## Outcome
Run 50216780292 (commit a2c7945, 2026-12-18). Conclusion failure: the only error in the log is
LibreLane's deferred "Setup violations found in the following corners: * nom_slow_1p08V_125C".
Baseline run 48198015937 (62a9664).
Shared run: D-004, D-005, D-006, D-007 and D-008 shipped in this run together with D-010 (a
program change, no file under `src/`). The design inputs that changed since 62a9664 are
`src/config.json`, `src/loom_core.v` and `.github/workflows/gds.yaml`
(`git diff --stat 62a9664 a2c7945 -- src/ info.yaml .github/workflows/gds.yaml`). Their effects on
timing, area and wirelength cannot be separated; this Outcome reports only what this record's own
metric shows and claims no share of the slack change.

Commands: `gh run view 50216780292 -R harkiret01/loom-protocol-emulator --log > /tmp/run_50216780292.log`;
`python3 scripts/gds_summary.py /tmp/run_50216780292.log --paths 20` (working tree on b3eac7d,
whose only change to the script is the regex that finds the start/end list);
`grep -c -E 'Startpoint: (ui_in|uio_in|rst_n)' /tmp/run_50216780292.log`; the
`57-openroad-stapostpnr/summary.rpt` table printed by the diagnostics step.

Measured:
- Startpoints: the grep finds 0 Startpoint lines naming ui_in, uio_in or rst_n (of 24 Startpoint
  lines in the log). The 20 paths of the start/end list start at
  `core.g_sm[1].u.arg[1]_sg13cmos5l_dfrbpq_1_Q` (8 paths) or
  `core.g_sm[0].u.in_base[3]_sg13cmos5l_dfrbpq_1_Q` (12 paths), both flops.
- summary.rpt, row nom_slow_1p08V_125C: Setup WS -3.4311, reg-to-reg Setup WS -3.4311, Setup TNS
  -70.5093, Setup Vios 32, reg-to-reg Setup Vios 32 (the printed column headers are cut to
  "Reg-to-…"; read as in D-003's Outcome). All 32 violating endpoints are reg-to-reg, so no violating
  path starts at an input port. Baseline row (run 48198015937): 52 violations, 15 reg-to-reg.
- timing__setup__ws__corner:nom_slow_1p08V_125C -3.4311310319667636 (baseline -6.554932782100185).
- Synthesis lint: "Bits of signal are not used: 'ext_s2'[15:8]" (the uo_out pins, which the chip
  drives). sg13cmos5l_dfrbpq_1 in the last Yosys stat block: 1805 (baseline 1779).
- Not readable from the log: whether hold repair put delay cells between ext_s1 and ext_s2.
  ResizerTimingPostCTS: "[INFO RSZ-0046] Found 1654 endpoints with hold violations.",
  "[INFO RSZ-0032] Inserted 1788 hold buffers."; post-GRT: "[INFO RSZ-0033] No hold violations
  found." The log does not say where the hold buffers sit.
  Correction 2026-12-18 (decision-auditor on cc651ec): the bullet above is wrong; the log does show
  hold repair on ext_s1 -> ext_s2. The ResizerTimingPostCTS `repair_timing -hold` table in
  `/tmp/run_50216780292.log` (lines 35575-35918) names `core.ext_s2[22]_sg13cmos5l_dfrbpq_1_Q/D` as
  the worst hold endpoint at iteration 0 (WNS -0.152, TNS -67.630),
  `core.ext_s2[17]_sg13cmos5l_dfrbpq_1_Q/D` at iteration 10 (WNS -0.126, 9 buffers so far), and
  `core.ext_s2[3]_sg13cmos5l_dfrbpq_1_Q/D` in the `final` row (WNS 0.100, the 0.1 ns hold margin;
  1788 buffers). The only driver of `ext_s2[k]` in the RTL is `ext_s1[k]` (`src/loom_core.v`), so
  these are ext_s1 -> ext_s2 paths. Resized 0 and Cloned Gates 0 in all 168 rows of the table
  (`sed -n '35575,35918p' /tmp/run_50216780292.log | grep -E 'Z +([0-9]+|final) \|'`), so the
  hold delay added on these paths came from inserted hold buffers. Which buffer sits on which
  ext_s2 bit, and its delay, is not printed; the resolution-time estimate S in Context
  (15.523672 ns) is reduced by that delay, by an amount the log does not give.

Prediction: met for every violating slow-corner path (none starts at ui_in or uio_in: 0 such
Startpoint lines, 32 of 32 violations reg-to-reg). Non-violating input paths are not reported in the
log and were not checked. `falsified_if` not met. Status stays accepted until decision-auditor
re-measures it.

## Audit
2026-12-17 research-reviewer REJECT on 60f143c.
2026-12-17 decision-auditor APPROVE on c8dcf79 (decision log D-001..D-009): minors on this record: rst_n versus `predicted`; a stale sentence; the model `_seen` change unrecorded. Other minors on D-001, D-002, D-003, D-005, D-008, D-009.
2026-12-17 research-reviewer REJECT on c8dcf79.
2026-12-17 research-reviewer APPROVE on bb8c7f6, with minor findings.
2026-12-18 decision-auditor REJECT on bb8c7f6: minors on this record: `level_reg` unrecorded; wrong commit reference. Major on D-002; other minors on D-010.
2026-12-18 decision-auditor APPROVE on 3cc0876: minors: D-004 'not yet committed' wording stale (Correction 2026-12-18 in Context); Audit sections incomplete. Other minor on D-002.
2026-12-18 research-reviewer APPROVE on 3cc0876: minors on this record: stale bullet; the uio own-drive rule has no cited source and the pull-up rise time is not modelled (docs/ISA.md states the rise-time caveat since 41febfc; source note added to Context 2026-12-18).
2026-12-18 decision-auditor REJECT on cc651ec (Outcomes of D-004..D-008 from run 50216780292): status stays accepted; cannot be verified from a shared run, and only violating paths are reported (the prediction covers every ui_in/uio_in path). Findings on this record: hold repair on ext_s1 -> ext_s2 is readable from the log (ResizerTimingPostCTS rows name ext_s2[22], ext_s2[17], ext_s2[3] /D; Resized and Cloned 0); the 41febfc bullet quotes ISA wording c8ee076 replaced (both: dated corrections 2026-12-18). Other findings on D-003, D-005, D-007, D-008.
2026-12-18 decision-auditor REJECT on 4e3c212: minor on this record: `commits` lacked c8ee076, which carries `Decision: D-004` and changes docs/ISA.md (`git show --stat c8ee076`; added). Major on D-009 (`exit 0` half unrecorded; D-012 written); minor on D-011 (`predicted` not marked back-filled).
