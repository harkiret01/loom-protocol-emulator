"""Audit: RTL vs model on corners the random programs rarely reach (verification-auditor).

Every test runs one scenario on the model and the RTL through tb.compare.Harness and compares
the full state after every clock edge (h.compare()). Where docs/ISA.md states a rule, the test
also asserts it on the model, so a test cannot pass by the RTL and the model being wrong together.
"""
import binascii
import shutil

import pytest

from loom.asm import assemble
from loom.host import program
from tb.compare import Harness

pytestmark = pytest.mark.skipif(not shutil.which("iverilog"), reason="Icarus Verilog not installed")


def rev(v, w):
    return int(f"{v:0{w}b}"[::-1], 2)


def feeder(sm, words, drain=True):
    words = list(words)

    def host(j, lm):
        if words and len(lm.sms[sm].txf) < 2:
            return ("put", sm, words.pop(0))
        if drain and lm.sms[sm].rxf:
            return ("get", sm)
    return host


def pin_trace(h, pin):
    return [(lv >> pin) & 1 for lv in h.lm.trace]


# ------------------------------------------------------------------ CRC: 8-bit shifts, both directions

CRC_PROG = """
    out x, 32              ; first word: number of bytes - 1
    set crc, 1
loop:
    out null, 8
    jmp x-- loop
    mov isr, crc
    push
    irq wait 0
"""


@pytest.mark.parametrize("name,width,poly,init_ones,reflect,xorout,check", [
    ("CRC-32", 32, 0x04C11DB7, True, True, 0xFFFFFFFF, binascii.crc32(b"123456789")),
    ("CRC-16/CCITT-FALSE", 16, 0x1021, True, False, 0, 0x29B1),
    ("CRC-8/SMBUS", 8, 0x07, False, False, 0, 0xF4),
])
def test_audit_crc_8bit_out_shifts_rtl(name, width, poly, init_ones, reflect, xorout, check):
    """ISA.md: the CRC unit is fed by OUT shifts of 1-8 bits; MSB-first CRCs are fed MSB first
    (out_shift_right = 0). Byte-wide shifts in both directions must give the standard check value
    on the RTL too, not only in the model (tb/test_rtl.py only checks the LSB-first case)."""
    h = Harness()
    p = assemble(CRC_PROG)
    h.load(p)
    h.configure(0, p, crc_width=width, crc_poly=rev(poly, width), crc_init_ones=init_ones,
                out_shift_right=reflect, autopull=True, pull_thresh=8)
    data = b"123456789"
    h.run(220, feeder(0, [len(data) - 1] + [b if reflect else b << 24 for b in data]))
    crc = h.reads[0]
    if not reflect:
        crc = rev(crc, width)
    assert crc ^ xorout == check, name           # the model gets it right
    h.compare()


@pytest.mark.parametrize("in_right", [True, False])
def test_audit_crc_8bit_in_shifts_rtl(in_right):
    """CRC tapped on the IN shifter (crc_tap = in) with 8-bit shifts, LSB first and MSB first."""
    h = Harness()
    p = assemble("""
        set crc, 1
        set y, 3
    loop:
        mov x, osr            ; any data: rotate a pattern through X
        in x, 8
        mov osr, ::x
        jmp y-- loop
        mov isr, crc
        push
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=16, crc_poly=rev(0x1021, 16), crc_init_ones=True, crc_tap="in",
                in_shift_right=in_right)
    h.lm.sms[0].osr = 0          # matches the RTL reset value
    h.run(60, feeder(0, []))
    assert h.reads and h.reads[0] != 0xFFFF
    h.compare()


@pytest.mark.parametrize("n", [1, 3, 5, 7, 8, 9])
@pytest.mark.parametrize("right", [True, False])
def test_audit_crc_shift_widths_rtl(n, right):
    """Every shift width 1-8 feeds the CRC; 9 bits bypasses it (ISA.md: wider shifts bypass it)."""
    h = Harness()
    p = assemble(f"""
        pull
        set crc, 1
        out null, {n}
        out null, {n}
        mov x, crc
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=32, crc_poly=0xEDB88320, crc_init_ones=True, out_shift_right=right)
    h.set_pins(0, 0)            # (a FIFO write right after CTRL restart would be cleared by it)
    h.put(0, 0xA5C3_9617)
    h.run(20, None)
    x = h.lm.sms[0].x
    if n > 8:
        assert x == 0xFFFFFFFF                  # bypassed
    else:
        assert x != 0xFFFFFFFF
    h.compare()


