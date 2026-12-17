# Protocols

Every protocol is a program; nothing in the hardware is specific to any of them. The figures assume the 60 MHz demo-board clock and the minimum clock divider. Any slower rate is a larger `clkdiv`.

| Program | Words | Pins | Fastest rate at 60 MHz | Notes |
|---|---:|---|---|---|
| `uart_tx` | 4 | TX | 7.5 Mbaud (8 cycles/bit) | 8N1, LSB first; idles high while the FIFO is empty |
| `uart_rx` | 9 | RX | 7.5 Mbaud | Samples mid-bit; framing error raises IRQ 4; tested at ±3 % baud error |
| `spi_mode0` | 3 | SCK, MOSI, MISO (+CS from the host) | 12 MHz SCK (5 clocks per bit) | Full duplex; autopull/autopush 8 bits, MSB first; reads MISO 4 clocks after SCK falls (2 through the input synchronizer) |
| `i2c` | 22 | SDA, SCL (open drain) | about 3 MHz (20 cycles/bit); 100 kHz at clkdiv 30 | Start, repeated start, stop, read/write, ACK/NACK, clock stretching |
| `nrzi_tx` | 1 | D | 7.5 Mbit/s; low-speed USB (1.5 Mbit/s) at clkdiv 5 | NRZI and bit stuffing in the line coder |
| `nrzi_rx` | 3 | D | 7.5 Mbit/s | Undoes NRZI and stuffing; CRC-16 (USB) can run on the received bits |

The 32-word instruction memory is shared, so programs that fit together can run at once on the two state machines. For example `uart_tx` + `uart_rx` take 13 words, `spi_mode0` + `i2c` take 25, and `nrzi_tx` + `nrzi_rx` take 4.

## Adding a protocol

1. Write `programs/<name>.loom`. The ISA is in `docs/ISA.md`, and `python3 -m loom.asm programs/<name>.loom` assembles it.
2. Model the device on the other end in `loom/devices.py`, from the protocol's specification.
3. Test it in the model (`tests/test_protocols.py`) and on the RTL (`tb/test_rtl.py`, with `tb.compare.Harness`).
4. On the board: `python3 -m loom.asm programs/<name>.loom --format py` gives a dictionary that `firmware/loom_board.py` loads.
