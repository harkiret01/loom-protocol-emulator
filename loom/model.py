"""Cycle-accurate reference model of the Loom protocol engine.

The RTL is checked against this model, so every rule here is part of the spec
(docs/ISA.md). One call to Loom.step() is one rising edge of the system clock.
"""
from collections import deque
from dataclasses import dataclass, field

from . import isa

M32 = 0xFFFFFFFF


def crc_fold(c, bits, n, poly):
    """Shift n bits (bit 0 first) through the reflected LFSR."""
    for k in range(n):
        fb = (c ^ (bits >> k)) & 1
        c >>= 1
        if fb:
            c ^= poly & M32
    return c


def crc_start(c):
    return ((1 << min(c.crc_width, 32)) - 1) if (c.crc_init_ones and c.crc_width) else 0


def bitrev32(v):
    return int(f"{v & M32:032b}"[::-1], 2)


@dataclass
class SMConfig:
    clkdiv: int = 1                 # instruction cycles happen every clkdiv system clocks
    out_base: int = 16
    out_count: int = 1
    set_base: int = 16
    set_count: int = 1
    in_base: int = 16
    sideset_base: int = 16
    jmp_pin: int = 16
    out_shift_right: bool = True    # True: LSB first
    in_shift_right: bool = True
    autopull: bool = False
    pull_thresh: int = 32
    autopush: bool = False
    push_thresh: int = 32
    crc_width: int = 0              # 0 = CRC unit off; else 1-32 (sets the initial value's width)
    crc_poly: int = 0               # reflected (LSB-first) form, e.g. 0xEDB88320 for CRC-32;
                                    # MSB-first CRCs use the bit-reversed polynomial (see docs/ISA.md)
    crc_init_ones: bool = False     # initial value: all ones (crc_width bits) or zero
    crc_tap: str = "out"            # which shifter feeds the CRC: "out", "in"
    nrzi_out: bool = False          # line coder on 1-bit OUT PINS: a 0 bit toggles the line, a 1 keeps it (USB)
    nrzi_in: bool = False           # line coder on 1-bit IN PINS: bit = 1 if the line did not change
    stuff_n: int = 0                # bit stuffing: after n ones insert (TX) / drop (RX) one 0; 0 = off
    match_mask: int = 0             # WAIT MATCH: wait until (pins >> in_base) & mask == value
    match_value: int = 0
    # filled in from the program by Loom.configure()
    sideset_bits: int = 0
    sideset_opt: bool = False
    sideset_pindirs: bool = False
    wrap_target: int = 0
    wrap: int = 31
    start_pc: int = 0               # where a restart puts the PC


def reset_config():
    """The configuration an SM has after power-on or rst_n (docs/ISA.md, "Reset values"): the RTL's
    reset register values CLKDIV 1, PINCTRL 0, EXECCTRL 0x0007C00, SHIFTCTRL 0x0008203,
    CRC_POLY/MATCH_MASK/MATCH_VALUE 0. Every pin base and count is 0, wrap 31, thresholds 32.
    SMConfig()'s own defaults (bases 16, counts 1) are a convenience for building a configuration
    that the host then writes; they are not what the chip holds before that write."""
    return SMConfig(out_base=0, out_count=0, set_base=0, set_count=0, in_base=0, sideset_base=0, jmp_pin=0)