# ------------------------------------------------------------------ delay and clock divider

@pytest.mark.parametrize("clkdiv", [2, 3, 7])
def test_audit_delay_31_with_clkdiv_rtl(clkdiv):
    """delay 31 (no side-set) with clkdiv > 1: one instruction + 31 idle instruction cycles,
    each clkdiv system clocks; a stalled WAIT starts its delay only once it completes."""
    h = Harness()
    p = assemble("""
        set pins, 1 [31]
        set pins, 0 [31]
        wait 1 irq 3 [31]
        set pins, 1
        irq wait 0
    """)
    h.load(p, 0)
    h.configure(0, p, 0, clkdiv=clkdiv, set_base=16)
    q = assemble("""
        set x, 31 [31]
        set y, 31 [31]
        irq 3
        irq wait 1
    """)
    h.load(q, 8)
    h.configure(1, q, 8, clkdiv=1)
    h.set_pins(1 << 16, 0, dirs=1 << 16)
    total = clkdiv * (32 + 32 + 32 + 2) + 80
    h.run(total, None, enable=(0, 1))
    line = pin_trace(h, 16)
    first = line.index(1)
    assert line[first:first + 32 * clkdiv] == [1] * 32 * clkdiv
    assert line[first + 32 * clkdiv] == 0
    h.compare()


# ------------------------------------------------------------------ out pc / mov pc with wrap

@pytest.mark.parametrize("variant", ["out", "mov"])
def test_audit_pc_write_at_wrap_rtl(variant):
    """An `out pc`/`mov pc` that is itself the wrap instruction jumps (no wrap), and a jump target
    equal to `wrap` wraps afterwards. Wrap bounds sit in the middle of memory."""
    src_set = "out pc, 5" if variant == "out" else "mov pc, x"
    h = Harness()
    p = assemble(f"""
        set x, 0
    top:
        set y, 7
    .wrap_target
        jmp y-- 3            ; absolute 3 = 'in' below
        irq 5
        in y, 4
        mov x, ~x
        {src_set}
    .wrap
        set x, 31
    """ + "set y, 2\n" * 24)                # fill all 32 words: any PC holds a known instruction
    h.load(p, 0)
    h.configure(0, p, 0, autopull=True, pull_thresh=5, out_shift_right=True)
    # out pc, 5 from autopull: targets 6 (the 'set x, 31' past wrap), 3, 2, 4, ...
    words = [6 | 3 << 5 | 2 << 10 | 4 << 15 | 1 << 20 | 5 << 25] * 3
    h.run(120, feeder(0, words, drain=False))
    h.compare()


def test_audit_jump_to_wrap_instruction_wraps_model():
    """ISA.md: after the instruction at `wrap`, the PC goes to `wrap_target` at no cost, also when
    that instruction was reached by a jump."""
    from loom.model import Loom
    lm = Loom()
    p = assemble("""
        jmp last
    .wrap_target
        set x, 1
        set y, 2
    last:
        set pins, 1
    .wrap
        irq 0
    """)
    lm.load(p)
    lm.configure(0, p, set_base=16)
    lm.sms[0].enabled = True
    pcs = []
    for _ in range(4):
        lm.step()
        pcs.append(lm.sms[0].pc)
    assert pcs == [3, 1, 2, 3]
    assert not lm.irq


# ------------------------------------------------------------------ autopull threshold 32 with out 32

@pytest.mark.parametrize("right", [True, False])
def test_audit_autopull_32_out_32_rtl(right):
    """pull_thresh 32 with `out x, 32`: every OUT refills first; with the FIFO empty it stalls;
    `jmp !osre` sees the OSR empty right after each 32-bit OUT."""
    h = Harness()
    p = assemble("""
    loop:
        out x, 32
        jmp !osre bad
        mov isr, x
        push
        jmp loop
    bad:
        irq wait 7
    """)
    h.load(p)
    h.configure(0, p, autopull=True, pull_thresh=32, out_shift_right=right)
    words = [0xDEADBEEF, 0x01234567, 0x89ABCDEF, 0xFFFFFFFF, 0x80000001]
    sched = {0: words[0], 1: words[1], 30: words[2], 31: words[3], 60: words[4]}

    def host(j, lm):
        if j in sched and len(lm.sms[0].txf) < 2:
            return ("put", 0, sched.pop(j))
        if lm.sms[0].rxf:
            return ("get", 0)
    h.run(100, host)
    assert h.reads == words and not h.lm.irq
    assert h.lm.sms[0].stalls > 20
    h.compare()


