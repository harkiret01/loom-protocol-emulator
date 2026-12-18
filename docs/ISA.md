# Loom instruction set and architecture (v0 draft)

Loom is a small protocol engine for Tiny Tapeout (IHP 130 nm, up to 8×4 tiles). It has a few tiny state machines (SMs) that run timing-exact programs on the chip's pins. Each instruction takes exactly one cycle plus an optional delay. Firmware, not hardware, defines the protocol: UART, SPI and I2C here are 2–22-instruction programs.

The execution model follows the Raspberry Pi RP2040's PIO, which is proven and easy to explain. Loom adds four things to it:

1. **A CRC unit in the shifter path.** A 32-bit reflected LFSR for any CRC up to 32 bits whose initial value is zero or all ones. That covers CRC-32, CRC-16/USB, CCITT-FALSE, XMODEM, CRC-5/USB and CRC-8/SMBUS; CRCs with other initial values, such as AUG-CCITT's 0x1D0F, are not supported. Reflected CRCs (Ethernet, USB) take the polynomial in reflected form. MSB-first CRCs take the bit-reversed polynomial and are fed MSB first; the result is read bit-reversed. `mov x, ::crc` leaves a w-bit result in bits 31..32−w. It is fed by the bits that OUT or IN shift (shifts of 1–8 bits; wider shifts bypass it), so a program gets CRC-32 (Ethernet), CRC-16 (USB data) or CRC-5 (USB tokens) at no instruction cost. `set crc, n` starts and stops it; `mov x, crc` reads it. **CRC read latency:** the unit folds the shifted bits in on the clock after the shift, so an `in crc` or `mov …, crc` in the clock right after a feeding instruction still sees the value from before that feed. Any gap of one clock (an instruction in between, a `[1]` delay, or clkdiv > 1) gives the up-to-date value. Feeds may run back to back. Bits waiting to be folded in use the CRC_POLY value of the clock in which they are folded, so a host poly write landing right after a feed applies to that feed's bits. This keeps the 8-step LFSR off the shifter and pin paths (it was the slow-corner critical path at 60 MHz).
2. **`wait match`:** wait until a masked group of input pins equals a pattern in one instruction (bus idle, sync patterns, SE0 on USB).
3. **`mov x, status`:** both FIFO levels in one read, so a program can make flow-control decisions.
4. **A line coder** on 1-bit `out pins` / `in pins`:
   - NRZI encode and decode: a 0 toggles the line and a 1 keeps it, as in USB.
   - Bit stuffing: after n ones, TX inserts a 0 and RX drops one bit. A stuffed bit takes the full time of a normal bit: the instruction runs, including its delay, but consumes or produces no data and repeats.
   - The ones counters count only while stuffing is on (stuff_n ≠ 0), so turning stuffing on later starts from zero.
   - Together with the CRC unit (which sees only the data bits), this makes USB-style links firmware programs (`programs/nrzi_tx.loom`, `programs/nrzi_rx.loom`).

## Machine state

| Per state machine | Width | Notes |
|---|---|---|
| PC | 5 | Into a 32-word instruction memory shared by all SMs |
| X, Y | 32 | Scratch; `jmp x--`/`y--` loop counters |
| OSR + count | 32 + 6 | Output shift register, filled from the TX FIFO |
| ISR + count | 32 + 6 | Input shift register, emptied to the RX FIFO |
| CRC | ≤ 32 | Plus an enable bit |
| TX FIFO, RX FIFO | 2 × 32 each | Host ↔ engine |
| Delay counter, clock divider | 3–5, 16 | |

Shared state: 8 IRQ flags, the pin output latches and the pin direction latches. The last writer wins.

**Pins:** 24 in one numbering. 0–7 are `ui_in` (input only), 8–15 are `uo_out` (output only) and 16–23 are `uio` (bidirectional). Undriven pins read 1 (pull-up). Open-drain buses keep the output latch at 0 and switch the direction bit.

