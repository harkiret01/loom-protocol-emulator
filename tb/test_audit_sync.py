"""Audit of the input synchronizer (docs/ISA.md "Pins", "Input synchronization", "Round trip",
"Same-cycle conflicts"), on the model and on the RTL.

Every test here checks the model against values worked out from the spec text (an oracle written
independently of loom/model.py), then compares the RTL with the model clock by clock. The oracle:
an instruction issued in clock t (one Loom.step) sees
  * a pin the chip drives (uo_out, or uio with its direction bit set at the start of clock t): the
    output latch as it was at the start of clock t;
  * any other pin: the pad level two clocks earlier, i.e. the pad as fed into clock t-2
    (the two setup clocks before a run feed all ones).
The pad of a uio pin carries the chip's own drive while its direction bit is set.

Same-cycle conflicts covered: direction bits toggled (by the program, by side-set, by the other SM
and by the host) while a device drives or a program reads the pin; wait/jmp pin on such pins; host
PIN_OUT/PIN_OE writes mid-run; a reset in the middle of a run (the synchronizer has no reset);
clkdiv > 1; wait match over several pins, some driven by the chip and some from outside;
in_base / wait-pin indexes that wrap past pin 23.
"""
import os
import random

import pytest

from loom import isa
from loom.asm import assemble
from loom.devices import SpiTarget
from loom.host import program
from tb.compare import Harness

ALL = 0xFFFFFF


# ------------------------------------------------------------------ harness with host pin writes

class SyncHarness(Harness):
    """Harness.run plus host PIN_OUT / PIN_OE writes in the middle of a run, a pin-level read
    every clock by default, and a record of what each clock started from (for the oracle).

    Host ops (one per clock, as on the register bus):
      ("pin_out", v) / ("pin_oe", v)  full-register write of 0x40 / 0x41, lands at this clock's edge
      ("level",)                      read 0x43
      ("reset",)                      rst_n low for this clock
      ("put", n, w) / ("get", n)      FIFO traffic
    """

    def run(self, cycles, host=None, enable=(0,)):
        lm = self.lm
        self._bus(0x44, sum(1 << n for n in enable))
        for n in enable:
            lm.sms[n].enabled = True
        self.setup_lines = len(self.lines)
        lm.settle(ext=ALL)
        self.model_states = []
        self.pre = []            # (ext, pin_out, pin_oe) at the start of each clock
        self.read_at = []        # clock of each 0x43 read
        for j in range(cycles):
            ext = lm.level & ALL
            self.pre.append((ext, lm.pin_out & ALL, lm.pin_oe & ALL))
            op = host(j, lm) if host else None
            lm.step()
            line = [ext, 0, 0, 0, 0]
            if op is None:
                pass
            elif op[0] == "level":
                self.reads.append(lm.level_reg())
                self.read_at.append(j)
                line = [ext, 0, 1, 0x43, 0]
            elif op[0] == "pin_out":
                lm.set_pins(ALL, op[1])
                line = [ext, 1, 0, 0x40, op[1] & ALL]
            elif op[0] == "pin_oe":
                lm.set_pins(ALL, lm.pin_out, dirs=op[1] & ALL)
                line = [ext, 1, 0, 0x41, op[1] & ALL]
            elif op[0] == "reset":
                lm.hw_reset()
                line = [ext, 2, 0, 0, 0]
            elif op[0] == "put":
                assert lm.put(op[1], op[2])
                line = [ext, 1, 0, 0x20 + 0x10 * op[1] + 9, op[2]]
            elif op[0] == "get":
                self.reads.append(lm.get(op[1]))
                self.read_at.append(None)
                line = [ext, 0, 1, 0x20 + 0x10 * op[1] + 10, 0]
            else:
                raise ValueError(op)
            self.lines.append(tuple(line))
            self.model_states.append(self.snapshot())

    def oracle(self, t):
        """Pins as docs/ISA.md says an instruction issued in clock t sees them."""
        _, out, oe = self.pre[t]
        ext = self.pre[t - 2][0] if t >= 2 else ALL
        v = 0
        for p in range(isa.NUM_PINS):
            driven = p in isa.OUTPUT_ONLY or (p not in isa.INPUT_ONLY and (oe >> p) & 1)
            v |= (((out if driven else ext) >> p) & 1) << p
        return v

    def check_level_reads(self):
        got = [(t, r) for t, r in zip(self.read_at, self.reads) if t is not None]
        for t, r in got:
            assert r == self.oracle(t), f"clock {t}: 0x43 model {r:#08x} spec {self.oracle(t):#08x}"
        return len(got)


