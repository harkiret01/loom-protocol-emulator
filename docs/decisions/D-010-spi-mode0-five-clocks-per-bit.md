---
id: D-010
title: SPI mode 0 program - 5 clocks per bit (12 MHz SCK) so MISO is read after the synchronizer
status: accepted
date: 2026-12-17
commits: [bb8c7f6]
sources: []
metric: tests/test_fastest_rates.py::test_spi_mode0_clkdiv1_12mhz and tb/test_rtl.py::test_spi_rtl[1] (pass/fail)
baseline: the c8dcf79 program (programs/spi_mode0.loom, 2 words, 4 clocks per bit) fails both - SpiTarget replying 9F 12 34 AB CD returns CF 89 1A 55 E6 (test_fastest_rates) and 9F 12 34 AB returns CF 89 1A 55 (test_spi_rtl[1]); test_spi_rtl[2] passes; rerun 2026-12-17 in a scratch copy under /tmp with the working tree and the c8dcf79 program
predicted: both tests pass with the 3-word, 5-clock program; SCK rising edges 5 clocks apart at clkdiv 1 (12 MHz at 60 MHz)
falsified_if: either test fails with the new program, or a board test at 12 MHz SCK reads MISO shifted by a bit
---
## Context
D-004 puts two flops on every input pad, so a level driven from outside is seen two clocks after
the clock edge that first samples it (`docs/ISA.md`, "Input synchronization"). The c8dcf79
`programs/spi_mode0.loom` is two instructions, 4 clocks per bit:
`out pins, 1 side 0 [1]` (SCK low, MOSI changes) and `in pins, 1 side 1 [1]` (SCK high). Its `in`
runs 2 clocks after SCK falls; before D-004 that read the MISO pad as it was 2 clocks after the
fall. With D-004 the same `in` sees the pad as it was at the fall itself, before the target has
shifted out its next bit, so every byte is read one bit late.

loom-reviewer found this on c8dcf79: at clkdiv 1, SpiTarget replying 9F 12 34 AB CD returned
CF 89 1A 55 E6 (each byte is the reply shifted right by one bit, with the previous bit in front);
at clkdiv 2 it worked.

Baseline rerun (2026-12-17): the repository's files copied to `/tmp/d010_base`, with
`programs/spi_mode0.loom` replaced by `git show c8dcf79:programs/spi_mode0.loom` (the repository
itself not touched), then
`python3 -m pytest -p no:cacheprovider -q tests/test_fastest_rates.py::test_spi_mode0_clkdiv1_12mhz tb/test_rtl.py::test_spi_rtl`:
"2 failed, 1 passed". test_fastest_rates got [207, 137, 26, 85, 230] (CF 89 1A 55 E6) for
[159, 18, 52, 171, 205]; test_spi_rtl[1] got [207, 137, 26, 85] for [159, 18, 52, 171];
test_spi_rtl[2] passed. The same command in the repository with the new program: "3 passed".

## Decision
`programs/spi_mode0.loom` (working tree), 3 words, 5 clocks per bit (2 low, 3 high):
```
out pins, 1   side 0 [1]   ; MOSI changes while SCK is low
nop           side 1 [1]   ; SCK rises: the target samples MOSI
in pins, 1    side 1       ; MISO as it was 2 clocks after SCK fell
```
`in` runs 4 clocks after SCK falls and, through the synchronizer, sees the MISO pad as it was
2 clocks after the fall: the same margin the old program had before D-004.
- `docs/protocols.md`: spi_mode0 3 words, fastest rate 15 MHz -> 12 MHz SCK (5 clocks per bit);
  `spi_mode0` + `i2c` 24 -> 25 words (3 + 22).
- `docs/ISA.md` (working tree): a "Round trip" paragraph says an answer to an output edge is
  visible to the instruction issued 3 clocks after the one that made the edge, and that
  `spi_mode0` reads MISO 4 clocks after it lowers SCK. This text change to a guarded file is
  covered by this record; behaviour is unchanged (it restates D-004's two clocks plus one for the
  output latch and the device).
- Tests: `tests/test_fastest_rates.py` (new: every protocol at the fastest rate `docs/protocols.md`
  gives, at clkdiv 1; the SPI test also checks SCK rising edges 5 clocks apart);
  `tb/test_rtl.py::test_spi_rtl` parametrized over clkdiv 1 and 2 (was clkdiv 2 only).