**Input synchronization:** every input pad passes through two flip-flops, with no logic between them, before anything reads it, because the outside world is not clocked by `clk`. A level driven from outside is seen by `in`, `mov … pins`, `wait`, `jmp pin`, `wait match` and the host's pin-level register (`0x43`) **two clocks after the clock edge that first samples it**. Because the pad changes at an arbitrary time, that is one to two clock periods after the change itself (and an edge that arrives right at a clock edge may be sampled one clock later). A pin the chip drives itself (`uo_out`, or a `uio` pin with its direction bit set) reads its output latch in the same clock, whatever an outside device does to the pad. A `uio` pad carries the chip's own drive too: an undriven pin reads the pad as it was two clocks earlier, so for two clocks after its direction bit is cleared it still reads the level the chip was driving then (if the pin was driven for fewer than two clocks, the older pad level shows through; if a device pulled the pad low against the chip's 1, it reads 0). The model treats the pad as settling within the clock; on a board, a released line also has to rise through its pull-up and the bus capacitance, which can take several clocks at 60 MHz.

Each pad bit is synchronized on its own. When several input pins change at about the same time, a read of more than one pin (`in pins, n` with n > 1, `mov … pins`, `wait match`, `0x43`) can see some of them changed and others not for one clock. Serial protocols sample one data pin per clock and are not affected; a parallel bus must be read after it has settled (for example one clock after its strobe is seen).

**Round trip:** when a program makes an output edge and an outside device answers it at once, the answer is visible to the instruction issued 3 clocks after the one that made the edge (1 clock for the output latch and the device, 2 for the synchronizer); a program that reads earlier sees the old level. `spi_mode0` reads MISO 4 clocks after it lowers SCK.

## Timing rules

- A state machine advances once every `clkdiv` system clocks.
- An instruction that completes takes one cycle, then idles for its delay field.
- An instruction that **stalls** (WAIT not satisfied, blocking PULL on an empty FIFO, blocking PUSH on a full FIFO, autopull/autopush that can't proceed, `irq wait`) is retried every cycle. Its delay starts only once it completes.
- **Side-set** is applied as soon as the instruction issues, including on every cycle it stalls. That is what holds SCK low or a UART line high while a program waits for data.
- After the instruction at `wrap`, the PC goes to `wrap_target` at no cost. Jumps and `out pc`/`mov pc` take effect on the next cycle.

## Encoding (16 bits)

```
 15   13 12        8 7                0
[ opcode][side|delay][    operands    ]
```

`.side_set N [opt] [pindirs]` (N + opt ≤ 5) gives the top bits of the 5-bit field to side-set: N value bits, plus an enable bit with `opt`. The remaining bits are the delay (0 to 2^k − 1).

| Op | Mnemonic | Operand bits 7..0 | Meaning |
|---|---|---|---|
| 000 | `jmp [cond] target` | cond[7:5] addr[4:0] | cond: always, `!x`, `x--`, `!y`, `y--`, `x!=y`, `pin` (jmp_pin high), `!osre` (OSR not empty). `x--`/`y--` test for nonzero, then decrement. |
| 001 | `wait pol src n` / `wait match` | pol[7] src[6:5] n[4:0] | src: `gpio` (absolute pin), `pin` (in_base + n), `irq` (flag n; cleared when waiting for 1), `match` ((pins » in_base) & mask == value) |
| 010 | `in src, bits` | src[7:5] count[4:0] | src: `pins`, `x`, `y`, `null`, `crc`, `isr`, `osr`; count 0 means 32. Autopush when the threshold is reached; stalls if the RX FIFO is full. |
| 011 | `out dst, bits` | dst[7:5] count[4:0] | dst: `pins`, `x`, `y`, `null`, `pindirs`, `pc`, `isr`. Autopull refills first when the threshold is reached, and stalls if the TX FIFO is empty. |
| 100 | `push [iffull] [block\|noblock]` / `pull [ifempty] [block\|noblock]` | pull[7] cond[6] block[5] | Non-blocking `pull` on an empty FIFO copies X into the OSR |
| 101 | `mov dst, [~\|::]src` | dst[7:5] op[4:3] src[2:0] | dst: `pins`, `x`, `y`, `pindirs`, `pc`, `isr`, `osr`. op: none, invert, bit-reverse. src adds `crc` and `status` (TX level \| RX level « 4). `nop` = `mov y, y`. |
| 110 | `irq [set\|wait\|clear] n` | clear[6] wait[5] n[2:0] | `irq wait` sets the flag and stalls until someone clears it |
| 111 | `set dst, value` | dst[7:5] value[4:0] | dst: `pins`, `x`, `y`, `crc`, `pindirs`. `set crc, v`: bit 0 = accumulate, bit 1 = keep the current value (else reset to the initial value: all ones in crc_width bits, or zero). |

## Per-SM configuration registers

| Register | Meaning |
|---|---|
| `clkdiv` | Integer system-clock divider |
| `out_base/out_count`, `set_base/set_count`, `in_base`, `sideset_base`, `jmp_pin` | Pin mapping |
| `out_shift_right`, `in_shift_right` | LSB-first (right) or MSB-first (left) |
| `autopull`/`pull_thresh`, `autopush`/`push_thresh` | Automatic FIFO transfers at 1–32 bits |
| `crc_width`, `crc_poly`, `crc_init_ones`, `crc_tap` (out/in) | CRC unit (reflected LFSR; takes OUT or IN shifts of 1–8 bits) |
| `nrzi_out`, `nrzi_in`, `stuff_n` (0 = off, 1–7) | Line coder on 1-bit OUT PINS / IN PINS |
| `match_mask`, `match_value` | `wait match` |
| `wrap_target`, `wrap`, side-set setup | From the assembled program |

## RTL register map (`src/loom_core.v`)

| Address | Register |
|---|---|
| `0x00–0x1F` | Instruction memory |
| `0x20 + 0x10·n` | SM n: +0 CTRL (bit 0 enable, bit 1 restart), +1 CLKDIV, +2 PINCTRL, +3 EXECCTRL, +4 SHIFTCTRL, +5 CRC_POLY, +6 reserved, +7 MATCH_MASK, +8 MATCH_VALUE, +9 TX FIFO (write), +10 RX FIFO (read pops), +11 STATUS |
| `0x40` / `0x41` | PIN_OUT / PIN_OE |
| `0x42` | IRQ (read; write 1 to clear) |
| `0x43` | Pin levels (read; outside levels two clocks late, see Input synchronization) |
| `0x44` | GO: start several SMs in the same cycle |

**Field layouts:**
- **PINCTRL:** out_base[4:0], out_count[9:5], set_base[14:10], set_count[19:15], in_base[24:20], sideset_base[29:25].
- **EXECCTRL:** jmp_pin[4:0], wrap_target[9:5], wrap[14:10], sideset_bits[17:15], sideset_opt[18], sideset_pindirs[19], start_pc[24:20].
- **SHIFTCTRL:** out_right[0], in_right[1], autopull[2], autopush[3], pull_thresh[9:4], push_thresh[15:10], crc_init_ones[16], crc_tap_in[17], crc_width[23:18], nrzi_out[24], nrzi_in[25], stuff_n[28:26].

**Same-cycle conflicts:**
- When two SMs write the same pin in one cycle, the higher-numbered SM wins.
- Within one SM, the instruction's own pin write wins over its side-set.
- For IRQ flags, a set wins over a clear.
- Every SM sees IRQ flags, and the pins the chip drives, as they were at the start of the cycle; levels driven from outside arrive through the input synchronizer (two clocks late, see Pins).
- A host write to a full TX FIFO is refused, even if the SM reads from that FIFO in the same cycle.
- A host write to PIN_OUT (`0x40`) replaces the whole output latch, so an SM pin write in the same clock is lost; a host write to PIN_OE (`0x41`) does the same to SM direction writes. Each host write leaves the other register's SM writes alone.

**Pin bases** (out, set, in, side-set) may be 0–31; pin numbers wrap modulo 24. A `jmp_pin` of 24 or more reads as 0.

**Restart** (CTRL bit 1):
- clears the SM's registers and FIFOs, and loads start_pc and the CRC initial value;
- an instruction issuing in that cycle is discarded, so it has no effect on pins or IRQs;
- host FIFO accesses to that SM in the same clock are lost: a write is dropped, and a read returns undefined data. Wait one clock after a restart before using its FIFOs (over SPI this is automatic).
- After power-on reset, PC and CRC are 0 until the first restart.

**Reset values** (power-on, and any clock with `rst_n` low): CLKDIV 1, PINCTRL 0 (every pin base and count 0), EXECCTRL 0x0007C00 (jmp_pin 0, wrap_target 0, wrap 31, no side-set, start_pc 0), SHIFTCTRL 0x0008203 (both shifts right, thresholds 32, no autopull/autopush, CRC off, no line coding), CRC_POLY, MATCH_MASK, MATCH_VALUE 0; CTRL disabled; pin latches, directions and IRQ flags 0. Instruction memory keeps its contents. A program enabled without writing its configuration runs with these values, so `set pins` and `out pins` drive nothing (count 0).

**Instruction memory writes while running:** a host write to the word an SM is about to issue takes effect from that SM's next issue; an instruction issuing in the clock of the write is the old word.

## Host port

An SPI target (mode 0, SCK ≤ clk/8) on `ui_in[0]` SCK, `ui_in[1]` CS_N, `ui_in[2]` MOSI and `uo_out[7]` MISO. That leaves `ui_in[7:3]`, `uo_out[6:0]` and all eight `uio` pins for protocols. Frames are described in `docs/info.md`.

## Size

Measured, not estimated: `scripts/check_all.py` reports Yosys generic cells against `docs/ppa_budget.json`; `scripts/area.sh` maps to the IHP standard cells; the Tiny Tapeout GDS workflow gives the placed area and timing. History in `docs/ppa_history.json`.
