"""Models of the outside world, written independently of the engine.

A device sees the resolved pin levels once per system clock (tick) and says
which pins it drives (drive). Open-drain devices only ever drive 0.
"""


class UartSource:
    """Sends bytes (8N1, LSB first) on one pin. bit_cycles = system clocks per bit."""

    def __init__(self, pin, bit_cycles, frames, start=50, gap=0, stop_bits=1):
        self.pin, self.bc = pin, bit_cycles
        self.wave = [1] * start
        for b in frames:
            bits = [0] + [(b >> i) & 1 for i in range(8)] + [1] * stop_bits
            for v in bits:
                self.wave += [v] * bit_cycles
            self.wave += [1] * gap
        self.now = 0

    def drive(self):
        return {self.pin: self.wave[self.now] if self.now < len(self.wave) else 1}

    def tick(self, cycle, level):
        self.now = cycle + 1

    @property
    def done_cycle(self):
        return len(self.wave)


def decode_uart(trace, pin, bit_cycles):
    """Decode 8N1 frames from a recorded pin trace. Returns [(byte, stop_ok, start_cycle)]."""
    line = [(lv >> pin) & 1 for lv in trace]
    out, t = [], 1
    while t < len(line):
        if line[t - 1] == 1 and line[t] == 0:
            mid = lambda k: t + bit_cycles * k + bit_cycles // 2
            if mid(9) >= len(line):
                break
            if line[mid(0)] != 0:
                t += 1
                continue
            b = sum(line[mid(1 + i)] << i for i in range(8))
            out.append((b, line[mid(9)] == 1, t))
            t = mid(9)
        t += 1
    return out


class SpiTarget:
    """SPI mode 0 target: samples MOSI on SCK rising, shifts MISO on SCK falling (MSB first)."""

    def __init__(self, sck, mosi, miso, cs=None, reply=b""):
        self.sck, self.mosi, self.miso, self.cs = sck, mosi, miso, cs
        self.reply = list(reply)
        self.received = []
        self.shift_in, self.nbits = 0, 0
        self.out_byte = self.reply.pop(0) if self.reply else 0xFF
        self.out_bit = 7
        self.prev_sck = 0

    def drive(self):
        return {self.miso: (self.out_byte >> self.out_bit) & 1}

    def tick(self, cycle, level):
        sck = (level >> self.sck) & 1
        selected = self.cs is None or ((level >> self.cs) & 1) == 0
        if selected and sck and not self.prev_sck:
            self.shift_in = ((self.shift_in << 1) | ((level >> self.mosi) & 1)) & 0xFF
            self.nbits += 1
            if self.nbits == 8:
                self.received.append(self.shift_in)
                self.nbits = 0
        if selected and not sck and self.prev_sck:
            if self.out_bit == 0:
                self.out_byte = self.reply.pop(0) if self.reply else 0xFF
                self.out_bit = 7
            else:
                self.out_bit -= 1
        self.prev_sck = sck


