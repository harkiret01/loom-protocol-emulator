# How Loom is verified

Loom's behaviour is defined once, in `docs/ISA.md`. It is executed by a cycle-accurate Python model (`loom/model.py`), and the Verilog must match that model on every clock. Five independent layers check this, each catching a different kind of mistake. `scripts/check_all.py` runs them all and is the gate for every change. `.github/workflows/verify.yaml` runs it on every push.

| Layer | What it checks | Where |
|---|---|---|
| 1. Model and protocol tests | The ISA semantics, and that each protocol program really speaks its protocol | `tests/` |
| 2. RTL vs model, every cycle | The Verilog does exactly what the model does | `tb/compare.py`, `tb/test_rtl.py` |
| 3. Random programs | Corners nobody thought to write a test for | `tb/test_rtl.py::test_random_programs_rtl` |
| 4. Formal properties | Invariants for **all** inputs within a bound, not just sampled ones | `src/loom_sm.v` (`FORMAL`), `formal/` |
| 5. Chip-level tests through the pins | The top level, the SPI host port and the pin map, as the board will use them | `test/test.py` (cocotb) |

Two more checks sit beside these:
- **Functional coverage** (`loom/coverage.py`) lists every instruction variant: stall and complete, FIFO edges, side-set modes, CRC and line-coder paths. The gate fails if any bin is unreached. All 84 bins are hit.
- **A size budget** (`docs/ppa_budget.json`): area may not grow silently.

## 1. Protocols against independent models

A protocol test that compares the engine with itself proves nothing. Each protocol is checked against a model of the device on the other end of the wire, written from the protocol's specification (`loom/devices.py`):

- **UART:** an 8N1 decoder samples the recorded pin at mid-bit. The RX tests drive frames at nominal baud and at ±3 % baud error, and include a missing stop bit, which must set the framing-error flag.
- **SPI mode 0:** a target samples MOSI on SCK rising edges and shifts MISO on falling edges. The test checks full duplex both ways.
- **I2C:** an open-drain register device (EEPROM-like). It detects START, repeated START and STOP, ACKs only its own address, and can stretch the clock. The tests cover a write followed by a read-back with repeated start, a NACK on a wrong address, and a 200-cycle clock stretch after every ACK.
- **USB-style line coding:** NRZI and bit stuffing are coded from the USB 2.0 rules (sections 7.1.8–7.1.9) and checked both ways on a packet with long runs of ones.
- **CRC unit:** the standard check values for "123456789" in CRC-32, CRC-16/CCITT-FALSE, CRC-5/USB and CRC-8/SMBUS.

## 2. RTL against the model, every cycle

`tb/compare.py` runs a scenario on the model with the device models attached. Every cycle it records what the devices drive and every host register access, then replays exactly that into the RTL in Icarus Verilog. After **every** clock edge it compares:
- the pin output and direction latches;
- the IRQ flags;
- for each state machine: PC, X, Y, ISR, OSR and their bit counts, CRC, delay counter, and both FIFO levels;
- every word the host reads.

Any difference stops the test with the cycle number and the differing fields.

Host accesses are scheduled so the model and the RTL agree on what "the FIFO had room" means. Puts and gets are decided on the state before a cycle, so a write can never land exactly as a FIFO fills.

## 3. Random programs

Each seed fills all 32 instruction words with random 16-bit values and gives both state machines a random configuration:
- clock divider;
- pin bases and counts;
- shift directions and thresholds;
- side-set width, optional and pin-direction modes;
- wrap bounds;
- CRC, line-coder and `wait match` settings.

Pins change randomly wherever the chip is not driving, and the host pushes and pops at random. 1,500 cycles are compared on every edge. `tb/` runs 12 seeds by default; the gate script runs 30, and the GitHub `verify` workflow runs 100. Development runs use 300 to 600 seeds (`LOOM_FUZZ=600`); all pass.

## 4. Formal properties

`formal/fv_sm.v` instantiates one state machine with a constant but arbitrary configuration. Instruction words, pin levels, IRQ flags and host FIFO traffic are completely free on every cycle. `formal/run.sh` runs a bounded model check (Yosys + yosys-smtbmc + Z3) of these properties:
- bit counters never exceed 32;
- the stuffing counters never exceed the stuffing length;
- the FIFOs are never written when full or read when empty;
- only an issuing instruction touches pins, IRQs or FIFOs;
- between clock-divider ticks nothing advances;
- a completed instruction loads exactly its delay, and the delay counts down without advancing the PC;
- a stalled instruction changes no data and does not advance;
- without a jump, the PC follows the wrap rule.

### A bug only formal found

The first formal run failed within three cycles. With 32 bits already in the ISR, `in x, 32` computed `isr_cnt + count` in six bits. 32 + 32 wrapped to 0, so the autopush check missed a full RX FIFO and the data was silently dropped. The RTL also reset the bit count.

The model uses unbounded integers, so it never had the bug. 300 random runs never produced that exact state: an ISR filled by `out isr, 32` followed by a 32-bit IN while the FIFO is full.

The fix widens both sums to seven bits. `tb/test_rtl.py::test_full_isr_plus_32_bit_in_respects_full_fifo_rtl` reproduces the scenario. It fails on the old RTL (cycle 6: PC, ISR and count differ from the model) and passes on the fix.

## 5. The chip through its pins

The cocotb tests in `test/` drive only the top-level pins of `tt_um_harkiret01_loom`:
- **Host port:** the host SPI port writes and reads registers. A third write to a full 2-word FIFO is refused.
- **UART:** one state machine runs the UART transmitter on `uio[0]`; the test bench wires it to `uio[1]`, where the other state machine runs the UART receiver. The host then reads the bytes back over SPI.
- **SPI:** an SPI controller program exchanges bytes with a target model on the `uio` pins.