def bit(v, p):
    return (v >> p) & 1


def pcs(h, sm=0):
    return [s[3 + 12 * sm] for s in h.model_states]


def first(seq, pred):
    return next(i for i, v in enumerate(seq) if pred(v))


# ------------------------------------------------------------------ devices

class Step:
    """Pulls `pin` low from cycle `at` on (trace[at - 1] is the first low pad)."""

    def __init__(self, pin, at, until=None):
        self.pin, self.at, self.until, self.now = pin, at, until, 0

    def drive(self):
        on = self.now >= self.at and (self.until is None or self.now < self.until)
        return {self.pin: 0} if on else {}

    def tick(self, cycle, level):
        self.now = cycle + 1


class Echo:
    """Answers at once: pulls `dst` low while it sees `src` high (or low with invert)."""

    def __init__(self, src, dst, invert=False):
        self.src, self.dst, self.invert, self.v = src, dst, invert, 0

    def drive(self):
        return {self.dst: 0} if self.v else {}

    def tick(self, cycle, level):
        self.v = bit(level, self.src) ^ self.invert


class DelayedSpiTarget(SpiTarget):
    """A mode-0 SPI target whose MISO reaches the pad `lag` clocks after its shift edge."""

    def __init__(self, lag, **kw):
        super().__init__(**kw)
        self.lag, self.hist = lag, []

    def drive(self):
        return self.hist[-1 - self.lag] if len(self.hist) > self.lag else {self.miso: 1}

    def tick(self, cycle, level):
        super().tick(cycle, level)
        self.hist.append(SpiTarget.drive(self))


# ------------------------------------------------------------------ direction switching

def test_audit_sideset_pindirs_on_the_pin_being_read_rtl():
    """The instruction's own side-set changes the direction of the pin it reads: it reads the pin as
    it was at the start of the clock. Pin 16, latch 0, pull-up outside."""
    p = assemble("""
    .side_set 1 opt pindirs
        in pins, 1 side 1     ; released at the start: pull-up (1); drives from the edge
        in pins, 1            ; driven: latch (0)
        in pins, 1 side 0     ; still driven at the start: 0; released from the edge
        in pins, 1            ; synchronizer: own drive (0)
        in pins, 1            ; own drive (0)
        in pins, 1            ; pull-up (1)
        in pins, 1            ; 1
        irq wait 0
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, sideset_base=16, in_base=16, in_shift_right=False)
    h.set_pins(1 << 16, 0, dirs=0)
    h.run(12, lambda j, lm: ("level",))
    assert h.lm.sms[0].isr == 0b1000011, bin(h.lm.sms[0].isr)
    h.check_level_reads()
    h.compare()


@pytest.mark.parametrize("latch", [0, 1])
def test_audit_wait_on_pin_released_by_program_rtl(latch):
    """`set pindirs, 0` then `wait 1 pin`: with latch 0 the wait holds for exactly two clocks (own
    drive in the synchronizer), then sees the pull-up. With latch 1 it passes at once."""
    p = assemble("""
        set pindirs, 1 [3]
        set pindirs, 0
        wait 1 pin 0
        set y, 1
        irq wait 0
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, set_base=18, set_count=1, in_base=18)
    h.set_pins(1 << 18, latch << 18, dirs=0)
    h.run(16, lambda j, lm: ("level",))
    pc = pcs(h)
    # set pindirs, 0 issues in clock 4; the wait issues in clock 5
    done = first(range(len(pc)), lambda t: pc[t] == 3)
    assert done == (5 if latch else 7), (done, pc)
    h.check_level_reads()
    h.compare()


