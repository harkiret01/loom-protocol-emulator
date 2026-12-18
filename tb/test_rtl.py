"""RTL vs model, cycle by cycle. Needs Icarus Verilog (iverilog, vvp)."""
import random
import shutil

import pytest

from loom.asm import assemble
from loom.host import program
from loom.devices import UartSource, SpiTarget, I2cTarget, decode_uart
from tb.compare import Harness

pytestmark = pytest.mark.skipif(not shutil.which("iverilog"), reason="Icarus Verilog not installed")


def feeder(sm, words):
    words = list(words)

    def host(j, lm):
        if words and len(lm.sms[sm].txf) < 2:
            return ("put", sm, words.pop(0))
        if lm.sms[sm].rxf:
            return ("get", sm)
    return host


def test_uart_tx_rtl():
    h = Harness()
    p = program("uart_tx")
    h.load(p)
    h.configure(0, p, clkdiv=2, out_base=16, sideset_base=16)
    h.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
    msg = b"RTL\x00\xff"
    h.run(2 * 8 * 10 * len(msg) + 60, feeder(0, msg))
    assert [f[0] for f in decode_uart(h.lm.trace, 16, 16)] == list(msg)
    h.compare()


def test_uart_rx_rtl():
    h = Harness()
    p = program("uart_rx")
    h.load(p)
    h.configure(0, p, clkdiv=2, in_base=17, jmp_pin=17)
    data = [0x00, 0xFF, 0xA5, 0x3C, 0x81]
    src = UartSource(17, 16, data, gap=2)
    h.lm.devices.append(src)
    h.run(src.done_cycle + 40, feeder(0, []))
    assert [w >> 24 for w in h.reads] == data
    h.compare()


@pytest.mark.parametrize("clkdiv", [1, 2])
def test_spi_rtl(clkdiv):
    h = Harness()
    p = program("spi_mode0")
    h.load(p)
    h.configure(0, p, clkdiv=clkdiv, sideset_base=16, out_base=17, out_count=1, in_base=18,
                out_shift_right=False, in_shift_right=False, autopull=True, pull_thresh=8,
                autopush=True, push_thresh=8)
    pins = (1 << 16) | (1 << 17) | (1 << 19)
    h.set_pins(pins, 0, dirs=pins)                         # CS (19) low for the whole transfer
    tgt = SpiTarget(sck=16, mosi=17, miso=18, cs=19, reply=bytes([0x9F, 0x12, 0x34, 0xAB]))
    h.lm.devices.append(tgt)
    sent = [0x03, 0x00, 0x10, 0x5A]
    h.run(400, feeder(0, [b << 24 for b in sent]))
    assert tgt.received == sent and [w & 0xFF for w in h.reads] == [0x9F, 0x12, 0x34, 0xAB]
    h.compare()


def test_i2c_rtl():
    h = Harness()
    p = program("i2c")
    h.load(p, 4)
    h.configure(0, p, 4, in_base=20, out_base=20, out_count=1, set_base=20, set_count=1,
                sideset_base=21, out_shift_right=False, in_shift_right=False)
    h.set_pins(3 << 20, 0, dirs=0)
    tgt = I2cTarget(sda=20, scl=21, address=0x50, stretch=30)
    tgt.mem[0x10:0x12] = [0xC0, 0xDE]
    h.lm.devices.append(tgt)
    L = {k: (v + 4) << 27 for k, v in p.labels.items()}
    byte = lambda v, ack: L["byte"] | ((~((v << 1) | ack) & 0x1FF) << 18)
    cmds = [L["start"], byte(0x50 << 1, 1), byte(0x10, 1), L["rstart"], byte(0x50 << 1 | 1, 1),
            byte(0xFF, 0), byte(0xFF, 1), L["stop"]]
    h.run(2600, feeder(0, cmds))
    data = [(w >> 1) & 0xFF for w in h.reads[3:]]
    assert data == [0xC0, 0xDE], [hex(w) for w in h.reads]
    h.compare()