def test_audit_autopull_32_mixed_widths_rtl():
    """Threshold 32 reached by 8 + 24, then out 32 with a background refill pending."""
    h = Harness()
    p = assemble("""
    .wrap_target
        out y, 8
        out x, 24
        out isr, 32
        push
    .wrap
    """)
    h.load(p)
    h.configure(0, p, autopull=True, pull_thresh=32, out_shift_right=False)
    h.run(80, feeder(0, [0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00, 0x0F0F0F0F, 0xF0F0F0F0]))
    assert h.reads[:2] == [0x55667788, 0xDDEEFF00]
    h.compare()


# ------------------------------------------------------------------ same-pin conflicts

def test_audit_sideset_and_instruction_same_pin_rtl():
    """Side-set and the instruction write the same pin in one cycle (set, out, mov, pindirs)."""
    h = Harness()
    p = assemble("""
    .side_set 1 opt
        set pins, 1     side 0
        set pins, 0     side 1
        out pins, 2     side 0
        mov pins, ~null side 0
        mov pins, null  side 1
        set pindirs, 0  side 1
        set pindirs, 1  side 0
        nop             side 0
    """)
    h.load(p)
    h.configure(0, p, set_base=16, set_count=1, out_base=16, out_count=2, sideset_base=16)
    h.set_pins(3 << 16, 0, dirs=3 << 16)
    h.put(0, 0b10)
    h.run(12, None)
    h.compare()

    h2 = Harness()
    p2 = assemble("""
    .side_set 1 pindirs
        set pindirs, 1  side 0
        set pindirs, 0  side 1
        out pindirs, 1  side 1
        nop             side 0
    """)
    h2.load(p2)
    h2.configure(0, p2, set_base=17, set_count=1, out_base=17, sideset_base=17)
    h2.set_pins(0, 0)
    h2.put(0, 0)
    h2.run(8, None)
    h2.compare()


def test_audit_both_sms_write_one_pin_rtl():
    """ISA.md: when two SMs write the same pin in one cycle, the higher-numbered SM wins.
    Both run in lock step (started by GO), every write type, side-set included."""
    h = Harness()
    a = assemble("""
    .side_set 1 opt
        set pins, 1
        set pindirs, 1
        nop side 1
        mov pins, ~null
        irq wait 0
    """)
    b = assemble("""
    .side_set 1 opt
        set pins, 0
        set pindirs, 0
        nop side 0
        mov pins, null
        irq wait 1
    """)
    h.load(a, 0)
    h.load(b, 8)
    h.configure(0, a, 0, set_base=17, set_count=1, out_base=17, out_count=1, sideset_base=17)
    h.configure(1, b, 8, set_base=17, set_count=1, out_base=17, out_count=1, sideset_base=17)
    h.set_pins(1 << 17, 1 << 17, dirs=1 << 17)
    h.run(8, None, enable=(0, 1))
    st = h.model_states
    assert [(s[0] >> 17) & 1 for s in st[:4]] == [0, 0, 0, 0]       # SM1 wins every write
    assert (st[1][1] >> 17) & 1 == 0                                 # pindirs too
    h.compare()


# ------------------------------------------------------------------ IRQ conflicts

def test_audit_irq_set_and_clear_same_cycle_rtl():
    """ISA.md: for IRQ flags a set wins over a clear; every SM sees flags as at the start of the
    cycle. SM0 sets while SM1 clears (both orders), and `wait 1 irq` clears in the same cycle as
    a set by the other SM."""
    h = Harness()
    a = assemble("""
        irq 2
        irq clear 3
        nop
        irq 4
        irq wait 6
    """)
    b = assemble("""
        irq clear 2
        irq 3
        nop
        wait 1 irq 4
        irq clear 6
    """)
    h.load(a, 0)
    h.load(b, 8)
    h.configure(0, a, 0)
    h.configure(1, b, 8)
    h.run(14, None, enable=(0, 1))
    st = h.model_states
    assert st[0][2] & 4 and st[1][2] & 8        # sets win over clears in both directions
    h.compare()


def test_audit_irq_wait_cleared_on_set_cycle_rtl():
    """`irq wait n` sets the flag on its first cycle while the other SM clears it in that cycle:
    the set wins, so the waiter stalls until a later clear."""
    h = Harness()
    a = assemble("""
        irq wait 1
        set x, 5
        irq wait 0
    """)
    b = assemble("""
        irq clear 1
        nop [3]
        irq clear 1
        irq wait 2
    """)
    h.load(a, 0)
    h.load(b, 8)
    h.configure(0, a, 0)
    h.configure(1, b, 8)
    h.run(12, None, enable=(0, 1))
    assert h.lm.sms[0].x == 5 and h.lm.sms[0].stalls >= 4
    h.compare()