@pytest.mark.parametrize("clkdiv", [1, 2, 3])
def test_audit_jmp_pin_round_trip_rtl(clkdiv):
    """Round trip (docs/ISA.md): the program raises pin 16, a device answers at once by pulling
    pin 17 low; `jmp pin` on 17 sees the answer in the first instruction issued 3 or more clocks
    after the edge."""
    p = assemble("""
        set pins, 1
    top:
        jmp pin top
        set y, 1
        irq wait 0
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, clkdiv=clkdiv, set_base=16, set_count=1, jmp_pin=17)
    h.set_pins(1 << 16, 0, dirs=1 << 16)
    h.lm.devices.append(Echo(16, 17))
    h.run(20, lambda j, lm: ("level",))
    pc = pcs(h)
    issued = [t for t in range(len(pc)) if (t + 1) % clkdiv == 0]     # clock of every issue
    edge = issued[0]                                                    # set pins, 1
    exit_ = first(range(len(pc)), lambda t: pc[t] == 2)
    assert exit_ == min(t for t in issued if t >= edge + 3), (exit_, issued)
    h.check_level_reads()
    h.compare()


def test_audit_other_sm_switches_direction_in_the_same_clock_rtl():
    """SM0 drives pin 20 (latch 1) and releases it; SM1 reads it every clock. In the clock where SM0
    sets the direction bit SM1 still reads the outside level (a device holds it low); afterwards
    the latch; after release, two clocks of the pad (the device wins the contention: 0) and then 0
    from the device."""
    p0 = assemble("""
        nop [3]
        set pindirs, 1 [3]
        set pindirs, 0
        irq wait 0
    """)
    p1 = assemble("""
    .wrap_target
        in pins, 1
    .wrap
    """)
    h = SyncHarness()
    h.load(p0, 0)
    h.load(p1, 8)
    h.configure(0, p0, 0, set_base=20, set_count=1)
    h.configure(1, p1, 8, in_base=20, in_shift_right=False)
    h.set_pins(1 << 20, 1 << 20, dirs=0)
    h.lm.devices.append(Step(20, 0, until=14))
    h.run(24, lambda j, lm: ("level",), enable=(0, 1))
    expect = 0
    for t in range(24):
        expect = ((expect << 1) | bit(h.oracle(t), 20)) & 0xFFFFFFFF
    assert h.lm.sms[1].isr == expect, (bin(h.lm.sms[1].isr), bin(expect))
    # in clock 4 (set pindirs, 1) SM1 reads the outside 0; in 5..8 the latch 1
    seq = [bit(h.oracle(t), 20) for t in range(24)]
    assert seq[4] == 0 and seq[5:9] == [1, 1, 1, 1], seq
    h.check_level_reads()
    h.compare()


# ------------------------------------------------------------------ host pin writes mid-run

def test_audit_host_pin_oe_write_mid_run_rtl():
    """Host releases and re-takes a pin (PIN_OE writes) while a program samples it every clock."""
    p = assemble("""
    .wrap_target
        in pins, 1
    .wrap
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, in_base=16, in_shift_right=False)
    h.set_pins(1 << 16, 0, dirs=1 << 16)                   # driving 0
    ops = {5: ("pin_oe", 0), 12: ("pin_oe", 1 << 16), 13: ("pin_oe", 0), 20: ("pin_out", 1 << 16),
           21: ("pin_oe", 1 << 16), 22: ("pin_oe", 0)}
    h.run(30, lambda j, lm: ops.get(j, ("level",)))
    seq = [bit(h.oracle(t), 16) for t in range(30)]
    expect = 0
    for b in seq:
        expect = ((expect << 1) | b) & 0xFFFFFFFF
    assert h.lm.sms[0].isr == expect, (bin(h.lm.sms[0].isr), seq)
    # released at the edge of clock 5: clocks 6, 7 still read the own drive, clock 8 the pull-up
    assert seq[5:9] == [0, 0, 0, 1], seq
    # re-taken at clock 12's edge and released again at 13's (driven for one clock only): 13 reads
    # the latch (0); 14 the pad fed into clock 12 (pull-up: the drive had not started); 15 the pad
    # fed into 13 (own drive 0); 16 the pull-up. "For two clocks after a program clears a direction
    # bit, the pin still reads the level the chip was driving" holds only for drives of 2+ clocks.
    assert seq[13:17] == [0, 1, 0, 1], seq
    # latch 1 from clock 20, driven from 21's edge, released at 22's: 22 reads the latch (1), 23 the
    # pad of clock 21 (still released: pull-up 1), 24 the pad of clock 22 (own drive 1), 25 pull-up
    assert seq[22:26] == [1, 1, 1, 1], seq
    h.check_level_reads()
    h.compare()


