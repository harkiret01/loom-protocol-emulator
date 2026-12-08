import binascii

import pytest

from loom.asm import assemble, AsmError
from loom.model import Loom
from loom import isa


def run_prog(src, cycles=50, sm=0, **cfg):
    lm = Loom()
    p = assemble(src)
    lm.load(p)
    lm.configure(sm, p, **cfg)
    lm.set_pins(0xFF << 16, 0, dirs=0xFF << 16)      # uio pins as outputs
    lm.sms[sm].enabled = True
    lm.run(cycles)
    return lm, lm.sms[sm]


def test_delay_and_wrap_timing():
    # set pins 1 then 0, each held for exactly 4 cycles -> period 8
    lm, sm = run_prog("""
        .wrap_target
        set pins, 1 [3]
        set pins, 0 [3]
        .wrap
    """, cycles=40, set_base=16)
    line = [(lv >> 16) & 1 for lv in lm.trace]
    assert line[8:24] == [1] * 4 + [0] * 4 + [1] * 4 + [0] * 4


def test_clkdiv_slows_everything():
    lm, sm = run_prog("set pins, 1 [1]\nset pins, 0 [1]", cycles=48, set_base=16, clkdiv=3)
    line = [(lv >> 16) & 1 for lv in lm.trace]
    edges = [i for i in range(1, len(line)) if line[i] != line[i - 1]]
    assert len(edges) > 4 and all(b - a == 6 for a, b in zip(edges, edges[1:]))


def test_jmp_x_decrement_loops_n_plus_1_times():
    lm, sm = run_prog("""
        set x, 4
        set y, 0
    loop:
        mov isr, y            ; dummy work
        jmp x-- loop
        irq wait 0
    """, cycles=30)
    assert sm.x == 0xFFFFFFFF          # x-- after the final test
    assert lm.irq & 1


def test_sideset_applies_while_stalled():
    lm, sm = run_prog(".side_set 1\npull side 1\nnop side 0", cycles=10, sideset_base=18)
    assert (lm.level >> 18) & 1 == 1   # PULL stalls (FIFO empty) but SCK-style pin is already high


def test_optional_sideset_leaves_pin_alone():
    lm, sm = run_prog(".side_set 1 opt\nnop side 1\nnop\nnop\nnop", cycles=8, sideset_base=18)
    assert all((lv >> 18) & 1 for lv in lm.trace)


def test_autopull_and_osre():
    lm = Loom()
    p = assemble("""
    top:
        out x, 8
        jmp !osre top
        irq 1
    """)
    lm.load(p)
    lm.configure(0, p, autopull=True, pull_thresh=16, out_shift_right=True)
    lm.put(0, 0xBEEF)
    lm.sms[0].enabled = True
    lm.run(10)
    assert lm.irq & 2 and lm.sms[0].x == 0xBE


def test_status_reports_fifo_levels():
    lm = Loom()
    p = assemble("mov x, status\nirq wait 0")
    lm.load(p)
    lm.configure(0, p)
    for w in (1, 2):
        lm.put(0, w)
    lm.sms[0].enabled = True
    lm.run(3)
    assert lm.sms[0].x == 2


def test_wait_match_pattern():
    # wait until pins 16..19 read 0b1010, then raise irq 2
    lm = Loom()
    p = assemble("wait match\nirq 2")
    lm.load(p)
    lm.configure(0, p, in_base=16, match_mask=0xF, match_value=0b1010)
    lm.sms[0].enabled = True
    lm.set_pins(0xF << 16, 0b1000 << 16, dirs=0xF << 16)
    lm.run(5)
    assert not lm.irq & 4
    lm.set_pins(0xF << 16, 0b1010 << 16)
    lm.run(3)
    assert lm.irq & 4


def rev(v, w):
    return int(f"{v:0{w}b}"[::-1], 2)


@pytest.mark.parametrize("name,width,poly,init_ones,reflect,xorout,check", [
    ("CRC-32 (Ethernet)", 32, 0x04C11DB7, True, True, 0xFFFFFFFF, binascii.crc32(b"123456789")),
    ("CRC-16/CCITT-FALSE", 16, 0x1021, True, False, 0, 0x29B1),
    ("CRC-5/USB", 5, 0x05, True, True, 0x1F, 0x19),
    ("CRC-8/SMBUS", 8, 0x07, False, False, 0, 0xF4),
])
def test_crc_unit_standard_checks(name, width, poly, init_ones, reflect, xorout, check):
    """Shifting "123456789" out through the CRC tap gives each standard's check value. The unit is a
    reflected LFSR: it takes the bit-reversed polynomial; MSB-first CRCs feed MSB first and the
    result is read bit-reversed (mov ..., ::crc)."""
    lm = Loom()
    p = assemble("""
        out x, 32              ; first word: number of bytes - 1
        set crc, 1             ; reset to crc_init and start accumulating
    loop:
        out null, 8
        jmp x-- loop
        mov isr, crc
        push
        irq wait 0
    """)
    lm.load(p)
    lm.configure(0, p, crc_width=width, crc_poly=rev(poly, width), crc_init_ones=init_ones,
                 out_shift_right=reflect, autopull=True, pull_thresh=8)
    data = b"123456789"
    lm.sms[0].enabled = True
    lm.put(0, len(data) - 1)
    for b in data:
        lm.run_until(lambda: lm.put(0, b if reflect else b << 24))
    lm.run_until(lambda: lm.sms[0].rxf, limit=200)
    crc = lm.get(0)
    if not reflect:
        crc = rev(crc, width)
    assert crc ^ xorout == check, name


def test_assembler_errors_are_specific():
    with pytest.raises(AsmError, match="needs 'side'"):
        assemble(".side_set 1\nnop")
    with pytest.raises(AsmError, match="delay 8 needs more than 3 bits"):
        assemble(".side_set 1 opt\nnop [8]")
    with pytest.raises(AsmError, match="unknown instruction"):
        assemble("frob x")
    with pytest.raises(AsmError, match="instruction memory holds 32"):
        assemble("nop\n" * 33)


def test_autopush_and_push_stall_when_rx_fifo_full():
    for src, cfg in [("loop:\nin x, 8\njmp loop", dict(autopush=True, push_thresh=8)),
                     ("loop:\npush\njmp loop", {})]:
        lm = Loom()
        p = assemble(src)
        lm.load(p)
        lm.configure(0, p, **cfg)
        lm.sms[0].enabled = True
        lm.run(40)
        assert len(lm.sms[0].rxf) == isa.FIFO_DEPTH and lm.sms[0].stalls > 10
        lm.get(0)
        lm.run(3)
        assert len(lm.sms[0].rxf) == isa.FIFO_DEPTH          # resumes as soon as there is room


def test_irq_wait_handshake_between_state_machines():
    lm = Loom()
    a = assemble("irq wait 1\nset x, 7\nirq wait 0")       # SM0 raises 1 and waits until it is cleared
    b = assemble("wait 1 irq 1 [3]\nset y, 9\nirq wait 0")  # SM1 waits for 1 (clearing it), then continues
    lm.load(a, 0)
    lm.load(b, 4)
    lm.configure(0, a, 0)
    lm.configure(1, b, 4)
    lm.sms[0].enabled = lm.sms[1].enabled = True
    lm.run(12)
    assert lm.sms[0].x == 7 and lm.sms[1].y == 9
