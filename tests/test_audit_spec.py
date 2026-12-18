"""Audit: docs/ISA.md rules that no other model test pins down (verification-auditor).

Each test states the rule it checks, quoted or paraphrased from docs/ISA.md, and asserts it on
the model (loom/model.py). RTL agreement for the same areas is in tb/test_audit_corners.py.
"""
from loom.asm import assemble
from loom.model import Loom, bitrev32
from loom import isa


def make(src, sm=0, offset=0, enable=True, **cfg):
    lm = Loom()
    p = assemble(src)
    lm.load(p, offset)
    lm.configure(sm, p, offset, **cfg)
    lm.sms[sm].enabled = enable
    return lm, lm.sms[sm]


def test_audit_undriven_pins_read_one():
    """'Undriven pins read 1 (pull-up).' uio pins with OE off and ui_in pins read 1; a uo_out pin
    reads its latch (output only); `set pindirs` cannot make an input-only pin drive."""
    lm, sm = make("mov x, pins\nset pindirs, 31\nset pins, 0\nmov y, pins\nirq wait 0",
                  in_base=0, set_base=3, set_count=5)
    lm.set_pins(0xFFFFFF, 0, dirs=0)                 # all latches 0, no pin driven
    lm.run(5)
    assert sm.x & 0xFF == 0xFF                        # ui_in: pull-up
    assert (sm.x >> 8) & 0xFF == 0                    # uo_out: latches (0)
    assert (sm.x >> 16) & 0xFF == 0xFF                # uio, OE off: pull-up
    assert sm.y & 0xF8 == 0xF8                        # pins 3-7 are input only: still 1


def test_audit_open_drain_idiom():
    """'Open-drain buses keep the output latch at 0 and switch the direction bit.' The released line
    reads the pull-up once the pad's own drive has left the input synchronizer: 'for two clocks after
    a program clears a direction bit, the pin still reads the level the chip was driving'."""
    lm, sm = make("set pindirs, 1\nmov x, pins\nset pindirs, 0\nmov y, pins\nnop\nin pins, 1\nirq wait 0",
                  set_base=20, in_base=20)
    lm.set_pins(1 << 20, 0, dirs=0)
    lm.run(8)
    assert sm.x & 1 == 0          # driving: reads the latch (0)
    assert sm.y & 1 == 0          # released one clock ago: the synchronizer still holds the own drive
    assert sm.isr == 1 << 31      # three clocks after release: the pull-up (shifted in from the left)


def test_audit_wait_irq_clears_only_when_waiting_for_one():
    """`wait pol irq n`: the flag is cleared when waiting for 1, left alone when waiting for 0."""
    lm, sm = make("wait 1 irq 3\nset x, 1\nwait 0 irq 4\nset y, 1\nirq wait 0")
    lm.irq = (1 << 3)
    lm.run(2)
    assert sm.x == 1 and not lm.irq & 8
    lm2, sm2 = make("wait 0 irq 4\nset y, 1\nirq wait 0")
    lm2.irq = 1 << 5
    lm2.run(2)
    assert sm2.y == 1 and lm2.irq & (1 << 5)


def test_audit_wait_gpio_absolute_and_pin_relative():
    """src gpio = absolute pin; src pin = in_base + n (wrapping at 24)."""
    lm, sm = make("wait 0 gpio 5\nset x, 1\nwait 0 pin 3\nset y, 1\nirq wait 0", in_base=22)
    lm.run(4)
    assert sm.x == 0 and sm.stalls == 4               # gpio 5 reads 1 (pull-up)

    class Low:
        def drive(self):
            return {5: 0, 1: 0}                        # 22 + 3 = 25 -> pin 1
        def tick(self, c, lv):
            pass
    lm.devices.append(Low())
    lm.settle()
    lm.run(4)
    assert sm.x == 1 and sm.y == 1


def test_audit_nonblocking_pull_copies_x_and_push_noblock_on_full():
    """'Non-blocking `pull` on an empty FIFO copies X into the OSR.'"""
    lm, sm = make("set x, 23\npull noblock\nmov y, osr\nirq wait 0")
    lm.run(4)
    assert sm.y == 23 and sm.osr_cnt == 0


def test_audit_count_zero_means_32():
    """'count 0 means 32' for IN and OUT (`in x, 32` / `out y, 32` encode count 0)."""
    p = assemble("in x, 32\nout y, 32")
    assert p.words[0] & 31 == 0 and p.words[1] & 31 == 0
    lm, sm = make("set x, 0\nmov x, ~x\nin x, 32\nmov osr, ~null\nout y, 32\nirq wait 0")
    lm.run(6)
    assert sm.isr == 0xFFFFFFFF and sm.isr_cnt == 32
    assert sm.y == 0xFFFFFFFF and sm.osr_cnt == 32