def test_audit_host_pin_out_and_sm_write_same_clock_rtl():
    """A host PIN_OUT write and a `set pins` in the same clock: the register map says the host
    write sets the latch register; both sides must agree on who wins."""
    p = assemble("""
    .wrap_target
        set pins, 1
        set pins, 0
    .wrap
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, set_base=8, set_count=1)
    h.run(12, lambda j, lm: ("pin_out", 0x0F00) if j in (3, 6) else ("level",))
    h.check_level_reads()
    h.compare()


# ------------------------------------------------------------------ reset mid-run

def test_audit_reset_mid_run_keeps_synchronizer_rtl():
    """The synchronizer has no reset: after a mid-run reset, 0x43 still shows the chip's own uio
    drive from before the reset for two clocks, and outside edges keep their two-clock latency
    across the reset."""
    p = assemble("""
    .wrap_target
        set pins, 0
        set pins, 1
    .wrap
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, set_base=17, set_count=1)
    h.set_pins(3 << 16, 0, dirs=3 << 16)                   # 16 driven 0; 17 toggled by the program
    h.lm.devices.append(Step(3, 9, until=11))              # a short low pulse on ui_in[3] at the reset
    ops = {9: ("reset",)}
    h.run(20, lambda j, lm: ops.get(j, ("level",)))
    reads = dict(zip(h.read_at, h.reads))
    # reset in clock 9 clears the direction bits at its edge: clocks 10 and 11 still read the own
    # drive (0), clock 12 the pull-up
    assert [bit(reads[t], 16) for t in (8, 10, 11, 12)] == [0, 0, 0, 1], reads
    # the pulse is on the pad in the clocks fed into 9 and 10: seen in 11 and 12
    assert [bit(reads[t], 3) for t in (10, 11, 12, 13)] == [1, 0, 0, 1], reads
    h.check_level_reads()
    h.compare()


# ------------------------------------------------------------------ clkdiv and short pulses