@dataclass
class SM:
    cfg: SMConfig = field(default_factory=reset_config)
    enabled: bool = False
    pc: int = 0
    x: int = 0
    y: int = 0
    osr: int = 0
    osr_cnt: int = 32               # bits shifted out since the last refill (32 = empty)
    isr: int = 0
    isr_cnt: int = 0
    crc_q: int = 0                  # committed CRC: what IN/MOV read
    crc_pend: tuple = None          # (bits in shift order, n, clock) shifted in but not folded in yet
    crc_on: bool = False
    delay: int = 0
    div_cnt: int = 0
    irq_wait: bool = False
    tx_line: int = 1                # line coder state
    tx_ones: int = 0
    rx_prev: int = 1
    rx_ones: int = 0
    restart_pending: bool = False
    restart_cycle: int = -10        # clock in which the last restart took effect (none yet)

    @property
    def crc(self):
        """The CRC with any pending bits folded in, using the polynomial in effect now. The RTL folds
        pending bits into crc_q one clock after the feed, with that clock's CRC_POLY (docs/ISA.md)."""
        if self.crc_pend is None:
            return self.crc_q
        bits, n, _ = self.crc_pend
        return crc_fold(self.crc_q, bits, n, self.cfg.crc_poly)

    @crc.setter
    def crc(self, value):
        self.crc_q, self.crc_pend = value, None
    txf: deque = field(default_factory=deque)   # host -> engine
    rxf: deque = field(default_factory=deque)   # engine -> host
    stalls: int = 0


