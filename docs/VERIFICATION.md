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
- **Functional coverage** (`loom/coverage.py`) lists every instruction variant: stall and complete, FIFO edges, side-set modes, CRC and line-coder paths. The gate fails if any bin is unreached. All 79 bins are hit.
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

Pins change randomly wherever the chip is not driving, and the host pushes and pops at random. 1,500 cycles are compared on every edge. The default gate runs 50 seeds. Development runs use 300 (`LOOM_FUZZ=300`); all pass.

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

## Keeping it honest

The project's review agents (`.claude/agents/`) enforce the process:
- **loom-reviewer** re-runs the gate itself and checks that spec, model and RTL agree. It also checks that new tests fail on the previous commit.
- **verification-auditor** may only add tests, and is rewarded for breaking things.
- **ppa-watchdog** rejects area regressions that the commit message doesn't explain.

Nobody may weaken a test, the comparison, the coverage bins or the area budget to get a pass.