@pytest.mark.parametrize("clkdiv", [2, 3])
@pytest.mark.parametrize("phase", [0, 1, 2])
def test_audit_one_clock_pulse_with_clkdiv_rtl(clkdiv, phase):
    """A one-clock low pulse on ui_in[4]; `in pins, 1` every instruction cycle at clkdiv 2 or 3.
    The SM sees it only if it issues exactly when the pulse leaves the synchronizer."""
    p = assemble("""
    .wrap_target
        in pins, 1
    .wrap
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, clkdiv=clkdiv, in_base=4, in_shift_right=False)
    at = 10 + phase
    h.lm.devices.append(Step(4, at, until=at + 1))
    n = 30
    h.run(n, lambda j, lm: ("level",))
    expect = 0
    for t in range(n):
        if (t + 1) % clkdiv == 0:
            expect = ((expect << 1) | bit(h.oracle(t), 4)) & 0xFFFFFFFF
    assert h.lm.sms[0].isr == expect, (bin(h.lm.sms[0].isr), bin(expect))
    seen_pulse = any(bit(h.oracle(t), 4) == 0 for t in range(n) if (t + 1) % clkdiv == 0)
    assert seen_pulse == ((at + 3) % clkdiv == 0), (seen_pulse, at)   # seen in clock at + 2
    h.check_level_reads()
    h.compare()


# ------------------------------------------------------------------ wait match over several pins

@pytest.mark.parametrize("clkdiv", [1, 2])
def test_audit_wait_match_mixed_driven_and_outside_pins_rtl(clkdiv):
    """`wait match` over pin 16 (driven by the program: seen at once), pin 17 (a device's answer to
    16: seen 3 clocks after the edge) and ui_in[3] (a device step later): the wait completes in
    the first issue where all three hold in the synchronized view."""
    p = assemble("""
        set pins, 1
        wait match
        set y, 1
        irq wait 0
    """)
    h = SyncHarness()
    h.load(p)
    mask = (1 << 0) | (1 << 1) | (1 << 11)                 # pins 16, 17, (16 + 11) % 24 = 3
    value = (1 << 0)                                        # 16 high, 17 low, 3 low
    h.configure(0, p, clkdiv=clkdiv, set_base=16, set_count=1, in_base=16, match_mask=mask, match_value=value)
    h.set_pins(1 << 16, 0, dirs=1 << 16)
    h.lm.devices.append(Echo(16, 17))
    h.lm.devices.append(Step(3, 7))
    h.run(30, lambda j, lm: ("level",))
    pc = pcs(h)
    issued = [t for t in range(30) if (t + 1) % clkdiv == 0]

    def ok(t):
        lv = h.oracle(t)
        rel = sum(bit(lv, (16 + i) % 24) << i for i in range(24))
        return (rel & mask) == value

    want = min(t for t in issued[1:] if ok(t))
    got = first(range(len(pc)), lambda t: pc[t] == 2)
    assert got == want, (got, want)
    h.check_level_reads()
    h.compare()


def test_audit_wait_match_one_clock_window_rtl():
    """Two outside pins whose match lasts one clock in the synchronized view: `wait match` at
    clkdiv 1 must catch it."""
    p = assemble("""
        wait match
        set y, 1
        irq wait 0
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, in_base=5, match_mask=0b11, match_value=0b00)   # pins 5 and 6 both low
    h.lm.devices.append(Step(5, 10, until=14))
    h.lm.devices.append(Step(6, 13, until=20))                        # both low only in the pad fed into clock 13
    h.run(30, lambda j, lm: ("level",))
    got = first(range(30), lambda t: pcs(h)[t] == 1)
    want = first(range(30), lambda t: bit(h.oracle(t), 5) == 0 and bit(h.oracle(t), 6) == 0)
    assert got == want, (got, want)
    h.check_level_reads()
    h.compare()


# ------------------------------------------------------------------ wrapping pin indexes