def test_crc_rtl():
    h = Harness()
    p = assemble("""
        out x, 32
        set crc, 1
    loop:
        out null, 8
        jmp x-- loop
        mov isr, ~crc
        push
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=32, crc_poly=0xEDB88320, crc_init_ones=True, autopull=True, pull_thresh=8)
    h.run(200, feeder(0, [8] + list(b"123456789")))
    assert h.reads == [0xCBF43926]
    h.compare()


@pytest.mark.parametrize("seed", range(int(__import__("os").environ.get("LOOM_FUZZ", "12"))))
def test_random_programs_rtl(seed):
    """Random instruction words, random configuration, random pins and host traffic, two SMs."""
    rnd = random.Random(seed)
    h = Harness()

    class P:  # a 'program' covering the whole instruction memory
        words = [rnd.getrandbits(16) for _ in range(32)]
        labels = {}
        wrap_target, wrap = 0, 31
        sideset_bits = sideset_opt = sideset_pindirs = 0

    prog = P()
    h.load(prog, 0)
    for n in range(2):
        cfg = dict(
            clkdiv=rnd.choice([1, 1, 2, 3]),
            out_base=rnd.randrange(24), out_count=rnd.randrange(0, 9),
            set_base=rnd.randrange(24), set_count=rnd.randrange(0, 6),
            in_base=rnd.randrange(24), sideset_base=rnd.randrange(24), jmp_pin=rnd.randrange(24),
            out_shift_right=rnd.random() < .5, in_shift_right=rnd.random() < .5,
            autopull=rnd.random() < .5, pull_thresh=rnd.randint(1, 32),
            autopush=rnd.random() < .5, push_thresh=rnd.randint(1, 32),
            crc_width=rnd.choice([0, 5, 8, 16, 32]), crc_init_ones=rnd.random() < .5,
            crc_tap=rnd.choice(["out", "in"]), match_mask=rnd.getrandbits(24), match_value=rnd.getrandbits(24),
            nrzi_out=rnd.random() < .3, nrzi_in=rnd.random() < .3, stuff_n=rnd.choice([0, 0, 1, 2, 6, 7]),
        )
        if cfg["crc_width"]:
            cfg["crc_poly"] = rnd.getrandbits(cfg["crc_width"])
        sm = h.lm.configure(n, prog, 0, **cfg)
        sm.cfg.sideset_bits = rnd.randint(0, 2)
        sm.cfg.sideset_opt = sm.cfg.sideset_bits > 0 and rnd.random() < .5
        sm.cfg.sideset_pindirs = rnd.random() < .3
        sm.cfg.wrap_target, sm.cfg.wrap = rnd.randrange(32), rnd.randrange(32)
        h.start_cfg(n, rnd.randrange(32))
    h.set_pins(0xFFFFFF, rnd.getrandbits(24), dirs=rnd.getrandbits(24))
    for n in range(2):
        for _ in range(rnd.randint(0, 2)):
            h.put(n, rnd.getrandbits(32))

    class Noise:  # random levels on every pin the chip is not driving
        def __init__(self):
            self.v = rnd.getrandbits(24)
        def drive(self):   # only where the chip is not driving (no contention)
            oe = h.lm.pin_oe
            return {p: (self.v >> p) & 1 for p in range(24) if p < 8 or (p >= 16 and not (oe >> p) & 1)}
        def tick(self, cycle, level):
            if rnd.random() < .3:
                self.v ^= 1 << rnd.randrange(24)

    h.lm.devices.append(Noise())

    def host(j, lm):
        r = rnd.random()
        n = rnd.randrange(2)
        if r < .15 and len(lm.sms[n].txf) < 2:
            return ("put", n, rnd.getrandbits(32))
        if r < .3 and lm.sms[n].rxf:
            return ("get", n)
        if r < .31 and lm.sms[n].cfg.crc_width:          # CRC_POLY change while running
            return ("poly", n, rnd.getrandbits(lm.sms[n].cfg.crc_width))
        if r < .32:                                        # rewrite the word a state machine is on
            pc = lm.sms[n].pc if rnd.random() < .7 else rnd.randrange(32)
            return ("imem", pc, lm.imem[pc] if rnd.random() < .5 else rnd.getrandbits(16))
        return None

    h.run(1500, host, enable=(0, 1))
    h.compare()


def test_fifo_stalls_and_irq_handshake_rtl():
    """Autopush and PUSH stalling on a full RX FIFO, and an IRQ handshake between the two SMs."""
    h = Harness()
    a = assemble("""
        irq wait 1
    loop:
        in x, 8
        jmp loop
    """)
    b = assemble("""
        wait 1 irq 1 [3]
    loop:
        push
        jmp loop
    """)
    h.load(a, 0)
    h.load(b, 8)
    h.configure(0, a, 0, autopush=True, push_thresh=8)
    h.configure(1, b, 8)

    def host(j, lm):
        if j in (60, 61, 90) and lm.sms[j % 2].rxf:
            return ("get", j % 2)
    h.run(120, host, enable=(0, 1))
    assert h.lm.sms[0].stalls and h.lm.sms[1].stalls
    h.compare()


def test_nrzi_bit_stuffing_rtl():
    """SM0 sends a USB-style packet (NRZI + stuffing), SM1 receives it on the same pin."""
    from loom.devices import usb_line_bits
    h = Harness()
    tx, rx = program("nrzi_tx"), program("nrzi_rx")
    h.load(tx, 0)
    h.load(rx, 4)
    h.configure(0, tx, 0, clkdiv=2, out_base=16, autopull=True, pull_thresh=8, nrzi_out=True, stuff_n=6)
    h.configure(1, rx, 4, clkdiv=2, in_base=16, autopush=True, push_thresh=8, nrzi_in=True, stuff_n=6)
    h.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
    pkt = [0x80, 0xC3, 0xFF, 0xFF, 0x7E, 0x3F]
    words = list(pkt)

    def host(j, lm):
        if words and len(lm.sms[0].txf) < 2:
            return ("put", 0, words.pop(0))
        if lm.sms[1].rxf:
            return ("get", 1)
    h.run(2 * 8 * 8 * (len(pkt) + 2), host, enable=(0, 1))
    assert [w >> 24 for w in h.reads][:len(pkt)] == pkt
    assert usb_line_bits(pkt)[1] >= 3
    h.compare()


def test_full_isr_plus_32_bit_in_respects_full_fifo_rtl():
    """Regression for a bug found by formal: isr_cnt (32) + count (32) wrapped to 0 in 6 bits, so
    IN of 32 bits onto a full ISR ignored a full RX FIFO (and reset the count). It must stall."""
    h = Harness()
    p = assemble("""
        push
        push                 ; RX FIFO full (2 words)
        mov osr, ~null
        out isr, 32          ; ISR holds 32 bits, no push (OUT does not autopush)
        in x, 32             ; 32 + 32 >= threshold and the FIFO is full: stall
        irq 0
    """)
    h.load(p)
    h.configure(0, p, autopush=True, push_thresh=32)
    h.run(30, None)
    sm = h.lm.sms[0]
    assert len(sm.rxf) == 2 and sm.stalls > 10 and not h.lm.irq & 1
    h.compare()


@pytest.mark.parametrize("in_right", [True, False])
def test_crc_in_tap_narrow_shifts_rtl(in_right):
    """CRC fed by IN with 3-bit shifts, both shift directions: RTL vs model, and model vs a plain LFSR."""
    h = Harness()
    p = assemble("""
        set crc, 1
        set y, 9
    loop:
        in x, 3
        mov x, ~x
        jmp y-- loop
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=16, crc_poly=0xA001, crc_init_ones=True, crc_tap="in", in_shift_right=in_right)
    h.run(80, None)
    crc, x = 0xFFFF, 0
    for _ in range(10):                       # the same bits, by hand
        bits = [(x >> i) & 1 for i in range(3)]
        for b in (bits if in_right else bits[::-1]):
            fb = (crc ^ b) & 1
            crc = (crc >> 1) ^ (0xA001 if fb else 0)
        x = ~x & 0xFFFFFFFF
    assert h.lm.sms[0].crc == crc
    h.compare()


