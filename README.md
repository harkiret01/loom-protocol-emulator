# Loom: a programmable protocol engine for Tiny Tapeout

Loom is a small chip that speaks serial protocols from firmware. Two state machines run timing-exact programs on the pins: every instruction takes exactly one clock plus an optional delay, and any instruction can also set pins through side-set.
- **Programs:** UART transmit is 4 instructions, UART receive 9, SPI 3, and I2C with repeated start and clock stretching 22.
- **New protocols:** a protocol the chip was never designed for is a new program, not new silicon.
- **Hardware help:** a CRC unit in the shift path and a USB-style line coder (NRZI + bit stuffing) take the bit-level work off the program, so faster serial protocols fit in a few instructions.

Entry for Jane Street's protocol emulator ASIC competition. Tiny Tapeout, IHP 130 nm (CMOS5L), 8×4 tiles, 60 MHz.

## Contents

| | |
|---|---|
| [`docs/ISA.md`](docs/ISA.md) | Architecture, instruction set, encoding, configuration and register map |
| [`docs/protocols.md`](docs/protocols.md) | The protocol programs, their size and speed, and how to add one |
| [`docs/VERIFICATION.md`](docs/VERIFICATION.md) | How it is verified, including a bug that only formal verification found |
| [`docs/info.md`](docs/info.md) | Datasheet: pins and how to test on the demo board |
| [`src/`](src/) | Verilog: `project.v` (top level), `loom_hostspi.v` (SPI host port), `loom_core.v`, `loom_sm.v`, `loom_fifo.v` |
| [`loom/`](loom/) | Cycle-accurate model, assembler (`python3 -m loom.asm`), protocol device models, coverage, register map |
| [`programs/`](programs/) | `uart_tx`, `uart_rx`, `spi_mode0`, `i2c`, `nrzi_tx`, `nrzi_rx` |
| [`firmware/loom_board.py`](firmware/loom_board.py) | Driver for the demo board's RP2040 (MicroPython; also runs on CPython) |
| [`tests/`](tests/), [`tb/`](tb/), [`test/`](test/), [`formal/`](formal/) | Model tests, RTL vs model every cycle, chip-level cocotb tests, formal properties |
| [`scripts/check_all.py`](scripts/check_all.py) | The gate: lint, all tests, coverage, size budget |
| [`.claude/agents/`](.claude/agents/), [`CLAUDE.md`](CLAUDE.md) | Review roles (builder, reviewer, area/timing watchdog, auditor, protocol author, submission checker) and the workflow |

## Quick start

```bash
pip install pytest cocotb==2.1.0             # plus Icarus Verilog and Yosys
python3 -m pytest -q tests tb                 # model, protocols, RTL vs model every cycle
(cd test && make)                             # chip-level tests through the pins
python3 scripts/check_all.py                  # everything, with coverage and the size budget
sh formal/run.sh                              # formal properties (needs yosys-smtbmc + z3)
python3 -m loom.asm programs/uart_tx.loom     # assemble
```

## Status

| | |
|---|---|
| ISA, model, assembler, 6 protocol programs | done |
| Verilog: 2 state machines, SPI host port, Tiny Tapeout top level | done; matches the model every cycle |
| Verification | model and protocol tests, RTL vs model every cycle, random programs, formal properties, chip-level tests, an independent review and audit (5 defects found and fixed); 84/84 coverage bins |
| Size | about 16.9k Yosys generic cells, 1,805 flip-flops (the GDS run reports the placed area) |
| Tiny Tapeout GDS (CMOS5L, 8×4 tiles, 60 MHz) | see the `gds` workflow |

## Licence

Apache 2.0.
