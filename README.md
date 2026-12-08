# Loom: a programmable protocol engine for Tiny Tapeout

Entry in progress for Jane Street's protocol emulator ASIC competition (deadline 18 January 2027).

Loom speaks serial protocols from firmware. A few tiny state machines run timing-exact programs on the chip's pins; UART, SPI and I2C are 2–22-instruction programs, and a new protocol is a new program, not new silicon. A CRC unit in the shift path and pattern-match waits are aimed at the stretch goals (low-speed USB, 10 Mbit Ethernet).

- **Spec:** [`docs/ISA.md`](docs/ISA.md)
- **Reference model** (cycle-accurate, Python): [`loom/model.py`](loom/model.py); the RTL will be checked against it cycle by cycle
- **Assembler:** [`loom/asm.py`](loom/asm.py)
- **Programs:** [`programs/`](programs/): `uart_tx`, `uart_rx`, `spi_mode0`, `i2c`
- **Protocol models** written independently of the engine (UART decoder, SPI target, I2C target with clock stretching): [`loom/devices.py`](loom/devices.py)

```bash
pip install pytest
python3 -m pytest -q tests      # 21 tests
```

## Status

| | |
|---|---|
| ISA v0, model, assembler | done |
| UART TX/RX (incl. ±3 % baud error, framing error), SPI mode 0 full duplex, I2C write/read/repeated start/NACK/clock stretching | passing against independent protocol models |
| CRC unit (CRC-32, CRC-16/CCITT, CRC-5/USB, CRC-8) | passing against the standard check values |
| Line coder (NRZI / Manchester / bit stuffing) | planned |
| Verilog RTL + cycle-by-cycle comparison with the model | next |
| Tiny Tapeout flow (IHP 130 nm), precheck | after RTL |
| USB low-speed / 10BASE-T demos | stretch |