# ------------------------------------------------------------------ wait match

def test_audit_wait_match_wrapping_in_base_rtl():
    """`wait match` with in_base 20: the masked group wraps from pin 23 to pins 0-3 (ui_in)."""
    h = Harness()
    p = assemble("""
        wait match
        irq 1
        wait match [2]
        irq wait 2
    """)
    h.load(p)
    h.configure(0, p, in_base=20, match_mask=0b1001_0110, match_value=0b0001_0100)

    class Drive:          # pins 20..23 and 0..3 driven from a schedule
        def __init__(self):
            self.v = 0xFF
        def drive(self):
            d = {20 + i: (self.v >> i) & 1 for i in range(4)}
            d.update({i: (self.v >> (4 + i)) & 1 for i in range(4)})
            return d
        def tick(self, cycle, level):
            seq = [0xFF, 0x14, 0x14, 0x15, 0x94, 0x14, 0x16, 0x1C]
            self.v = seq[min(cycle // 3, len(seq) - 1)]
    h.lm.devices.append(Drive())
    h.run(40, None)
    assert h.lm.irq & 2
    h.compare()


# ------------------------------------------------------------------ line coder at FIFO boundaries

@pytest.mark.parametrize("stuff_n", [1, 2, 6])
def test_audit_stuffing_at_fifo_empty_rtl(stuff_n):
    """TX: the stuffed bit falls due exactly when autopull finds the FIFO empty (data ends in a run
    of ones): it still goes out with its full delay, then OUT stalls. RX: a stuffed bit is dropped
    even while the RX FIFO is full (ISA.md: a stuffed bit consumes or produces no data)."""
    h = Harness()
    tx, rx = program("nrzi_tx"), program("nrzi_rx")
    h.load(tx, 0)
    h.load(rx, 4)
    h.configure(0, tx, 0, clkdiv=1, out_base=16, autopull=True, pull_thresh=8, nrzi_out=True, stuff_n=stuff_n)
    h.configure(1, rx, 4, clkdiv=1, in_base=16, autopush=True, push_thresh=8, nrzi_in=True, stuff_n=stuff_n)
    h.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
    pkt = [0x80, 0xFF, 0xFF, 0xFC, 0x3F, 0xFF]
    words = list(pkt)
    gaps = {150, 151, 152}

    def host(j, lm):
        if words and len(lm.sms[0].txf) < 2 and not (300 < j < 420):     # starve the TX FIFO
            return ("put", 0, words.pop(0))
        if lm.sms[1].rxf and j > 500 and j not in gaps:                  # let the RX FIFO fill
            return ("get", 1)
    h.run(8 * 8 * (len(pkt) + 4) + 300, host, enable=(0, 1))
    assert h.lm.sms[0].stalls > 0
    h.compare()


# ------------------------------------------------------------------ restart while stalled

class RestartHarness(Harness):
    """Adds a host CTRL write (enable + restart) to the run. The model has no restart, so this
    harness applies what the register map says (docs/ISA.md CTRL: bit 0 enable, bit 1 restart) and
    what start_cfg relies on: the SM's state and both FIFOs are reset, PC <- start_pc. Timing as
    for every host write: the write lands at the edge of the cycle it is issued in; the restart
    takes effect at the next edge, which therefore runs no instruction of that SM."""

    def run_with_ctrl(self, cycles, ctrl_at, n, value, start_pc, host=None, enable=(0,)):
        from loom.model import crc_start
        lm = self.lm
        self._bus(0x44, sum(1 << k for k in enable))
        for k in enable:
            lm.sms[k].enabled = True
        self.setup_lines = len(self.lines)
        lm.settle(ext=0xFFFFFF)   # the setup clocks drive no pins from outside
        self.model_states = []
        pending = False
        for j in range(cycles):
            sm = lm.sms[n]
            if pending:
                was = sm.enabled
                sm.enabled = False             # restart edge: this SM does not step
                lm.step()
                sm.enabled = was
                sm.pc, sm.x, sm.y, sm.isr, sm.osr = start_pc, 0, 0, 0, 0
                sm.isr_cnt, sm.osr_cnt, sm.crc, sm.crc_on = 0, 32, crc_start(sm.cfg), False
                sm.delay = sm.div_cnt = 0
                sm.irq_wait = False
                sm.tx_line, sm.rx_prev, sm.tx_ones, sm.rx_ones = 1, 1, 0, 0
                sm.txf.clear()
                sm.rxf.clear()
                pending = False
                line = [0xFFFFFF, 0, 0, 0, 0]
            else:
                op = host(j, lm) if host else None
                lm.step()
                line = [0xFFFFFF, 0, 0, 0, 0]
                if j == ctrl_at:
                    sm.enabled = bool(value & 1)
                    pending = bool(value & 2)
                    line = [0xFFFFFF, 1, 0, 0x20 + 0x10 * n, value]
                elif op and op[0] == "put":
                    assert lm.put(op[1], op[2])
                    line = [0xFFFFFF, 1, 0, 0x20 + 0x10 * op[1] + 9, op[2]]
                elif op and op[0] == "get":
                    self.reads.append(lm.get(op[1]))
                    line = [0xFFFFFF, 0, 1, 0x20 + 0x10 * op[1] + 10, 0]
            self.lines.append(tuple(line))
            self.model_states.append(self.snapshot())


@pytest.mark.parametrize("ctrl", [2, 3])
@pytest.mark.parametrize("stall", ["pull", "push", "irq", "wait"])
def test_audit_restart_while_stalled_rtl(ctrl, stall):
    """Restart (CTRL bit 1, with and without enable) while the SM is stalled with side-set held
    and data in its FIFOs."""
    body = {"pull": "pull block side 1",
            "push": "push block side 1",
            "irq": "irq wait 3 side 1",
            "wait": "wait 0 gpio 5 side 1"}[stall]
    h = RestartHarness()
    p = assemble(f"""
    .side_set 1
        set x, 9    side 0
        in x, 32    side 0
        push        side 0
        push        side 0
        pull        side 0
        pull        side 0
        set crc, 1  side 0
        out null, 8 side 0
        {body}
        set y, 1    side 0
    """)
    h.load(p)
    h.configure(0, p, sideset_base=18, crc_width=8, crc_poly=0x8C)
    h.set_pins(1 << 18, 0, dirs=1 << 18)
    for w in (0x12345678, 0x9ABCDEF0):
        h.put(0, w)
    h.run_with_ctrl(40, 16, 0, ctrl, start_pc=0,
                    host=(lambda j, lm: ("put", 0, 0x55) if j == 20 and len(lm.sms[0].txf) < 2 else None))
    h.compare()


# ------------------------------------------------------------------ side-set width

@pytest.mark.parametrize("bits,opt", [(3, True), (4, False), (4, True), (5, False)])
def test_audit_sideset_widths_rtl(bits, opt):
    """ISA.md: `.side_set N [opt]` takes the top bits of the 5-bit field; the assembler accepts
    any N that fits (N + opt <= 5). Each accepted width must behave the same on the RTL."""
    h = Harness()
    vals = [(5 * i + 3) % (1 << bits) for i in range(6)]
    src = f".side_set {bits}{' opt' if opt else ''}\n" + "\n".join(f"nop side {v}" for v in vals)
    p = assemble(src)
    h.load(p)
    h.configure(0, p, sideset_base=16)
    h.set_pins(0x1F << 16, 0, dirs=0x1F << 16)
    h.run(10, None)
    got = [(s[0] >> 16) & ((1 << bits) - 1) for s in h.model_states[:6]]
    assert got == vals
    h.compare()


# ------------------------------------------------------------------ pin bases past pin 23

@pytest.mark.parametrize("base", [24, 25, 26, 31])
def test_audit_in_base_wraps_mod_24_rtl(base):
    """PINCTRL in_base is a 5-bit field (0-31). The model reads pin (in_base + i) mod 24
    (loom/model.py Loom._read), so in_base 26 reads pins 2, 3, ... like in_base 2. `mov x, pins`,
    `in pins` and `wait match` must read the same pins on the RTL."""
    h = Harness()
    p = assemble("""
        mov x, pins
        in pins, 8
        mov y, ::pins
        irq 0
    """)
    h.load(p)
    h.configure(0, p, in_base=base)
    h.set_pins(0xFF << 8, 0xA5 << 8)
    h.run(6, None)
    sm = h.lm.sms[0]
    from loom.model import Loom
    ref = Loom()
    ref.set_pins(0xFF << 8, 0xA5 << 8)
    assert sm.x == ref._read(base % 24)          # the model wraps modulo 24
    h.compare()
