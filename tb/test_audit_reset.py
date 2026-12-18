"""Audit: the configuration reset values (docs/ISA.md, "Reset values"; D-011).

A state machine enabled after power-on or a mid-run reset without its configuration being written
runs with CLKDIV 1, PINCTRL 0, EXECCTRL 0x0007C00, SHIFTCTRL 0x0008203 and CRC_POLY/MATCH 0. These
tests run every instruction class under those values, on both state machines, with pins changing
from outside, and then write only some of the registers (SHIFTCTRL, CRC_POLY, CTRL) after a reset,
so every field the host did not write keeps its reset value. The model and the RTL are compared
every clock; the rules the spec states are also asserted on the model.
"""
import random
import shutil

import pytest

from loom.asm import assemble
from loom.model import SMConfig, reset_config
from loom.regs import pack_cfg
from tb.compare import Harness

pytestmark = pytest.mark.skipif(not shutil.which("iverilog"), reason="Icarus Verilog not installed")

FILL = assemble("mov x, ~x").words[0]

# Touches every configuration field a program can depend on: pin writes through set/out/mov and
# side-set (count 0: nothing driven), pin reads at in_base 0, jmp_pin 0, wait pin, wait match with
# mask 0, the OSR threshold (`jmp !osre`), the CRC unit with width 0, FIFOs, IRQs, the wrap at 31.
EVERYTHING = """
    set pins, 31
    set pindirs, 31
    mov pins, ~null
    mov pindirs, ~null
    pull noblock
    out pins, 8
    out pindirs, 8
    jmp pin l1
    set x, 1
l1:
    in pins, 32
    wait 1 pin 0
    wait match
    jmp !osre l2
    set y, 2
l2:
    mov x, status
    set crc, 1
    out null, 8
    mov y, crc
    push noblock
    irq 3
    in pins, 7
    jmp x!=y l3
    nop
l3:
    irq clear 3
    mov isr, crc
    out x, 5
    mov osr, ~null
"""


class Noise:
    """Random levels on every input pad (the chip drives nothing under the reset values)."""
    def __init__(self, rnd):
        self.rnd, self.v = rnd, rnd.getrandbits(24)

    def drive(self):
        return {p: (self.v >> p) & 1 for p in list(range(8)) + list(range(16, 24))}

    def tick(self, cycle, level):
        if self.rnd.random() < .3:
            self.v ^= 1 << self.rnd.choice(list(range(8)) + list(range(16, 24)))


def everything_harness(seed):
    h = Harness()
    p = assemble(EVERYTHING)
    assert len(p.words) <= 32
    h.load(p)
    for a in range(len(p.words), 32):
        h.lm.imem[a] = FILL
        h._bus(a, FILL)
    h.lm.devices.append(Noise(random.Random(seed)))
    return h, p


def test_audit_reset_config_matches_register_reset_values_model():
    """reset_config() packs to exactly the RTL's reset register values (loom_core reset branch)."""
    c = reset_config()
    assert pack_cfg(c, 0) == (0, 0x0007C00, 0x0008203)
    assert (c.clkdiv, c.crc_poly, c.match_mask, c.match_value) == (1, 0, 0, 0)
    from loom.model import Loom
    lm = Loom()
    for sm in lm.sms:
        assert sm.cfg == c and not sm.enabled and sm.pc == 0 and sm.crc == 0
    lm.sms[0].cfg = SMConfig(clkdiv=3)
    lm.hw_reset()
    assert lm.sms[0].cfg == c


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("sms", [(0,), (1,), (0, 1)])
def test_audit_power_on_unconfigured_runs_everything_rtl(seed, sms):
    """Power-on, no configuration written, GO: every instruction class runs; no pin is driven."""
    h, _ = everything_harness(seed)

    def host(j, lm):
        n = j % 2
        if lm.sms[n].rxf:
            return ("get", n)
        return None
    h.run(300, host, enable=sms)
    assert h.lm.pin_out == 0 and h.lm.pin_oe == 0           # count 0: set/out/mov pins drive nothing
    assert any(h.reads), "the program pushed data the host read"
    h.compare()


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("restart", [False, True])
def test_audit_mid_run_reset_then_unconfigured_rtl(seed, restart):
    """Both SMs run EVERYTHING with a full configuration (pins mapped, side-set, autopull/push, CRC,
    clkdiv); reset mid-run; then both are enabled again (or restarted and enabled) without any
    configuration write. Before the reset pins are driven; after it, none."""
    h, p = everything_harness(seed)
    p.sideset_bits, p.sideset_opt = 1, False
    for n in range(2):
        h.configure(n, p, 0, clkdiv=2 + n, set_base=16 + 2 * n, set_count=2, out_base=8, out_count=4,
                    in_base=5, sideset_base=20 + n, jmp_pin=3, autopull=True, pull_thresh=8,
                    autopush=True, push_thresh=12, crc_width=16, crc_poly=0xA001, crc_init_ones=True,
                    match_mask=0x3, match_value=0x1)
    h.put(0, 0x12345678)
    stop = 60

    def host(j, lm):
        n = j % 2
        if j == stop:
            return ("reset",)
        if j == stop + 1:
            return ("ctrl", 0, 3 if restart else 1)
        if j == stop + 2:
            return ("ctrl", 1, 3 if restart else 1)
        if j < stop and len(lm.sms[n].txf) < 2 and j % 7 == 0:
            return ("put", n, j * 0x01010101)
        if lm.sms[n].rxf and not lm.sms[n].restart_pending:
            return ("get", n)
        return None
    h.run(stop + 200, host, enable=(0, 1))
    driven = [s[0] | s[1] for s in h.model_states]
    assert any(driven[:stop]), "pins were driven before the reset"
    assert not any(driven[stop:]), "nothing is driven after the reset with the reset configuration"
    h.compare()


@pytest.mark.parametrize("which", ["shiftctrl", "poly", "both"])
def test_audit_partial_config_after_reset_rtl(which):
    """After a mid-run reset the host writes only SHIFTCTRL and/or CRC_POLY, then enables SM0:
    the fields it wrote take effect, every other field keeps its reset value (pins unmapped,
    wrap 31, clkdiv 1)."""
    h = Harness()
    p = assemble("""
        set crc, 1
        out null, 8
        out x, 8
        mov y, crc
        in y, 16
        set pins, 1
    """)
    h.load(p)
    for a in range(len(p.words), 32):
        h.lm.imem[a] = FILL
        h._bus(a, FILL)
    h.configure(0, p, 0, set_base=16, set_count=1, clkdiv=2)
    shift = (1 << 2) | (8 << 4) | (1 << 3) | (16 << 10) | (16 << 18) | (1 << 16) | 3   # autopull 8, autopush 16, CRC-16
    stop = 6

    def host(j, lm):
        if j == stop:
            return ("reset",)
        if j == stop + 1 and which in ("shiftctrl", "both"):
            return ("shiftctrl", 0, shift)
        if j == stop + 2 and which in ("poly", "both"):
            return ("poly", 0, 0xA001)
        if j == stop + 3:
            return ("ctrl", 0, 3)
        if j in (stop + 5, stop + 6):
            return ("put", 0, 0xA5C3F00F + j)
        if lm.sms[0].rxf and j > stop + 5:
            return ("get", 0)
        return None
    h.run(stop + 120, host)
    c = h.lm.sms[0].cfg
    assert (c.set_count, c.out_count, c.clkdiv, c.wrap, c.wrap_target) == (0, 0, 1, 31, 0)
    assert all(s[0] == 0 and s[1] == 0 for s in h.model_states[stop:])
    h.compare()