class Loom:
    def __init__(self, n_sm=2):
        self.imem = [0] * isa.IMEM_WORDS
        self.sms = [SM() for _ in range(n_sm)]
        self.irq = 0
        self.irq_snap = self.irq_set = self.irq_clr = 0
        self.pin_out = 0
        self.pin_oe = 0
        self.cycle = 0
        self.devices = []
        self.trace = []           # pin levels after each cycle
        self.coverage = {}        # functional coverage bins hit (see loom/coverage.py)
        self.level = self._resolve()
        self.settle()

    def settle(self, ext=None):
        """Resolve the pins and fill the input synchronizer as if the outside levels had been steady
        for two clocks (ext: the outside levels to assume, default what the devices drive now)."""
        self.level = self._resolve()
        e = self._ext() if ext is None else ext
        self.ext_hist = [e, e]
        self.seen = self._seen(e)

    def _ext(self):
        """Levels on the input pads, as the synchronizer samples them. A uio pad carries whatever is
        on the wire, including the chip's own drive while its direction bit is set, so this is the
        resolved level (devices pulling low win, else the pull-up, else the chip's drive)."""
        return self.level

    def _seen(self, ext_sync):
        """Pins as the state machines see them: a pin the chip drives reads its output latch now;
        any other pin reads the synchronized outside level (two clocks old)."""
        lv = 0
        for p in range(isa.NUM_PINS):
            if p in isa.OUTPUT_ONLY or (p not in isa.INPUT_ONLY and (self.pin_oe >> p) & 1):
                v = (self.pin_out >> p) & 1
            else:
                v = (ext_sync >> p) & 1
            lv |= v << p
        return lv

    def level_reg(self):
        """Host register 0x43 as read in the clock just simulated: the pins as the state machines saw
        them in that clock (outside levels two clocks late, driven pins from their latches)."""
        return self.seen & ((1 << isa.NUM_PINS) - 1)

    # ---------------------------------------------------------------- host side
    def hw_reset(self):
        """rst_n low for a clock: every register to its reset value; instruction memory is kept."""
        self.sms = [SM() for _ in self.sms]
        self.irq = self.irq_snap = self.irq_set = self.irq_clr = 0
        self.pin_out = self.pin_oe = 0
        self.level = self._resolve()
        self.seen = self._seen(self.ext_hist[0])

    def load(self, prog, offset=0):
        """Copy a program into instruction memory at offset, relocating jump targets."""
        if offset + len(prog.words) > isa.IMEM_WORDS:
            raise ValueError("program does not fit")
        for i, w in enumerate(prog.words):
            if w >> 13 == isa.OP_JMP:
                w = (w & ~0x1F) | ((w + offset) & 0x1F)
            self.imem[offset + i] = w
        return offset

    def configure(self, n, prog, offset=0, **kw):
        sm = self.sms[n]
        sm.cfg = SMConfig(**kw)
        sm.cfg.sideset_bits = prog.sideset_bits
        sm.cfg.sideset_opt = prog.sideset_opt
        sm.cfg.sideset_pindirs = prog.sideset_pindirs
        sm.cfg.wrap_target = offset + prog.wrap_target
        sm.cfg.wrap = offset + prog.wrap
        sm.cfg.start_pc = offset
        sm.pc = offset
        sm.crc = crc_start(sm.cfg)
        return sm

    def restart(self, n):
        """Host restart (CTRL bit 1). It takes effect at the next clock: that clock runs no instruction
        of this SM; its registers and FIFOs are cleared and the PC goes to start_pc."""
        self.sms[n].restart_pending = True

    def _do_restart(self, sm):
        sm.restart_pending = False
        sm.restart_cycle = self.cycle
        sm.pc, sm.x, sm.y, sm.isr, sm.osr, sm.isr_cnt, sm.osr_cnt = sm.cfg.start_pc, 0, 0, 0, 0, 0, 32
        sm.crc, sm.crc_on, sm.delay, sm.div_cnt, sm.irq_wait = crc_start(sm.cfg), False, 0, 0, False
        sm.tx_line, sm.rx_prev, sm.tx_ones, sm.rx_ones = 1, 1, 0, 0
        sm.txf.clear()
        sm.rxf.clear()

    def set_pins(self, mask, value, dirs=None):
        """Host writes pin output latches (and optionally directions) directly."""
        self.pin_out = (self.pin_out & ~mask) | (value & mask)
        if dirs is not None:
            self.pin_oe = (self.pin_oe & ~mask) | (dirs & mask)
        self.level = self._resolve()
        self.seen = self._seen(self.ext_hist[0])

    def _in_restart_clock(self, sm):
        # host FIFO accesses issued in the clock where a restart takes effect are lost (the clear wins)
        return sm.restart_cycle == self.cycle - 1

    def put(self, n, word):
        sm = self.sms[n]
        if len(sm.txf) >= isa.FIFO_DEPTH or self._in_restart_clock(sm):
            return False
        sm.txf.append(word & M32)
        return True

    def get(self, n):
        sm = self.sms[n]
        if self._in_restart_clock(sm):
            raise RuntimeError("RX FIFO read in the clock where a restart takes effect: data undefined")
        return sm.rxf.popleft() if sm.rxf else None

    # ---------------------------------------------------------------- pins
    def _resolve(self):
        lv = 0
        drive = {}
        for d in self.devices:
            for p, v in d.drive().items():
                drive[p] = min(v, drive.get(p, 1))   # any device pulling low wins
        for p in range(isa.NUM_PINS):
            chip = None
            if p in isa.OUTPUT_ONLY or (p not in isa.INPUT_ONLY and (self.pin_oe >> p) & 1):
                chip = (self.pin_out >> p) & 1
            dev = drive.get(p)
            if dev == 0 or chip == 0:
                v = 0
            elif chip == 1 or dev == 1:
                v = 1
            else:
                v = 1                                  # pull-up
            lv |= v << p
        return lv

    def _read(self, base, n=32):
        v = 0
        for i in range(n):
            v |= ((self.seen >> ((base + i) % isa.NUM_PINS)) & 1) << i
        return v

    def _write(self, base, count, value, dirs=False):
        for i in range(min(count, isa.NUM_PINS)):
            p = (base + i) % isa.NUM_PINS
            b = (value >> i) & 1
            if dirs:
                self.pin_oe = (self.pin_oe & ~(1 << p)) | (b << p)
            else:
                self.pin_out = (self.pin_out & ~(1 << p)) | (b << p)

    # ---------------------------------------------------------------- run
    def step(self):
        ext_now = self._ext()                   # sampled into the synchronizer at this edge
        lv_in = self.seen = self._seen(self.ext_hist[0])
        self.irq_snap, self.irq_set, self.irq_clr = self.irq, 0, 0
        for sm in self.sms:
            if sm.restart_pending:
                self._do_restart(sm)
            else:
                self._step_sm(sm, lv_in)
        for sm in self.sms:                    # bits queued in an earlier clock are folded in now
            if sm.crc_pend is not None and sm.crc_pend[2] < self.cycle:
                sm.crc = sm.crc
        self.irq = (self.irq & ~self.irq_clr | self.irq_set) & 0xFF
        self.level = self._resolve()
        for d in self.devices:
            d.tick(self.cycle, self.level)
        self.level = self._resolve()
        self.trace.append(self.level)
        self.ext_hist = [self.ext_hist[1], ext_now]
        self.cycle += 1

    def run(self, cycles):
        for _ in range(cycles):
            self.step()

    def run_until(self, cond, limit=200000):
        for _ in range(limit):
            if cond():
                return True
            self.step()
        raise TimeoutError(f"condition not met in {limit} cycles")

    # ---------------------------------------------------------------- one state machine
    def _crc_feed(self, sm, data, n, lsb_first):
        if not (sm.crc_on and sm.cfg.crc_width) or n > 8:
            return                     # the CRC unit takes shifts of 1-8 bits per instruction
        b = f"crc.{sm.cfg.crc_tap}.{'lsb' if lsb_first else 'msb'}.{'8' if n == 8 else 'lt8'}"
        self.coverage[b] = self.coverage.get(b, 0) + 1
        order = range(n) if lsb_first else range(n - 1, -1, -1)
        bits = sum(((data >> i) & 1) << k for k, i in enumerate(order))
        sm.crc = sm.crc                # fold in any earlier pending bits, then queue these
        sm.crc_pend = (bits, n, self.cycle)

    def _crc_read(self, sm):
        """The CRC as IN/MOV see it: a feed becomes visible one clock after the instruction that made it."""
        return sm.crc_q

    def _cover(self, op, arg, done, sm, c):
        from .coverage import bins_for
        for b in bins_for(op, arg, done, c):
            self.coverage[b] = self.coverage.get(b, 0) + 1

    def _refill(self, sm):
        sm.osr = sm.txf.popleft()
        sm.osr_cnt = 0

    def _step_sm(self, sm, lv):
        if not sm.enabled:
            return
        sm.div_cnt += 1
        if sm.div_cnt < sm.cfg.clkdiv:
            return
        sm.div_cnt = 0
        if sm.delay:
            sm.delay -= 1
            return
        c = sm.cfg
        ins = self.imem[sm.pc]
        op, fld, arg = ins >> 13, (ins >> 8) & 0x1F, ins & 0xFF
        # side-set: applied when the instruction issues, also while it stalls
        ssw = c.sideset_bits + (1 if c.sideset_opt else 0)
        delay = fld & ((1 << (5 - ssw)) - 1)
        if c.sideset_bits:
            ss = fld >> (5 - ssw)
            if not c.sideset_opt or (ss >> c.sideset_bits) & 1:
                self._write(c.sideset_base, c.sideset_bits, ss & ((1 << c.sideset_bits) - 1), c.sideset_pindirs)
        jumped = False
        done = True
        if op == isa.OP_JMP:
            cond, addr = arg >> 5, arg & 0x1F
            take = [True, sm.x == 0, sm.x != 0, sm.y == 0, sm.y != 0, sm.x != sm.y,
                    bool((lv >> c.jmp_pin) & 1), sm.osr_cnt < c.pull_thresh][cond]
            if cond == 2:
                sm.x = (sm.x - 1) & M32
            if cond == 4:
                sm.y = (sm.y - 1) & M32
            if take:
                sm.pc, jumped = addr, True
        elif op == isa.OP_WAIT:
            pol, src, idx = arg >> 7, (arg >> 5) & 3, arg & 0x1F
            if src == 0:
                ok = ((lv >> idx) & 1) == pol
            elif src == 1:
                ok = ((lv >> ((c.in_base + idx) % isa.NUM_PINS)) & 1) == pol
            elif src == 2:
                ok = ((self.irq_snap >> (idx & 7)) & 1) == pol
                if ok and pol:
                    self.irq_clr |= 1 << (idx & 7)
            else:
                ok = (self._read(c.in_base) & c.match_mask) == (c.match_value & c.match_mask)
            done = ok
        elif op == isa.OP_IN and (arg >> 5) == 0 and (arg & 31) == 1 and (c.nrzi_in or c.stuff_n):
            # 1-bit IN PINS through the line decoder
            raw = (lv >> (c.in_base % isa.NUM_PINS)) & 1
            stuffed = c.stuff_n and sm.rx_ones >= c.stuff_n
            if not stuffed and c.autopush and sm.isr_cnt + 1 >= c.push_thresh and len(sm.rxf) >= isa.FIFO_DEPTH:
                done = False
            else:
                b = int(raw == sm.rx_prev) if c.nrzi_in else raw
                sm.rx_prev = raw
                if stuffed:
                    sm.rx_ones = 0                   # stuffed bit: dropped; the instruction repeats
                    jumped = True
                    self.coverage["coder.rx_stuff"] = self.coverage.get("coder.rx_stuff", 0) + 1
                else:
                    sm.rx_ones = sm.rx_ones + 1 if (b and c.stuff_n) else 0
                    if c.crc_tap == "in":
                        self._crc_feed(sm, b, 1, True)
                    sm.isr = ((sm.isr >> 1) | (b << 31)) if c.in_shift_right else ((sm.isr << 1) | b) & M32
                    sm.isr_cnt = min(32, sm.isr_cnt + 1)
                    if c.autopush and sm.isr_cnt >= c.push_thresh:
                        sm.rxf.append(sm.isr)
                        sm.isr, sm.isr_cnt = 0, 0
        elif op == isa.OP_IN:
            src, n = arg >> 5, (arg & 31) or 32
            if c.autopush and sm.isr_cnt + n >= c.push_thresh and len(sm.rxf) >= isa.FIFO_DEPTH:
                done = False
            else:
                data = {0: self._read(c.in_base), 1: sm.x, 2: sm.y, 4: self._crc_read(sm), 6: sm.isr, 7: sm.osr}.get(src, 0)
                data &= (1 << n) - 1
                if c.crc_tap == "in":
                    self._crc_feed(sm, data, n, c.in_shift_right)
                if c.in_shift_right:
                    sm.isr = ((sm.isr >> n) | (data << (32 - n))) & M32 if n < 32 else data
                else:
                    sm.isr = ((sm.isr << n) | data) & M32 if n < 32 else data
                sm.isr_cnt = min(32, sm.isr_cnt + n)
                if c.autopush and sm.isr_cnt >= c.push_thresh:
                    sm.rxf.append(sm.isr)
                    sm.isr, sm.isr_cnt = 0, 0
        elif op == isa.OP_OUT and (arg >> 5) == 0 and (arg & 31) == 1 and c.stuff_n and sm.tx_ones >= c.stuff_n:
            # stuffed 0 bit: no data consumed, the instruction repeats
            sm.tx_ones = 0
            v = (1 - sm.tx_line) if c.nrzi_out else 0
            sm.tx_line = v
            self._write(c.out_base, min(1, c.out_count), v)
            jumped = True                            # pc unchanged
            self.coverage["coder.tx_stuff"] = self.coverage.get("coder.tx_stuff", 0) + 1
        elif op == isa.OP_OUT:
            dst, n = arg >> 5, (arg & 31) or 32
            refilled = False
            if c.autopull and sm.osr_cnt >= c.pull_thresh:
                if not sm.txf:
                    done = False
                else:
                    self._refill(sm)
                    refilled = True
            if done:
                if c.out_shift_right:
                    data = sm.osr & ((1 << n) - 1)
                    sm.osr = (sm.osr >> n) if n < 32 else 0
                else:
                    data = (sm.osr >> (32 - n)) & ((1 << n) - 1)
                    sm.osr = (sm.osr << n) & M32 if n < 32 else 0
                sm.osr_cnt = min(32, sm.osr_cnt + n)
                if c.crc_tap == "out":
                    self._crc_feed(sm, data, n, c.out_shift_right)
                if dst == 0 and n == 1 and (c.nrzi_out or c.stuff_n):
                    sm.tx_ones = sm.tx_ones + 1 if (data and c.stuff_n) else 0
                    v = (sm.tx_line if data else 1 - sm.tx_line) if c.nrzi_out else data
                    sm.tx_line = v
                    self._write(c.out_base, min(1, c.out_count), v)
                elif dst == 0:
                    self._write(c.out_base, min(n, c.out_count), data)
                elif dst == 1:
                    sm.x = data
                elif dst == 2:
                    sm.y = data
                elif dst == 4:
                    self._write(c.out_base, min(n, c.out_count), data, dirs=True)
                elif dst == 5:
                    sm.pc, jumped = data & 0x1F, True
                elif dst == 6:
                    sm.isr, sm.isr_cnt = data, n
                if c.autopull and sm.osr_cnt >= c.pull_thresh and sm.txf and not refilled:
                    self._refill(sm)           # background refill (one FIFO read per cycle at most)
        elif op == isa.OP_PUSHPULL:
            is_pull, cond, block = arg >> 7, (arg >> 6) & 1, (arg >> 5) & 1
            if not is_pull:
                if cond and sm.isr_cnt < c.push_thresh:
                    pass
                elif len(sm.rxf) >= isa.FIFO_DEPTH:
                    if block:
                        done = False
                    else:
                        sm.isr, sm.isr_cnt = 0, 0
                else:
                    sm.rxf.append(sm.isr)
                    sm.isr, sm.isr_cnt = 0, 0
            else:
                if cond and sm.osr_cnt < c.pull_thresh:
                    pass
                elif not sm.txf:
                    if block:
                        done = False
                    else:
                        sm.osr, sm.osr_cnt = sm.x, 0
                else:
                    self._refill(sm)
        elif op == isa.OP_MOV:
            dst, mop, src = arg >> 5, (arg >> 3) & 3, arg & 7
            v = {0: self._read(c.in_base), 1: sm.x, 2: sm.y, 3: 0, 4: self._crc_read(sm),
                 5: len(sm.txf) | (len(sm.rxf) << 4), 6: sm.isr, 7: sm.osr}[src]
            if mop == 1:
                v = ~v & M32
            elif mop == 2:
                v = bitrev32(v)
            if dst == 0:
                self._write(c.out_base, c.out_count, v)
            elif dst == 1:
                sm.x = v
            elif dst == 2:
                sm.y = v
            elif dst == 3:
                self._write(c.out_base, c.out_count, v, dirs=True)
            elif dst == 5:
                sm.pc, jumped = v & 0x1F, True
            elif dst == 6:
                sm.isr, sm.isr_cnt = v, 0
            elif dst == 7:
                sm.osr, sm.osr_cnt = v, 0
        elif op == isa.OP_IRQ:
            clear, wait, idx = (arg >> 6) & 1, (arg >> 5) & 1, arg & 7
            bit = 1 << idx
            if clear:
                self.irq_clr |= bit
            elif wait:
                if not sm.irq_wait:
                    self.irq_set |= bit
                    sm.irq_wait = True
                    done = False
                elif self.irq_snap & bit:
                    done = False
                else:
                    sm.irq_wait = False
            else:
                self.irq_set |= bit
        elif op == isa.OP_SET:
            dst, v = arg >> 5, arg & 31
            if dst == 0:
                self._write(c.set_base, c.set_count, v)
            elif dst == 1:
                sm.x = v
            elif dst == 2:
                sm.y = v
            elif dst == 3:
                if not v & 2:                  # bit 1 = keep the current value
                    sm.crc = crc_start(c)
                sm.crc_on = bool(v & 1)        # bit 0 = accumulate
            elif dst == 4:
                self._write(c.set_base, c.set_count, v, dirs=True)
        self._cover(op, arg, done, sm, c)
        if not done:
            sm.stalls += 1
            return
        if not jumped:
            sm.pc = c.wrap_target if sm.pc == c.wrap else (sm.pc + 1) % isa.IMEM_WORDS
        sm.delay = delay
