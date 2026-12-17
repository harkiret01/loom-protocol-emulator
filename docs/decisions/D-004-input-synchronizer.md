---
id: D-004
title: Two-flop synchronizer on every input pad (outside levels seen two clocks late)
status: proposed
date: 2026-12-17
commits: []
sources: [P7, P9, P1]
metric: slow-corner worst-path startpoint (nom_slow_1p08V_125C max.rpt / checks.rpt) and timing__setup__ws__corner:nom_slow_1p08V_125C
baseline: run 48198015937 (62a9664) - worst slow-corner path starts at input port uio_in[2], ends at _42911_, arrival 23.763229 ns, WS -6.554932782100185 ns; a path from uio_in[3] to _42902_ is also in max.rpt
predicted: no slow-corner setup path from an input port into SM logic; input ports end at the first synchronizer flop
falsified_if: a reported slow-corner violating path starts at a ui_in/uio_in port and ends past the synchronizer flops
---
## Context
In run 48198015937 the worst slow-corner setup path starts at input port uio_in[2] (input external
delay 3.32 ns from base.sdc, then buffer input6, mux2 _24660_ and the SM logic cone) and ends at
_42911_ with slack -6.554933 ns. Loom's pins are asynchronous to `clk`. P7: asynchronous inputs need
a two-flop synchronizer, and logic before the first flop defeats it. P9: any added latency must be
fixed, documented in the ISA and modelled cycle for cycle.

## Decision
ISA change (`docs/ISA.md`, "Input synchronization"; register `0x43` note): every input pad passes
through two flip-flops before anything reads it. A level driven from outside reaches the SMs
(`in`, `mov ... pins`, `wait`, `jmp pin`, `wait match`) and the host pin-level register (`0x43`) two
clocks after it appears on the pad. Pins the chip drives itself (`uo_out`, and `uio` pins with
`oe`=1) are seen in the same clock from the output latch.
- RTL: `src/loom_core.v`, `ext_s1`/`ext_s2` (24 bits each, no reset) sampling `pin_ext`; `level`
  takes `ext_s2` for `ui_in` and for `uio` with `oe`=0.
- Model: `loom/model.py`, `ext_hist` (two-entry history) and `settle()`.
This is a visible-cycle change made on purpose, not a retiming (P1 row in `docs/research/papers.md`).

Ships in one commit and one GDS run together with D-005, D-006 and D-007; their effects on timing,
area and wirelength cannot be separated in that run.

## Alternatives rejected
None recorded beyond the synchronizer placement: the two flops sit directly on the pad levels with
no logic before the first flop (P7).

## Outcome

## Audit
