"""Input synchronization (docs/ISA.md): a level driven from outside is seen two clocks after it
reaches the pad; a pin the chip drives is seen at once. Checked in the model and on the RTL."""
import pytest

from loom.asm import assemble
from tb.compare import Harness


class Step:
    """Drives one pin high, then low from cycle `at` on (open-drain style: only ever pulls low)."""

    def __init__(self, pin, at):
        self.pin, self.at, self.now = pin, at, 0

    def drive(self):
        return {self.pin: 0} if self.now >= self.at else {}

    def tick(self, cycle, level):
        self.now = cycle + 1


AT = 20
# each program reacts to pin 3 (ui_in[3]) or pin 18 (uio[2], input) going low by raising pin 16
PROGRAMS = {
    "wait_gpio": ("wait 0 gpio 3\nset pins, 1\nirq wait 0", 3, {}),
    "wait_pin": ("wait 0 pin 2\nset pins, 1\nirq wait 0", 18, {"in_base": 16}),
    "jmp_pin": ("top:\njmp pin top\nset pins, 1\nirq wait 0", 18, {"jmp_pin": 18}),
    "wait_match": ("wait match\nset pins, 1\nirq wait 0", 3, {"in_base": 3, "match_mask": 1, "match_value": 0}),
    "in_pins": ("top:\nin pins, 1\nmov x, isr\nmov isr, null\njmp x-- top\nset pins, 1\nirq wait 0", 3, {"in_base": 3}),
}
# pad edge seen in trace[AT - 1]; the reacting instruction's write shows LATENCY entries later
LATENCY = {"wait_gpio": 4, "wait_pin": 4, "jmp_pin": 4, "wait_match": 4, "in_pins": 9}


def first(trace, pin, value):
    return next(i for i, lv in enumerate(trace) if ((lv >> pin) & 1) == value)


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_outside_level_seen_two_clocks_late_rtl(name):
    src, pin, cfg = PROGRAMS[name]
    p = assemble(src)
    h = Harness()
    h.load(p)
    h.configure(0, p, set_base=16, set_count=1, **cfg)
    h.set_pins(1 << 16, 0, dirs=1 << 16)
    h.lm.devices.append(Step(pin, AT))
    h.run(AT + 30)
    edge = first(h.lm.trace, pin, 0)
    seen = first(h.lm.trace, 16, 1)
    assert seen - edge == LATENCY[name], (edge, seen)
    h.compare()


def test_own_output_seen_in_the_same_clock_rtl():
    """A pin the chip drives (uio with oe set) reads its latch at once, not through the synchronizer."""
    p = assemble("set pins, 1\nmov x, pins\nset pins, 0\nmov y, pins\nirq wait 0")
    h = Harness()
    h.load(p)
    h.configure(0, p, set_base=16, set_count=1, in_base=16)
    h.set_pins(1 << 16, 0, dirs=1 << 16)
    h.run(12)
    sm = h.lm.sms[0]
    assert sm.x & 1 == 1 and sm.y & 1 == 0
    h.compare()


def test_in_pins_samples_two_clocks_late_rtl():
    """`in pins, 1` every clock (wrap on itself): the ISR holds the last 32 samples, so the position of
    the 1 -> 0 step pins the latency to the exact clock."""
    p = assemble("in pins, 1")
    h = Harness()
    h.load(p)
    h.configure(0, p, in_base=3, wrap=0, wrap_target=0)
    h.lm.devices.append(Step(3, AT))
    h.run(AT + 20)
    isr = h.lm.sms[0].isr
    # shift right: the newest sample is bit 31. 18 zero samples after the pad drops; a one-flop
    # synchronizer would give 19 (0x1FFF), a three-flop one 17 (0x7FFF)
    assert isr == 0x3FFF, hex(isr)
    h.compare()


def test_own_driven_pin_reads_its_latch_when_a_device_pulls_low_rtl():
    """uio pin with oe set and latch 1 while an outside device pulls it low: the program reads the latch."""
    p = assemble("mov x, pins\nirq wait 0")
    h = Harness()
    h.load(p)
    h.configure(0, p, in_base=16)
    h.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
    h.lm.devices.append(Step(16, 0))
    h.run(10)
    assert h.lm.sms[0].x & 1 == 1
    h.compare()


def test_level_register_shows_outside_levels_two_clocks_late_rtl():
    """Host register 0x43 (pin levels) reads the synchronized levels: the RTL's reads are compared
    with the model's. trace[j] is the pad after clock j; the read in clock j shows what the two flops
    hold then, so the drop appears 3 entries later (1 for the trace offset, 2 for the flops)."""
    p = assemble("irq wait 0")
    h = Harness()
    h.load(p)
    h.configure(0, p)
    h.set_pins(1 << 16, 1 << 16, dirs=1 << 16)            # one driven pin, read from its latch
    h.lm.devices.append(Step(3, AT))
    h.run(AT + 8, lambda j, lm: ("level",))
    pad = [(lv >> 3) & 1 for lv in h.lm.trace]
    seen = [(r >> 3) & 1 for r in h.reads]
    assert seen.index(0) - pad.index(0) == 3, (pad, seen)
    assert all((r >> 16) & 1 for r in h.reads)
    h.compare()


def test_released_uio_pin_reads_own_drive_for_two_clocks_rtl():
    """A uio pad carries the chip's own drive: after `set pindirs, 0` the synchronizer still holds the
    level the chip was driving (0) for two clocks, then the pull-up (1)."""
    p = assemble("set pindirs, 1 [3]\nset pindirs, 0\nnop\nmov x, pins\nmov y, pins\nirq wait 0")
    h = Harness()
    h.load(p)
    h.configure(0, p, set_base=16, set_count=1, in_base=16)
    h.set_pins(0, 1 << 16, dirs=0)                          # latch 0: driving means pulling low
    h.run(16)
    sm = h.lm.sms[0]
    assert sm.x & 1 == 0 and sm.y & 1 == 1, (hex(sm.x), hex(sm.y))
    h.compare()
