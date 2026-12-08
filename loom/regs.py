"""Register map of the chip (src/loom_core.v) and helpers to turn a program + configuration
into the register writes that load it. Used by the testbenches and by the board driver."""
from .model import SMConfig

IMEM = 0x00
SM_BASE = 0x20
CTRL, CLKDIV, PINCTRL, EXECCTRL, SHIFTCTRL, CRC_POLY, RESERVED6, MATCH_MASK, MATCH_VALUE, TXF, RXF, STATUS = range(12)
PIN_OUT, PIN_OE, IRQ, LEVEL, GO = 0x40, 0x41, 0x42, 0x43, 0x44
CMD_WRITE, CMD_READ = 0x80, 0x00


def sm_reg(n, r):
    return SM_BASE + 0x10 * n + r


def pack_cfg(c, start_pc):
    pinctrl = (c.out_base | c.out_count << 5 | c.set_base << 10 | c.set_count << 15
               | c.in_base << 20 | c.sideset_base << 25)
    execctrl = (c.jmp_pin | c.wrap_target << 5 | c.wrap << 10 | c.sideset_bits << 15 | c.sideset_opt << 18
                | c.sideset_pindirs << 19 | start_pc << 20)
    shiftctrl = (c.out_shift_right | c.in_shift_right << 1 | c.autopull << 2 | c.autopush << 3
                 | (c.pull_thresh & 63) << 4 | (c.push_thresh & 63) << 10 | c.crc_init_ones << 16
                 | (c.crc_tap == "in") << 17 | c.crc_width << 18 | c.nrzi_out << 24 | c.nrzi_in << 25
                 | (c.stuff_n & 7) << 26)
    return pinctrl, execctrl, shiftctrl


def apply_shiftctrl(c, v):
    """Set the SHIFTCTRL fields of an SMConfig from a register value (what a host write does)."""
    c.out_shift_right, c.in_shift_right = bool(v & 1), bool(v >> 1 & 1)
    c.autopull, c.autopush = bool(v >> 2 & 1), bool(v >> 3 & 1)
    c.pull_thresh, c.push_thresh = v >> 4 & 63, v >> 10 & 63
    c.crc_init_ones, c.crc_tap, c.crc_width = bool(v >> 16 & 1), "in" if v >> 17 & 1 else "out", v >> 18 & 63
    c.nrzi_out, c.nrzi_in, c.stuff_n = bool(v >> 24 & 1), bool(v >> 25 & 1), v >> 26 & 7


def config_for(prog, offset=0, **kw):
    c = SMConfig(**kw)
    c.sideset_bits, c.sideset_opt, c.sideset_pindirs = prog.sideset_bits, prog.sideset_opt, prog.sideset_pindirs
    c.wrap_target, c.wrap = offset + prog.wrap_target, offset + prog.wrap
    return c


def load_ops(prog, offset=0):
    """Register writes that copy a program into instruction memory (jump targets relocated)."""
    ops = []
    for i, w in enumerate(prog.words):
        if w >> 13 == 0:
            w = (w & ~0x1F) | ((w + offset) & 0x1F)
        ops.append((IMEM + offset + i, w))
    return ops


def configure_ops(n, c, start_pc):
    pinctrl, execctrl, shiftctrl = pack_cfg(c, start_pc)
    return [(sm_reg(n, CLKDIV), c.clkdiv), (sm_reg(n, PINCTRL), pinctrl), (sm_reg(n, EXECCTRL), execctrl),
            (sm_reg(n, SHIFTCTRL), shiftctrl), (sm_reg(n, CRC_POLY), c.crc_poly),
            (sm_reg(n, MATCH_MASK), c.match_mask), (sm_reg(n, MATCH_VALUE), c.match_value),
            (sm_reg(n, CTRL), 2)]                              # restart: clears state and FIFOs


def spi_write(addr, words):
    """Bytes of one SPI transaction writing each word to the register (FIFO bursts: several words)."""
    out = [CMD_WRITE, addr]
    for w in words:
        out += list((w & 0xFFFFFFFF).to_bytes(4, "big"))
    return bytes(out)


def spi_read(addr, n=1):
    return bytes([CMD_READ, addr] + [0] * (4 * n))


def spi_read_words(miso_bytes, n=1):
    return [int.from_bytes(miso_bytes[2 + 4 * i: 6 + 4 * i], "big") for i in range(n)]
