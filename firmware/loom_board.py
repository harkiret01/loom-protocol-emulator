# SPDX-License-Identifier: Apache-2.0
"""Loom driver for the Tiny Tapeout demo board (MicroPython on the RP2040), also usable from CPython.

The driver only needs three output pins (SCK, CS_N, MOSI -> the chip's ui[0], ui[1], ui[2]) and one
input pin (MISO <- the chip's uo[7]). Give it any objects with .value() (machine.Pin works):

    from machine import Pin
    lm = Loom(sck=Pin(..., Pin.OUT), cs=Pin(..., Pin.OUT), mosi=Pin(..., Pin.OUT), miso=Pin(..., Pin.IN))
    lm.load(0, UART_TX, offset=0, clkdiv=4, out_base=16, sideset_base=16)   # dict from: python3 -m loom.asm --format py
    lm.pins(out=1 << 16, oe=1 << 16)
    lm.go(0b01)
    lm.write_fifo(0, b"hello")

On the demo board, map ui[0..2] and uo[7] to RP2040 GPIOs with the board SDK (the project's inputs
must be driven by the RP2040, not by the DIP switches); the SDK's pin names depend on its version.
The chip must be clocked at 60 MHz or less, and SCK here stays below clk/8 because it is bit-banged.
"""

IMEM, PIN_OUT, PIN_OE, IRQ, LEVEL, GO = 0x00, 0x40, 0x41, 0x42, 0x43, 0x44
CTRL, CLKDIV, PINCTRL, EXECCTRL, SHIFTCTRL, CRC_POLY, MATCH_MASK, MATCH_VALUE, TXF, RXF, STATUS = (
    0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11)
FIFO_DEPTH = 2


def sm_reg(n, r):
    return 0x20 + 0x10 * n + r


class Loom:
    def __init__(self, sck, cs, mosi, miso):
        self.sck, self.cs, self.mosi, self.miso = sck, cs, mosi, miso
        sck.value(0)
        cs.value(1)

    # ---------------------------------------------------------------- SPI host port
    def _xfer(self, data):
        out = bytearray()
        self.cs.value(0)
        for byte in data:
            r = 0
            for i in range(7, -1, -1):
                self.mosi.value((byte >> i) & 1)
                self.sck.value(1)
                r = (r << 1) | self.miso.value()
                self.sck.value(0)
            out.append(r)
        self.cs.value(1)
        return out

    def write(self, addr, *words):
        buf = bytearray([0x80, addr])
        for w in words:
            buf += bytes(((w >> 24) & 255, (w >> 16) & 255, (w >> 8) & 255, w & 255))
        self._xfer(buf)

    def read(self, addr, n=1):
        r = self._xfer(bytes([0x00, addr] + [0] * (4 * n)))
        return [(r[2 + 4 * i] << 24) | (r[3 + 4 * i] << 16) | (r[4 + 4 * i] << 8) | r[5 + 4 * i] for i in range(n)]

    # ---------------------------------------------------------------- programs
    def load(self, n, prog, offset=0, start=None, **cfg):
        """Load an assembled program (dict from `python3 -m loom.asm --format py`) into SM n."""
        for i, w in enumerate(prog["words"]):
            if w >> 13 == 0:                                   # relocate jump targets
                w = (w & ~0x1F) | ((w + offset) & 0x1F)
            self.write(IMEM + offset + i, w)
        c = dict(clkdiv=1, out_base=16, out_count=1, set_base=16, set_count=1, in_base=16, sideset_base=16,
                 jmp_pin=16, out_shift_right=1, in_shift_right=1, autopull=0, pull_thresh=32, autopush=0,
                 push_thresh=32, crc_width=0, crc_poly=0, crc_init_ones=0, crc_tap_in=0, nrzi_out=0, nrzi_in=0,
                 stuff_n=0, match_mask=0, match_value=0)
        c.update(cfg)
        pinctrl = (c["out_base"] | c["out_count"] << 5 | c["set_base"] << 10 | c["set_count"] << 15
                   | c["in_base"] << 20 | c["sideset_base"] << 25)
        execctrl = (c["jmp_pin"] | (offset + prog["wrap_target"]) << 5 | (offset + prog["wrap"]) << 10
                    | prog["sideset_bits"] << 15 | int(prog["sideset_opt"]) << 17
                    | int(prog["sideset_pindirs"]) << 18 | (offset if start is None else start) << 19)
        shiftctrl = (int(c["out_shift_right"]) | int(c["in_shift_right"]) << 1 | int(c["autopull"]) << 2
                     | int(c["autopush"]) << 3 | (c["pull_thresh"] & 63) << 4 | (c["push_thresh"] & 63) << 10
                     | int(c["crc_init_ones"]) << 16 | int(c["crc_tap_in"]) << 17 | c["crc_width"] << 18
                     | int(c["nrzi_out"]) << 24 | int(c["nrzi_in"]) << 25 | (c["stuff_n"] & 7) << 26)
        for r, v in ((CLKDIV, c["clkdiv"]), (PINCTRL, pinctrl), (EXECCTRL, execctrl), (SHIFTCTRL, shiftctrl),
                     (CRC_POLY, c["crc_poly"]), (MATCH_MASK, c["match_mask"]), (MATCH_VALUE, c["match_value"]),
                     (CTRL, 2)):
            self.write(sm_reg(n, r), v)

    def pins(self, out=None, oe=None):
        if out is not None:
            self.write(PIN_OUT, out)
        if oe is not None:
            self.write(PIN_OE, oe)

    def go(self, mask):
        self.write(GO, mask)

    def stop(self):
        self.write(GO, 0)

    # ---------------------------------------------------------------- data
    def status(self, n):
        s = self.read(sm_reg(n, STATUS))[0]
        return s & 7, (s >> 4) & 7                     # (TX level, RX level)

    def write_fifo(self, n, words, shift=0):
        """Send words (or bytes) through SM n's TX FIFO, waiting for room. shift: e.g. 24 for MSB-first bytes."""
        for w in words:
            while self.status(n)[0] >= FIFO_DEPTH:
                pass
            self.write(sm_reg(n, TXF), (w << shift) & 0xFFFFFFFF)

    def read_fifo(self, n, count=None):
        """Words available in SM n's RX FIFO (all of them, or wait for `count`)."""
        out = []
        while True:
            level = self.status(n)[1]
            if level:
                out += self.read(sm_reg(n, RXF), level)
            if count is None or len(out) >= count:
                return out

    def irq(self, clear=0):
        if clear:
            self.write(IRQ, clear)
        return self.read(IRQ)[0]