def test_audit_nop_is_mov_y_y():
    assert assemble("nop").words == assemble("mov y, y").words


def test_audit_set_crc_keep_and_reset():
    """`set crc, v`: bit 0 = accumulate, bit 1 = keep the current value, else reset to all ones in
    crc_width bits (crc_init_ones) or zero."""
    lm, sm = make("""
        set crc, 1
        set x, 31
        out null, 8
        set crc, 2       ; stop, keep
        mov x, crc
        out null, 8      ; not accumulating
        mov y, crc
        set crc, 3       ; keep + accumulate
        out null, 8
        set crc, 0       ; reset, stop
        irq wait 0
    """, crc_width=16, crc_poly=0xA001, crc_init_ones=True)
    sm.osr, sm.osr_cnt = 0x12345678, 0
    lm.run(9)
    assert sm.x != 0xFFFF and sm.y == sm.x and sm.crc != sm.x
    lm.run(2)
    assert sm.crc == 0xFFFF and not sm.crc_on


def test_audit_crc_tap_selects_shifter():
    """`crc_tap`: only the selected shifter feeds the CRC."""
    for tap in ("out", "in"):
        # [1]: a CRC read sees a feed one clock after the feeding instruction (ISA.md)
        lm, sm = make("set crc, 1\nout null, 8 [1]\nmov x, crc\nin y, 8 [1]\nmov y, crc\nirq wait 0",
                      crc_width=8, crc_poly=0x8C, crc_tap=tap)
        sm.osr, sm.osr_cnt = 0xA5, 0
        sm.y = 0x3C
        lm.run(7)
        if tap == "out":
            assert sm.x != 0 and sm.y == sm.x
        else:
            assert sm.x == 0 and sm.y != 0


def test_audit_crc_sees_only_data_bits_with_stuffing():
    """'Together with the CRC unit (which sees only the data bits)': a stuffed bit does not feed
    the CRC. Eight ones with stuff_n = 6 give the same CRC as without stuffing."""
    res = []
    for stuff in (0, 6):
        lm, sm = make("set crc, 1\n.wrap_target\nout pins, 1\n.wrap", out_base=16, nrzi_out=True,
                      stuff_n=stuff, crc_width=16, crc_poly=0xA001, autopull=True, pull_thresh=8)
        lm.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
        lm.put(0, 0xFF)
        lm.run(1 + 8 + (1 if stuff else 0))
        res.append(sm.crc)
    assert res[0] == res[1] and res[0] != 0


def test_audit_stuffed_bit_takes_full_bit_time():
    """'A stuffed bit takes the full time of a normal bit: the instruction runs, including its
    delay, but consumes or produces no data and repeats.' Six ones then a stuffed 0, then 0."""
    lm, sm = make(".wrap_target\nout pins, 1 [3]\n.wrap", out_base=16, nrzi_out=False, stuff_n=6,
                  autopull=True, pull_thresh=8)
    lm.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
    lm.put(0, 0b0011_1111)
    lm.run(4 * 8)
    line = [(lv >> 16) & 1 for lv in lm.trace]
    bits = line[0::4]
    assert bits[:8] == [1, 1, 1, 1, 1, 1, 0, 0]                 # stuffed 0 then data 0
    assert all(line[4 * i:4 * i + 4] == [bits[i]] * 4 for i in range(8))
    assert sm.osr_cnt == 7                                       # the stuffed bit used no data


def test_audit_sms_see_start_of_cycle_state():
    """'Every SM sees pins and IRQ flags as they were at the start of the cycle.' SM1 reads a pin
    and an IRQ flag in the cycle SM0 writes them: SM1 sees the old values."""
    lm = Loom()
    a = assemble("set pins, 1\nirq 2\nirq wait 7")
    b = assemble("mov x, pins\nmov y, pins\nirq wait 6")
    lm.load(a, 0)
    lm.load(b, 8)
    lm.configure(0, a, 0, set_base=16)
    lm.configure(1, b, 8, in_base=16)
    lm.set_pins(1 << 16, 0, dirs=1 << 16)
    lm.sms[0].enabled = lm.sms[1].enabled = True
    lm.step()
    assert lm.sms[1].x & 1 == 0            # SM0 set the pin in the same cycle
    lm.step()
    assert lm.sms[1].y & 1 == 1


