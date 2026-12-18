## How it works

Loom is a programmable protocol engine. Two small state machines run timing-exact programs on the chip's pins: each instruction takes exactly one clock (plus an optional delay), and pins can be changed by every instruction through side-set. A protocol is a program, not hardware: UART transmit is 4 instructions, UART receive 9, SPI mode 0 is 3, and I2C with repeated start and clock stretching is 22.

Each state machine has:
- two 32-bit scratch registers (X, Y);
- input and output shift registers with automatic FIFO transfers;
- 2-word FIFOs to the host;
- a clock divider;
- a CRC unit in the shift path: a 32-bit LFSR for any CRC up to 32 bits whose initial value is zero or all ones, LSB- or MSB-first, so CRC-32, CRC-16 or CRC-5 cost no instructions;
- a USB-style line coder (NRZI and bit stuffing). `wait match` waits for a pattern on a group of pins in one instruction.

The 32-word instruction memory, the configuration registers and the FIFOs are reached through an SPI host port, so the board's RP2040 loads a program and then streams data in and out.

Full instruction set: `docs/ISA.md` in the repository. Assembler: `loom/asm.py`.

## How to test

1. Drive the host SPI port from the RP2040 (mode 0, SCK at most clk/8): `ui[0]` SCK, `ui[1]` CS_N, `ui[2]` MOSI, `uo[7]` MISO.
2. A transaction is a command byte (`0x80` write, `0x00` read), a register address, then 32-bit words, MSB first. A write burst writes every word to the register (useful for the TX FIFO); a read burst reads the register again for every word (drains the RX FIFO).
3. Load a program: write the assembled words to addresses `0x00-0x1F`, write the state machine's configuration registers (`0x20+` for SM0, `0x30+` for SM1), set the pin latches (`0x40` PIN_OUT, `0x41` PIN_OE), and start with GO (`0x44`).
4. Example, UART at 60 MHz / 4 / 8 = 1.875 Mbaud on `uio[0]`: load `programs/uart_tx.loom`, CLKDIV 4, OUT and side-set base 16, PIN_OUT and PIN_OE bit 16 set, GO = 1, then write bytes to the TX FIFO (`0x29`).

The Python helpers in `loom/regs.py` produce these register writes and SPI byte sequences.

## External hardware

None needed for loopback tests (wire `uio[0]` to `uio[1]`). Any UART, SPI or I2C device on the `uio` pins (I2C needs pull-ups).