@pytest.mark.parametrize("at", [3, 4, 5, 6, 9])
def test_restart_discards_the_issuing_instruction_rtl(at):
    """A host restart landing while pin and IRQ writes issue: the restart clock runs no instruction."""
    h = Harness()
    p = assemble("""
        set pins, 1
        set pins, 0
        irq 4
        irq clear 4
        set pins, 3
        jmp 0
    """)
    h.load(p)
    h.configure(0, p, set_base=16, set_count=2)
    h.set_pins(3 << 16, 0, dirs=3 << 16)
    h.run(16, lambda j, lm: ("ctrl", 0, 3) if j == at else None)
    h.compare()


@pytest.mark.parametrize("base", [24, 25, 26, 31])
def test_pin_write_bases_wrap_mod_24_rtl(base):
    """OUT, SET and side-set with bases of 24 or more write the pins (base + i) mod 24."""
    h = Harness()
    p = assemble("""
    .side_set 2 opt
        mov osr, ~null
        out pins, 24
        set pins, 21
        nop side 2
        mov osr, null
        out pins, 24   side 1
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, out_base=base, out_count=24, set_base=(base + 3) % 32, set_count=5, sideset_base=base ^ 7)
    h.set_pins(0xFFFFFF, 0, dirs=0xFF0000)
    h.run(12, None)
    h.compare()


def test_stuffing_counter_starts_at_zero_when_turned_on_rtl():
    """With stuffing off the ones counter stays 0; turning stuffing on mid-stream (no restart) then
    stuffs only after six new ones."""
    h = Harness()
    p = program("nrzi_tx")
    h.load(p)
    h.configure(0, p, out_base=16, autopull=True, pull_thresh=8, nrzi_out=True, stuff_n=0)
    h.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
    from loom.regs import pack_cfg
    sc = pack_cfg(h.lm.sms[0].cfg, 0)[2] | (6 << 26)
    words = [0xFF, 0xFF, 0xFF, 0xFF]

    def host(j, lm):
        if j == 37:
            return ("shiftctrl", 0, sc)
        if words and len(lm.sms[0].txf) < 2 and j != 36:
            return ("put", 0, words.pop(0))
    h.run(8 * 40, host)
    h.compare()


@pytest.mark.parametrize("tap", ["out", "in"])
@pytest.mark.parametrize("right", [True, False])
@pytest.mark.parametrize("width", range(1, 9))
def test_crc_every_shift_width_rtl(tap, right, width):
    """Every CRC shift width 1-8, both directions, both taps, on the RTL."""
    h = Harness()
    src = "out null" if tap == "out" else "in osr"
    p = assemble(f"""
        mov osr, ~null
        set crc, 1
        set y, 5
    loop:
        mov osr, ~osr
        {src}, {width}
        jmp y-- loop
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=16, crc_poly=0xA001, crc_init_ones=True, crc_tap=tap,
                out_shift_right=right, in_shift_right=right)
    h.run(30, None)
    assert h.lm.sms[0].crc not in (0, 0xFFFF)
    h.compare()