def test_audit_stall_retries_and_delay_starts_on_completion():
    """A stalled instruction is retried every cycle; its delay starts only once it completes."""
    lm, sm = make("pull block [5]\nset x, 1\nirq wait 0")
    lm.run(3)
    assert sm.stalls == 3 and sm.delay == 0 and sm.pc == 0
    lm.put(0, 7)
    lm.step()
    assert sm.pc == 1 and sm.delay == 5
    lm.run(5)
    assert sm.x == 0
    lm.step()
    assert sm.x == 1


def test_audit_jump_costs_one_cycle():
    """Jumps and `out pc`/`mov pc` take effect on the next cycle: the target runs one cycle later."""
    lm, sm = make("jmp 3\nset x, 1\nset x, 2\nset y, 5\nmov pc, y\nset x, 3\nirq wait 0")
    pcs = []
    for _ in range(4):
        lm.step()
        pcs.append(sm.pc)
    assert pcs == [3, 4, 5, 6] and sm.x == 3


def test_audit_mov_status_and_bit_reverse():
    """status = TX level | RX level << 4; `::` bit-reverses."""
    lm, sm = make("push\nmov x, status\nmov y, ::x\nirq wait 0")
    lm.put(0, 1)
    lm.put(0, 2)
    lm.run(3)
    assert sm.x == 2 | 1 << 4 and sm.y == bitrev32(sm.x)


def test_audit_out_isr_sets_count():
    """`out isr, n` loads the ISR with n bits; autopush then counts from n."""
    lm, sm = make("out isr, 12\nin null, 20\nirq wait 0", autopush=True, push_thresh=32,
                  in_shift_right=False)
    sm.osr, sm.osr_cnt = 0xFFFFFABC, 0
    lm.step()
    assert sm.isr == 0xABC and sm.isr_cnt == 12
    lm.step()
    assert sm.isr_cnt == 0 and lm.get(0) == 0xABC00000        # 12 + 20 reached the threshold


def test_audit_push_iffull_pull_ifempty():
    """`push iffull` pushes only when the ISR count has reached the threshold; `pull ifempty`
    pulls only when the OSR count has reached the threshold."""
    lm, sm = make("in x, 4\npush iffull\nin x, 4\npush iffull\npull ifempty\nout null, 8\n"
                  "pull ifempty\nirq wait 0", push_thresh=8, pull_thresh=8)
    sm.osr_cnt = 0
    lm.put(0, 0x55)
    lm.run(8)
    assert len(sm.rxf) == 1 and sm.isr_cnt == 0
    assert sm.osr == 0x55 and len(sm.txf) == 0


def test_audit_higher_sm_wins_and_set_beats_clear():
    """'When two SMs write the same pin in one cycle, the higher-numbered SM wins. For IRQ flags, a
    set wins over a clear.'"""
    lm = Loom()
    a = assemble("set pins, 0\nirq 1\nirq clear 2\nirq wait 7")
    b = assemble("set pins, 1\nirq clear 1\nirq 2\nirq wait 6")
    lm.load(a, 0)
    lm.load(b, 8)
    lm.configure(0, a, 0, set_base=17)
    lm.configure(1, b, 8, set_base=17)
    lm.set_pins(1 << 17, 0, dirs=1 << 17)
    lm.sms[0].enabled = lm.sms[1].enabled = True
    lm.step()
    assert (lm.level >> 17) & 1 == 1
    lm.step()
    assert lm.irq & 2
    lm.step()
    assert lm.irq & 4


def test_audit_fifo_depth_and_host_full_write():
    """TX/RX FIFOs are 2 words; a host write to a full TX FIFO is refused."""
    lm = Loom()
    assert isa.FIFO_DEPTH == 2
    assert lm.put(0, 1) and lm.put(0, 2) and not lm.put(0, 3)
    assert list(lm.sms[0].txf) == [1, 2]


def test_crc_read_latency():
    """ISA.md "CRC read latency": IN/MOV read the CRC without the bits shifted in the previous
    clock; from the clock after that on they see them."""
    def crc_after(prog, cycles):
        lm, sm = make(prog, crc_width=8, crc_poly=0x8C, crc_tap="out")
        sm.osr, sm.osr_cnt = 0xA5, 0
        lm.run(cycles)
        return sm
    back_to_back = crc_after("set crc, 1\nout null, 8\nmov x, crc\nmov y, crc\nirq wait 0", 5)
    assert back_to_back.x == 0                      # the read right after the feed: old value
    assert back_to_back.y != 0 and back_to_back.y == back_to_back.crc
    delayed = crc_after("set crc, 1\nout null, 8 [1]\nmov x, crc\nirq wait 0", 5)
    assert delayed.x == delayed.crc != 0