@pytest.mark.parametrize("in_base,n,pin", [(31, 19, 2), (30, 30, 12), (29, 23, 4), (24, 18, 18), (27, 31, 10)])
def test_audit_wait_pin_index_wraps_rtl(in_base, n, pin):
    """`wait 0 pin n` reads pin (in_base + n) mod 24 for in_base, n up to 31 (sums up to 62)."""
    assert (in_base + n) % 24 == pin
    p = assemble(f"""
        wait 0 pin {n}
        set y, 1
        irq wait 0
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, in_base=in_base)
    if 8 <= pin < 16:                                       # uo_out: reads its latch; host drops it
        h.set_pins(1 << pin, 1 << pin)
        ops = {9: ("pin_out", 0)}
    else:
        h.lm.devices.append(Step(pin, 9))
        ops = {}
    h.run(24, lambda j, lm: ops.get(j, ("level",)))
    got = first(range(24), lambda t: pcs(h)[t] == 1)
    want = first(range(24), lambda t: bit(h.oracle(t), pin) == 0)
    assert got == want, (got, want)
    h.check_level_reads()
    h.compare()


@pytest.mark.parametrize("in_base", [20, 26, 31])
def test_audit_in_pins_24_across_wrap_with_sync_rtl(in_base):
    """`in pins, 24` / `mov x, pins` across pin 23 -> 0 with outside, driven and released pins."""
    p = assemble("""
    .wrap_target
        in pins, 24
        mov x, pins
        push noblock
    .wrap
    """)
    h = SyncHarness()
    h.load(p)
    h.configure(0, p, in_base=in_base, in_shift_right=True)
    h.set_pins(0xFF << 8 | 0xF0 << 16, 0x5A << 8 | 0x30 << 16, dirs=0xF0 << 16)
    for pin, at in [(1, 3), (3, 4), (17, 5), (23, 6), (6, 8)]:
        h.lm.devices.append(Step(pin, at))
    ops = {7: ("pin_oe", 0x30 << 16)}
    h.run(30, lambda j, lm: ops.get(j, ("level",)) if j < 29 else ("get", 0))
    rot = lambda lv: sum(bit(lv, (in_base % 24 + i) % 24) << i for i in range(32))
    sm = h.lm.sms[0]
    # the last `mov x, pins` issued at a clock t = 3k + 1
    last = max(t for t in range(30) if t % 3 == 1)
    assert sm.x == rot(h.oracle(last)), (hex(sm.x), hex(rot(h.oracle(last))))
    h.check_level_reads()
    h.compare()


# ------------------------------------------------------------------ spi_mode0 target timing

@pytest.mark.parametrize("lag", [0, 1])
@pytest.mark.parametrize("clkdiv", [1, 2])
def test_audit_spi_mode0_target_answer_lag_rtl(lag, clkdiv):
    """docs/ISA.md: spi_mode0 reads MISO 4 clocks after SCK falls, so the target has 2 clocks after
    its shift edge to drive the bit. A target whose MISO reaches the pad 0 or 1 clock late must be
    read correctly."""
    h = SyncHarness()
    p = program("spi_mode0")
    h.load(p)
    h.configure(0, p, clkdiv=clkdiv, sideset_base=16, out_base=17, out_count=1, in_base=18,
                out_shift_right=False, in_shift_right=False, autopull=True, pull_thresh=8,
                autopush=True, push_thresh=8)
    pins = (1 << 16) | (1 << 17) | (1 << 19)
    h.set_pins(pins, 0, dirs=pins)
    reply = bytes([0x9F, 0x12, 0x34, 0xAB])
    tgt = DelayedSpiTarget(lag, sck=16, mosi=17, miso=18, cs=19, reply=reply)
    h.lm.devices.append(tgt)
    sent = [0x03, 0x00, 0x10, 0x5A]
    words = [b << 24 for b in sent]

    def host(j, lm):
        if words and len(lm.sms[0].txf) < 2:
            return ("put", 0, words.pop(0))
        if lm.sms[0].rxf:
            return ("get", 0)
        return ("level",)

    h.run(300 * clkdiv, host)
    got = [w & 0xFF for t, w in zip(h.read_at, h.reads) if t is None]
    assert tgt.received == sent and got == list(reply), (tgt.received, [hex(g) for g in got])
    h.check_level_reads()
    h.compare()


# ------------------------------------------------------------------ randomized, with the oracle

@pytest.mark.parametrize("seed", range(int(os.environ.get("LOOM_FUZZ", "12"))))
def test_audit_sync_random_rtl(seed):
    """Random programs biased to pin traffic (set/out/mov/side-set on pins and pindirs, in/mov/wait/
    jmp pin/wait match reads), two SMs, random clkdiv, devices pulling random pins low (also
    against the chip's own drive), host PIN_OUT/PIN_OE writes, resets, and a 0x43 read in every
    other clock checked against the spec oracle."""
    rnd = random.Random(1000 + seed)
    pool = ["set pindirs, {v}", "set pins, {v}", "mov pindirs, ~pins", "mov pins, ~pins", "out pindirs, {n}",
            "out pins, {n}", "in pins, {n}", "mov x, pins", "mov isr, pins", "jmp pin {a}", "wait {b} pin {i}",
            "wait {b} gpio {g}", "wait match", "mov pindirs, x", "set x, {v}", "push noblock", "nop",
            "mov osr, ~pins", "jmp {a}"]
    lines = [".side_set 1 opt pindirs" if rnd.random() < .5 else ".side_set 1 opt"]
    for k in range(16):
        ins = rnd.choice(pool).format(v=rnd.randrange(32), n=rnd.randint(1, 24), a=rnd.randrange(16),
                                      b=rnd.randrange(2), i=rnd.randrange(32), g=rnd.randrange(24))
        if rnd.random() < .5:
            ins += f" side {rnd.randrange(2)}"
        if rnd.random() < .3:
            ins += f" [{rnd.randrange(4)}]"
        lines.append(ins)
    p = assemble("\n".join(lines))
    h = SyncHarness()
    h.load(p, 0)
    h.load(p, 16)
    for n in range(2):
        h.configure(n, p, 16 * n, clkdiv=rnd.choice([1, 1, 2, 3]),
                    out_base=rnd.randrange(32), out_count=rnd.randint(1, 8),
                    set_base=rnd.randrange(32), set_count=rnd.randint(1, 5),
                    in_base=rnd.randrange(32), sideset_base=rnd.randrange(32), jmp_pin=rnd.randrange(24),
                    match_mask=rnd.getrandbits(24) & rnd.getrandbits(24), match_value=rnd.getrandbits(24))
    h.set_pins(ALL, rnd.getrandbits(24), dirs=rnd.getrandbits(24))

    class Puller:
        def __init__(self):
            self.v = 0
        def drive(self):
            return {q: 0 for q in range(24) if (self.v >> q) & 1}
        def tick(self, cycle, level):
            if rnd.random() < .4:
                self.v ^= 1 << rnd.choice(list(range(8)) + list(range(16, 24)))

    h.lm.devices.append(Puller())

    def host(j, lm):
        r = rnd.random()
        if r < .04:
            return ("pin_oe", rnd.getrandbits(24))
        if r < .08:
            return ("pin_out", rnd.getrandbits(24))
        if r < .085 and j > 450:                     # late, so the programs run most of the time
            return ("reset",)
        if r < .12:
            n = rnd.randrange(2)
            if lm.sms[n].rxf:
                return ("get", n)
        if r < .15:
            n = rnd.randrange(2)
            if len(lm.sms[n].txf) < 2:
                return ("put", n, rnd.getrandbits(32))
        return ("level",) if j % 2 else None

    h.run(600, host, enable=(0, 1))
    assert h.check_level_reads() > 100
    h.compare()


# ------------------------------------------------------------------ run start (official harness)

def test_audit_run_start_released_pin_reads_own_drive_rtl():
    """docs/ISA.md: "A uio pad carries the chip's own drive too, so for two clocks after a program
    clears a direction bit, the pin still reads the level the chip was driving."

    The host drives pin 16 low (PIN_OUT 0, PIN_OE set) during setup, many clocks before GO, and the
    program releases it in its first instruction. On the chip the synchronizer has held the pad's
    own drive (0) since the PIN_OE write, so the next two instructions read 0, 0 and the third the
    pull-up: ISR 0b001 (shift left). test/test_audit.py::test_audit_run_start_own_drive_at_the_pins
    shows the chip doing this through its pads.

    The comparison harness (tb/compare.py) feeds the RTL ext = 0xFFFFFF in every setup clock and
    settles the model with ext=0xFFFFFF, i.e. without the own drive the spec puts on the pad, so the
    model and the RTL both read 1, 0, 1 (a glitch the chip cannot produce)."""
    p = assemble("""
        set pindirs, 0
        in pins, 1
        in pins, 1
        in pins, 1
        irq wait 0
    """)
    h = Harness()
    h.load(p)
    h.configure(0, p, set_base=16, set_count=1, in_base=16, in_shift_right=False)
    h.set_pins(1 << 16, 0, dirs=1 << 16)
    h.run(8)
    assert h.lm.sms[0].isr == 0b001, bin(h.lm.sms[0].isr)
    h.compare()