The same tests run on the gate-level netlist in the Tiny Tapeout GDS workflow.

## What the review agents found

The first independent review of the finished design rejected it. `loom-reviewer` re-ran everything itself and read the spec, model and RTL side by side. `verification-auditor` wrote 75 new tests aimed at corners. Between them they found five real defects that every test above had passed:

1. **MSB-first CRC with 8-bit shifts went to X.** `data[n[2:0] - 1 - i]` underflowed for n = 8, so CRC-16/CCITT and CRC-8 were broken in the RTL while the model was right. The protocol tests had checked MSB-first CRCs only in the model. Fixed with 4-bit index arithmetic. `test_crc_every_shift_width_rtl` now runs every shift width (1–8) in both directions and both taps on the RTL.
2. **Side-set wider than 3 bits.** The assembler and the model allow up to 5 bits, but the configuration field was 2 bits wide and spilled into the next field. Widened to 3 bits.
3. **Pin bases 24–31** wrapped differently in the RTL (the rotation shifted in zeros). The RTL now reduces the base modulo 24, as the model does. `jmp_pin` ≥ 24 now reads 0 instead of X.
4. **Restart in a cycle where an instruction issues** still applied that instruction's pin and IRQ writes. Now the instruction is discarded. This is specified in the ISA, implemented in the model (`Loom.restart`), and compared on the RTL with host CTRL writes during a run.
5. **The comparison harness turned X into 0** in every cycle, so an X could compare equal. X or Z after setup is now a failure. The coverage bins now separate 8-bit CRC shifts from narrower ones, per tap and direction. Before, one "MSB-first CRC" bin had been hit by the model alone.

A second review asked for proof that each regression test actually bites. `scripts/mutation_check.py` puts each of these bugs back into the RTL one at a time, together with the counter overflow found by formal, and requires the tests to catch it. All seventeen mutants are caught (four cover the registered instruction fetch, three the input synchronizer) (the RX stuffing counter was added after the third review; the three CRC pipeline mutants (MOV and IN read latency, and which polynomial pending bits use) came with the CRC pipeline). The RTL comparison also checks the committed CRC register (crc_q) every clock, and the random host traffic includes CRC_POLY writes. The script works on a temporary copy, so it never touches the repository.

The auditor's tests are kept in the suite: `tb/test_audit_corners.py`, `tests/test_audit_spec.py`, and `test/test_audit.py` at chip level, which covers SCK at exactly clk/8, CS raised mid-byte and over-full FIFO bursts.

## Keeping it honest

The project's review agents (`.claude/agents/`) enforce the process:
- **loom-reviewer** re-runs the gate itself and checks that spec, model and RTL agree. It also checks that new tests fail on the previous commit.
- **verification-auditor** may only add tests, and is rewarded for breaking things.
- **ppa-watchdog** rejects area regressions that the commit message doesn't explain.

Nobody may weaken a test, the comparison, the coverage bins or the area budget to get a pass.

## Registered instruction fetch

loom_core keeps each state machine's instruction in a register (`instr_r`) that always equals
`imem[pc]`: it is loaded from the address the PC moves to, and host writes to that address are
forwarded. Simulation builds with `-DLOOM_SIM_CHECKS` check the invariant every clock and stop on
a mismatch. The random RTL tests include host writes to instruction memory while programs run,
most of them to the word a state machine is on. The cocotb chip tests (RTL build) also define LOOM_SIM_CHECKS, and the RTL comparison can hold reset low in the middle of a run (the model's `hw_reset`), which checks that the fetch register reloads `imem[0]` and ignores a host write in a reset clock.

## Input synchronization

Outside levels pass through two flip-flops per pad (docs/ISA.md, "Input synchronization"). The
model keeps the two-clock history of what the devices drive, and the RTL comparison checks it.
`tb/test_input_sync.py` pins the latency to the exact clock for `wait gpio`, `wait pin`,
`wait match`, `jmp pin` and `in pins` (an `in pins, 1` loop whose ISR holds the last 32 samples),
and checks that a pin the chip drives reads its output latch even while a device pulls the pad
low (the model used the pad level there before; the RTL never did). Two mutants cover it.

The host's pin-level register (`0x43`) is checked the same way: the RTL comparison can read it in
any clock (model: `level_reg()`), and a test pins its two-clock lag. Every protocol also runs at the
fastest rate `docs/protocols.md` gives (`tests/test_fastest_rates.py`; SPI at clkdiv 1 also on the
RTL), since that is where a program that samples too early shows it. `spi_mode0` was such a program:
at clkdiv 1 it read MISO one bit late after the synchronizer went in, and now takes 5 clocks per
bit (12 MHz SCK) instead of 4.

Not covered: several input pins changing in the same clock (see the ISA note on bit-by-bit
synchronization); the model and the RTL simulation move all bits together.

A `uio` pad carries the chip's own drive as well as the devices', so the RTL comparison feeds the
core the resolved pad level and the model's synchronizer samples the same thing: for two clocks
after a program releases a pin it still reads the level it was driving. Most cocotb chip tests
(`test/`) hold `uio_in` at the devices' levels; `test_audit_uio_pad_carries_own_drive` and
`test_audit_run_start_own_drive_at_the_pins` drive it through a pad model (`uio_in` follows
`uio_out` where `uio_oe` is set) and read a released pin within two clocks. The comparison harness
starts every run from the pad levels the host set up (`Harness.start_lines`).
