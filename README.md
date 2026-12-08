# Loom: a programmable protocol engine for Tiny Tapeout

Entry in progress for Jane Street's protocol emulator ASIC competition (deadline 18 January 2027).

Loom speaks serial protocols from firmware. A few tiny state machines run timing-exact programs on the chip's pins; UART, SPI and I2C are 2–22-instruction programs, and a new protocol is a new program, not new silicon. A CRC unit in the shift path and pattern-match waits are aimed at the stretch goals (low-speed USB, 10 Mbit Ethernet).

- **Spec:** [`docs/ISA.md`](docs/ISA.md)
- **Reference model** (cycle-accurate, Python): [`loom/model.py`](loom/model.py); the RTL will be checked against it cycle by cycle
- **Assembler:** [`loom/asm.py`](loom/asm.py)
- **Programs:** [`programs/`](programs/): `uart_tx`, `uart_rx`, `spi_mode0`, `i2c`, `nrzi_tx`, `nrzi_rx`
- **Protocol models** written independently of the engine (UART decoder, SPI target, I2C target with clock stretching): [`loom/devices.py`](loom/devices.py)

- **RTL** (Verilog): [`rtl/`](rtl/): `loom_core` (register bus, instruction memory, pins, IRQs), `loom_sm` (one state machine), `loom_fifo`
- **RTL vs model:** [`tb/compare.py`](tb/compare.py) runs each scenario on the model with live device models, records what the devices drive, replays it to the RTL in Icarus Verilog, and compares the full state after every clock: pins, IRQs, and each SM's PC, X, Y, ISR/OSR and counts, CRC, delay and FIFO levels.

```bash
pip install pytest                       # plus Icarus Verilog for tb/
python3 -m pytest -q tests tb            # 38 tests
LOOM_FUZZ=300 python3 -m pytest -q tb -k random     # more random-program seeds
```

## Status

| | |
|---|---|
| ISA v0, model, assembler | done |
| UART TX/RX (incl. ±3 % baud error, framing error), SPI mode 0 full duplex, I2C write/read/repeated start/NACK/clock stretching | passing against independent protocol models |
| CRC unit (CRC-32, CRC-16/CCITT, CRC-5/USB, CRC-8) | passing against the standard check values |
| Line coder (NRZI + bit stuffing, USB-style) | model, RTL and tests: transmit and receive checked against an independent USB line-coding model; RTL loopback matches the model |
| Verilog RTL (2 SMs) | matches the model cycle for cycle: UART TX/RX, SPI, I2C with clock stretching, CRC-32, 300 random-program runs |
| Size (Yosys, generic gates) | about 21.5k cells, including about 1.9k flip-flops (after limiting the CRC to 8 bits per instruction and sharing one pin-write path; first version was 73k) |
| Host SPI port + Tiny Tapeout top level (`tt_um_harkiret01_loom`) | chip-level cocotb tests through the pins pass: register readback, UART loopback between the two SMs, SPI against a target |
| Gate script `scripts/check_all.py` | lint, model tests, RTL comparison, chip tests, size budget, functional coverage (75/75 bins) |
| Review agents (`.claude/agents/`) | builder, independent reviewer, PPA watchdog, verification auditor, protocol author, submission checker; workflow in `CLAUDE.md` |
| GDS flow on GitHub Actions | running |
| USB low-speed / 10BASE-T demos | stretch |