class I2cTarget:
    """I2C target with a register file (like an EEPROM).

    Write: [addr+W] [pointer] [data...]   Read: [addr+R] -> mem[pointer++] ...
    stretch: system clocks to hold SCL low after each ACK it sends.
    """

    def __init__(self, sda, scl, address, size=256, stretch=0):
        self.sda, self.scl, self.addr = sda, scl, address
        self.mem = [0] * size
        self.ptr = 0
        self.stretch = stretch
        self.hold = 0
        self.state = "idle"
        self.sda_low = False
        self.prev = (1, 1)
        self.log = []          # ("start"|"stop"|"byte", value, acked)
        self.first_write = True

    def drive(self):
        d = {}
        if self.sda_low:
            d[self.sda] = 0
        if self.hold:
            d[self.scl] = 0
        return d

    def _load_read_bit(self):
        self.sda_low = ((self.rbyte >> self.rbit) & 1) == 0

    def tick(self, cycle, level):
        if self.hold:
            self.hold -= 1
        sda, scl = (level >> self.sda) & 1, (level >> self.scl) & 1
        psda, pscl = self.prev
        self.prev = (sda, scl)
        if scl and pscl and psda and not sda and not self.sda_low:      # START or repeated START
            self.log.append(("start", None, None))
            self.state, self.shift, self.bits = "addr", 0, 0
            return
        if scl and pscl and not psda and sda:                            # STOP
            self.log.append(("stop", None, None))
            self.state, self.sda_low = "idle", False
            return
        rising, falling = scl and not pscl, pscl and not scl
        st = self.state
        if rising:
            if st in ("addr", "wdata"):
                self.shift = ((self.shift << 1) | sda) & 0xFF
                self.bits += 1
            elif st == "rdata":
                self.rcount += 1
            elif st == "rack":
                self.master_ack = sda == 0
        if falling:
            if st in ("addr", "wdata") and self.bits == 8:
                b = self.shift
                if st == "addr":
                    ok = (b >> 1) == self.addr
                    self.log.append(("byte", b, ok))
                    if ok:
                        self.sda_low, self.rw = True, b & 1
                        self.state = "ack_addr"
                        self.first_write = True
                    else:
                        self.state = "idle"
                else:
                    self.log.append(("byte", b, True))
                    if self.first_write:
                        self.ptr, self.first_write = b % len(self.mem), False
                    else:
                        self.mem[self.ptr] = b
                        self.ptr = (self.ptr + 1) % len(self.mem)
                    self.sda_low, self.state = True, "ack_w"
            elif st == "ack_addr":
                self.hold = self.stretch
                if self.rw:
                    self.rbyte, self.rbit, self.rcount = self.mem[self.ptr], 7, 0
                    self.ptr = (self.ptr + 1) % len(self.mem)
                    self.state = "rdata"
                    self._load_read_bit()
                else:
                    self.sda_low, self.state, self.shift, self.bits = False, "wdata", 0, 0
            elif st == "ack_w":
                self.hold = self.stretch
                self.sda_low, self.state, self.shift, self.bits = False, "wdata", 0, 0
            elif st == "rdata":
                if self.rcount == 8:
                    self.sda_low, self.state = False, "rack"
                    self.log.append(("byte", self.rbyte, None))
                else:
                    self.rbit -= 1
                    self._load_read_bit()
            elif st == "rack":
                if self.master_ack:
                    self.rbyte, self.rbit, self.rcount = self.mem[self.ptr], 7, 0
                    self.ptr = (self.ptr + 1) % len(self.mem)
                    self.state = "rdata"
                    self._load_read_bit()
                else:
                    self.state = "idle"


# ---- USB-style line coding, written from the USB 2.0 spec (7.1.8, 7.1.9), independent of the engine

def usb_line_bits(data, stuff=6, idle=1):
    """Bytes (LSB first) -> line levels per bit time: bit stuffing, then NRZI (0 = transition)."""
    bits, ones = [], 0
    for byte in data:
        for i in range(8):
            b = (byte >> i) & 1
            bits.append(b)
            ones = ones + 1 if b else 0
            if ones == stuff:
                bits.append(0)
                ones = 0
    line, out = idle, []
    for b in bits:
        if b == 0:
            line ^= 1
        out.append(line)
    return out, len(bits) - 8 * len(data)


def usb_decode_levels(levels, stuff=6, idle=1):
    """Line levels per bit time -> bytes (undo NRZI, drop stuffed bits)."""
    bits, prev, ones, skip = [], idle, 0, False
    for lv in levels:
        b = int(lv == prev)
        prev = lv
        if skip:
            skip = False
            continue
        bits.append(b)
        ones = ones + 1 if b else 0
        if ones == stuff:
            skip, ones = True, 0
    return [sum(bits[8 * k + i] << i for i in range(8)) for k in range(len(bits) // 8)]


class LineSource:
    """Drives a list of line levels on a pin, bit_cycles each, after `start` idle cycles."""

    def __init__(self, pin, bit_cycles, levels, start=40, idle=1):
        self.pin, self.idle = pin, idle
        self.wave = [idle] * start + [v for v in levels for _ in range(bit_cycles)]
        self.now = 0

    def drive(self):
        return {self.pin: self.wave[self.now] if self.now < len(self.wave) else self.idle}

    def tick(self, cycle, level):
        self.now = cycle + 1