def test_host_write_in_restart_clock_is_dropped_rtl():
    """A TX FIFO write landing in the clock where a restart takes effect is lost; one clock later it is kept."""
    h = Harness()
    p = assemble("pull\nirq wait 0")
    h.load(p)
    h.configure(0, p)
    h.set_pins(0, 0)
    ops = {5: ("ctrl", 0, 3), 6: ("put", 0, 0x1234), 7: ("put", 0, 0x5678)}
    h.run(14, lambda j, lm: ops.get(j))
    assert h.lm.sms[0].osr == 0x5678
    h.compare()


def test_rx_stuffing_counter_starts_at_zero_when_turned_on_rtl():
    """RX side of the ones-counter rule: with stuffing off nothing is counted, so turning it on
    mid-stream drops a bit only after six new ones."""
    for turn_on in range(20, 60, 6):
        h = Harness()
        p = program("nrzi_rx")
        h.load(p)
        h.configure(0, p, in_base=17, autopush=True, push_thresh=32, nrzi_in=True, stuff_n=0)
        from loom.regs import pack_cfg
        sc = pack_cfg(h.lm.sms[0].cfg, 0)[2] | (6 << 26)

        from loom.devices import LineSource            # one falling edge, then the line stays high
        h.lm.devices.append(LineSource(17, 8, [0], start=4))
        h.run(8 * 16 + turn_on, lambda j, lm: ("shiftctrl", 0, sc) if j == turn_on else None)
        h.compare()


