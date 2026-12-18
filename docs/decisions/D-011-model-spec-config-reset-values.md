---
id: D-011
title: Model and spec state the configuration reset values the RTL has
status: accepted
date: 2026-12-18
commits: [4e3c212]
sources: []
metric: tb/test_audit_fetch.py::test_audit_config_reset_values_rtl[power_on] and [mid_run_reset] (pass/fail), and the pass count of `python3 -m pytest -q tests tb`
baseline: both cases fail on 9819f91 (cc651ec plus the audit tests, a33353e cherry-picked) - [power_on] "cycle 0: pin_out: model 0x10000 rtl 0x0", [mid_run_reset] "cycle 6: pin_out: model 0x10000 rtl 0x0" (exported copy of HEAD, `python3 -m pytest -p no:cacheprovider -q tb/test_audit_fetch.py -k config_reset`, "2 failed", 2026-12-18)
predicted: both cases pass, and every other test in tests/ and tb/ still passes (516 passed with the working-tree change, 2026-12-18); no change to src/, so cells and timing unchanged. Back-filled: the change and the 516-pass run existed before this field was written, so this record cannot become verified
falsified_if: either case fails, or any other model/RTL test fails with the new reset configuration
---
## Context
verification-auditor on cc651ec (REJECT, blocker) added `tb/test_audit_fetch.py` (commit a33353e
on branch `audit/fetch-cc651ec`, cherry-picked to main as 9819f91; `git diff a33353e 9819f91 --
tb/test_audit_fetch.py test/test_audit.py` is empty). `test_audit_config_reset_values_rtl` enables
SM 0 after power-on, or after a mid-run rst_n pulse, without writing its configuration, and runs
`set pins, 1`. The model drove pin 16; the RTL drove no pin.

Cause: `loom/model.py` `SM.cfg` defaulted to `SMConfig()`, whose pin fields are bases 16 and
counts 1 (`out_base`, `set_base`, `in_base`, `sideset_base`, `jmp_pin` 16; `out_count`,
`set_count` 1). `Loom()` and `Loom.hw_reset()` (D-009) build SMs that way. `src/loom_core.v`, on
rst_n low, sets `clkdiv <= 1; pinctrl <= 0; execctrl <= 25'h0007C00; shiftctrl <= 29'h0008203;
crcpoly <= 0; mmask <= 0; mval <= 0` (lines 104-105 of the working tree). The mismatch predates
cc651ec: `SMConfig` defaults of 16 and `default_factory=SMConfig` are in ecd0b7f (the model's first
commit), and `pinctrl[j] <= 0` is in 510c66a (the RTL's first commit). `docs/ISA.md` gave no reset
values. The `[mid_run_reset]` failure meets D-009's `falsified_if` (D-009 Outcome, 2026-12-18).

Measurements (2026-12-18): on an exported copy of 9819f91 (`git archive HEAD`),
`python3 -m pytest -p no:cacheprovider -q tb/test_audit_fetch.py -k config_reset` gives
"2 failed" with the two messages in `baseline`. In the repository with the working-tree change,
`python3 -m pytest -p no:cacheprovider -q tests tb -k config_reset` gives "2 passed, 514
deselected", and `python3 -m pytest -p no:cacheprovider -q tests tb` gives "516 passed". The
change was written before this record, so the `predicted` pass results are back-filled. Only the
reviewers' reruns on the commit test them.

## Decision
The RTL's reset values are the reference; the model and the spec are changed to state them. No
change to `src/`.
- `loom/model.py` (working tree): new `reset_config()` returns `SMConfig` with `out_base`,
  `out_count`, `set_base`, `set_count`, `in_base`, `sideset_base`, `jmp_pin` 0 (the rest of
  `SMConfig`'s defaults already equal the RTL reset values: clkdiv 1, wrap_target 0, wrap 31, shifts
  right, thresholds 32, CRC off, match 0). `SM.cfg` defaults to `reset_config()`, so `Loom()` and
  `Loom.hw_reset()` both give it. `SMConfig()`'s own defaults stay as a convenience for
  `Loom.configure()`, which the host then writes.
- `docs/ISA.md` (working tree): a "Reset values" paragraph (CLKDIV 1, PINCTRL 0, EXECCTRL 0x0007C00,
  SHIFTCTRL 0x0008203, CRC_POLY, MATCH_MASK, MATCH_VALUE 0; CTRL disabled; pin latches, directions
  and IRQ flags 0; instruction memory kept; an SM enabled without configuration drives nothing
  through `set pins`/`out pins`).
- `docs/ISA.md` (working tree): an "Instruction memory writes while running" paragraph: a host
  write to the word an SM is about to issue takes effect from that SM's next issue; an instruction
  issuing in the clock of the write is the old word. This answers the auditor's minor finding on
  cc651ec that the spec did not say this; it states the behaviour `tb/test_rtl.py::test_imem_write_at_pc_rtl`
  and the audit tests already check.

## Alternatives rejected
- Change the RTL reset values to the model's `SMConfig()` defaults (bases 16, counts 1): an SM
  enabled before configuration would then drive a uio pin after reset.

## Outcome

## Audit
2026-12-18 decision-auditor REJECT on 4e3c212: minor on this record: `predicted` did not say it was back-filled (the change and the 516-pass run came first), so it could be read as verifiable (front matter now says so). Major on D-009 (`exit 0` half unrecorded; D-012 written); minor on D-004 (`commits` lacks c8ee076).
2026-12-18 decision-auditor REJECT on a40ea5e (format only: gate not run on the caller's instruction; no blocker or major in the log) with minors (a) D-012 Context said the build's only error was "Process completed with exit code 1." while the log also has LibreLane ERROR lines 40209-40217 (dated correction in D-012 Context), (b) D-009 Outcome said D-011 "supersedes" its model half with no `supersedes:` field in any record (dated correction in D-009 Outcome: D-011 replaces the model half's behaviour).
2026-12-18 decision-auditor APPROVE on a40ea5e after running the gate itself (all checks pass, rtl_compare 664/664, chip 17/17, coverage 84/84); minors (a), (b) non-blocking, corrected in this follow-up.