No change to `src/` or `loom/model.py` for this decision.

Corrections 2026-12-17 (decision-auditor on bb8c7f6; each checked against the files):
- "(working tree)" above is stale: `programs/spi_mode0.loom`, the `docs/ISA.md` "Round trip"
  paragraph, `docs/protocols.md`, `tests/test_fastest_rates.py` and the `tb/test_rtl.py` change
  were committed in bb8c7f6 (`git show --stat bb8c7f6`).
- "every protocol at the fastest rate" overclaims. `tests/test_fastest_rates.py` runs three
  programs at clkdiv 1 on the model: `spi_mode0` (`test_spi_mode0_clkdiv1_12mhz`), `uart_rx`
  (`test_uart_rx_clkdiv1_7_5_mbaud`) and `i2c` (`test_i2c_clkdiv1`). On the model, `nrzi_rx` and
  `nrzi_tx` run at clkdiv 1 (the default, `clkdiv: int = 1` in `loom/model.py`) in
  `tests/test_protocols.py::test_nrzi_bit_stuffing_receive` and
  `::test_nrzi_bit_stuffing_transmit_matches_usb_line_coding`. No test runs `uart_tx` at clkdiv 1
  (clkdiv 3 and 2 in `tests/test_protocols.py`, 2 in `tb/test_rtl.py`, 4 in
  `tests/test_board_driver.py`). On the RTL, the protocol tests that run at clkdiv 1 are
  `tb/test_rtl.py::test_spi_rtl[1]` and `::test_i2c_rtl` (no clkdiv given, so 1). Not protocol
  runs but at clkdiv 1 on the RTL: `nrzi_tx`/`nrzi_rx` in the stuffing-counter tests of
  `tb/test_rtl.py`, and a `nrzi_tx` -> `nrzi_rx` loopback in
  `tb/test_audit_corners.py::test_audit_stuffing_at_fifo_empty_rtl`, whose RX reads pin 16 while
  the chip drives it (direction bit set), so its input does not pass through the synchronizer.
- `predicted` ("both tests pass") was written after the test results existed: the Context records
  "3 passed" with the new program before this record was committed. That part is back-filled and
  cannot be checked against a prediction. Only the board-test clause of `falsified_if` (MISO read
  shifted by a bit at 12 MHz SCK on a board) is an open prediction.

Scope of the 12 MHz rating (added 2026-12-17, research-reviewer on bb8c7f6): 5 clocks per bit and
"MISO 2 clocks after SCK fell" are counted in model clocks only. They do not include off-chip
delays: the pad output path for SCK, the target's clock-to-MISO time, the pad input path for MISO,
and Tiny Tapeout's clock insertion latency between the `clk` pad and the project clock. Tiny
Tapeout's clock page states "We expect a latency (insertion delay) of up to 10 nanoseconds between
the chip's I/O pad and your project's clock." (source: GitHub repository TinyTapeout/tinytapeout_www,
`content/specs/clock/_index.md`, fetched 2026-12-17 from raw.githubusercontent.com, branch main;
tinytapeout.com itself is blocked from this environment, so the published page was not read). That
page describes the chip that uses the `sky130_ef_io_gpiov2_pad` pads; it gives no figure for the
IHP 130 nm chip. None of these delays was measured or modelled for Loom. The board-test clause of
`falsified_if` covers them.

## Alternatives rejected
- Keep 4 clocks per bit and move the `in` into the falling-edge slot: the first and last bits of
  a byte would be misaligned with autopush.
- 8 clocks per bit (7.5 MHz SCK): 2 more clocks of margin than the chosen program, at a lower SCK
  rate; not taken.

## Outcome

## Audit
2026-12-17 research-reviewer APPROVE on bb8c7f6, with minor findings (see 'Scope of the 12 MHz rating (added 2026-12-17, research-reviewer on bb8c7f6)' in Decision).
2026-12-18 decision-auditor REJECT on bb8c7f6: minors on this record: `predicted` written after the tests passed; stale and overclaiming text (Corrections 2026-12-17 in Decision). Major on D-002; other minors on D-004.