@pytest.mark.parametrize("clkdiv", [1, 3])
def test_crc_read_latency_rtl(clkdiv):
    """A CRC read in the clock right after a feed sees the old value; with clkdiv > 1 or a delay the
    next instruction sees the new one. Back-to-back feeds keep folding in one per clock."""
    h = Harness()
    p = assemble("""
        mov osr, ~null
        set crc, 1
        out null, 8
        mov x, crc
        out null, 3
        out null, 5
        mov y, crc
        mov isr, crc
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=16, crc_poly=0xA001, crc_init_ones=True, clkdiv=clkdiv)
    h.run(40 * clkdiv, None)
    sm = h.lm.sms[0]
    if clkdiv == 1:
        assert sm.x == 0xFFFF and sm.y != sm.isr == sm.crc
    else:
        assert sm.x != 0xFFFF and sm.y == sm.isr == sm.crc
    h.compare()


@pytest.mark.parametrize("at", range(8))
def test_crc_poly_write_around_a_feed_rtl(at):
    """A CRC_POLY write while bits are pending: they are folded in with the polynomial in effect in
    the clock after the feed (ISA.md, CRC read latency). Writes at every offset around the feed."""
    h = Harness()
    p = assemble("""
        set x, 21
        mov osr, x
        set crc, 1
        out null, 8
        mov x, crc
        mov y, crc
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=16, crc_poly=0xA001, crc_init_ones=True)
    h.run(14, lambda j, lm: ("poly", 0, 0x8408) if j == at else None)
    h.compare()


@pytest.mark.parametrize("gap", [0, 1])
def test_in_crc_read_latency_rtl(gap):
    """`in crc` has the same read latency as `mov ..., crc`."""
    h = Harness()
    p = assemble(f"""
        mov osr, ~null
        set crc, 1
        out null, 8 [{gap}]
        in crc, 16
        irq wait 0
    """)
    h.load(p)
    h.configure(0, p, crc_width=16, crc_poly=0xA001, crc_init_ones=True)
    h.run(12, None)
    sm = h.lm.sms[0]
    assert ((sm.isr >> 16) == 0xFFFF) == (gap == 0) and sm.crc != 0xFFFF    # IN shifts right by default
    h.compare()


@pytest.mark.parametrize("at", range(10))
def test_imem_write_at_pc_rtl(at):
    """Host writes to the instruction the SM is on, or is about to fetch, take effect from the SM's next
    issue (docs/ISA.md, "Instruction memory writes while running"); this pinned the forwarding of the registered fetch while it
    existed, 62a9664 to cc651ec)."""
    h = Harness()
    p = assemble("""
        set x, 1
        set y, 2
        mov x, y
        jmp 0
    """)
    h.load(p)
    h.configure(0, p)
    new = assemble("set y, 7").words[0]
    h.run(14, lambda j, lm: ("imem", 1, new) if j == at else None)
    h.compare()


@pytest.mark.parametrize("case", ["disabled", "delay", "clkdiv", "running", "write_in_reset"])
def test_reset_mid_run_reloads_fetch_rtl(case):
    """A reset in the middle of a run puts the PC at 0 and the SM runs imem[0] (kept through reset)
    whatever it was doing; a host write in a reset clock is ignored."""
    h = Harness()
    p = assemble("""
        set x, 1
        set x, 2
        set x, 3 [3]
        set x, 4
        set x, 5
        jmp 4
    """)
    h.load(p)
    h.configure(0, p, clkdiv=3 if case == "clkdiv" else 1)
    stop = {"disabled": 6, "delay": 4, "clkdiv": 7, "running": 6, "write_in_reset": 6}[case]
    word = assemble("set x, 9").words[0]

    def host(j, lm):
        if j == stop and case == "disabled":
            return ("ctrl", 0, 0)
        if stop + 1 <= j <= stop + 3:
            return ("reset", 0, word) if case == "write_in_reset" and j == stop + 3 else ("reset",)
        if j == stop + 5:
            return ("ctrl", 0, 1)                   # enable again; the config is back at reset values
        return None
    h.run(30, host)
    assert h.lm.sms[0].x >= 4 and h.lm.imem[0] != word
    h.compare()
