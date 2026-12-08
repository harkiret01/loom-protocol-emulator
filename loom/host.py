"""Host-side drivers: load a protocol program into a state machine and talk to it.

On the chip the host is the demo board's microcontroller, writing configuration
registers and FIFOs over the host port; in the model it calls Loom methods directly.
"""
import os

from .asm import assemble_file

PROG_DIR = os.path.join(os.path.dirname(__file__), "..", "programs")


def program(name):
    return assemble_file(os.path.join(PROG_DIR, name + ".loom"))


class UartTx:
    def __init__(self, loom, sm, pin, offset=0, clkdiv=1):
        self.loom, self.sm, self.pin = loom, sm, pin
        self.prog = program("uart_tx")
        loom.load(self.prog, offset)
        loom.configure(sm, self.prog, offset, clkdiv=clkdiv, out_base=pin, out_count=1,
                       sideset_base=pin, out_shift_right=True)
        loom.set_pins(1 << pin, 1 << pin, dirs=1 << pin)
        loom.sms[sm].enabled = True
        self.bit_cycles = 8 * clkdiv

    def write(self, data):
        for b in data:
            self.loom.run_until(lambda: self.loom.put(self.sm, b))


class UartRx:
    def __init__(self, loom, sm, pin, offset=0, clkdiv=1):
        self.loom, self.sm = loom, sm
        self.prog = program("uart_rx")
        loom.load(self.prog, offset)
        loom.configure(sm, self.prog, offset, clkdiv=clkdiv, in_base=pin, jmp_pin=pin, in_shift_right=True)
        loom.sms[sm].enabled = True

    def read_available(self):
        out = []
        while (w := self.loom.get(self.sm)) is not None:
            out.append(w >> 24)
        return out


class SpiController:
    def __init__(self, loom, sm, sck, mosi, miso, cs, offset=0, clkdiv=1):
        self.loom, self.sm, self.cs = loom, sm, cs
        self.prog = program("spi_mode0")
        loom.load(self.prog, offset)
        loom.configure(sm, self.prog, offset, clkdiv=clkdiv, sideset_base=sck, out_base=mosi, out_count=1,
                       in_base=miso, out_shift_right=False, in_shift_right=False,
                       autopull=True, pull_thresh=8, autopush=True, push_thresh=8)
        pins = (1 << sck) | (1 << mosi) | (1 << cs)
        loom.set_pins(pins, 1 << cs, dirs=pins)          # CS idle high, SCK/MOSI low
        loom.sms[sm].enabled = True

    def transfer(self, data):
        lm, got = self.loom, []
        lm.set_pins(1 << self.cs, 0)
        for b in data:
            while not lm.put(self.sm, b << 24):
                got += [w & 0xFF for w in self._drain()]
                lm.step()
        for _ in range(100000):
            got += [w & 0xFF for w in self._drain()]
            if len(got) >= len(data):
                break
            lm.step()
        lm.run(4)
        lm.set_pins(1 << self.cs, 1 << self.cs)
        return got

    def _drain(self):
        out = []
        while (w := self.loom.get(self.sm)) is not None:
            out.append(w)
        return out


class I2cController:
    def __init__(self, loom, sm, sda, offset=0, clkdiv=1):
        """SDA on pin sda, SCL on pin sda+1."""
        self.loom, self.sm, self.offset = loom, sm, offset
        self.prog = program("i2c")
        loom.load(self.prog, offset)
        loom.configure(sm, self.prog, offset, clkdiv=clkdiv, in_base=sda, out_base=sda, out_count=1,
                       set_base=sda, set_count=1, sideset_base=sda + 1,
                       out_shift_right=False, in_shift_right=False)
        pins = 3 << sda
        loom.set_pins(pins, 0, dirs=0)                    # latches 0, both lines released
        loom.sms[sm].enabled = True

    def _cmd(self, label, bits9=0):
        word = ((self.offset + self.prog.labels[label]) << 27) | ((bits9 & 0x1FF) << 18)
        self.loom.run_until(lambda: self.loom.put(self.sm, word))

    def _byte(self, value, ack_bit):
        """Send 8 bits + ACK bit; returns (byte seen on SDA, ack bit seen)."""
        self._cmd("byte", ~((value << 1) | ack_bit) & 0x1FF)
        res = []
        self.loom.run_until(lambda: (w := self.loom.get(self.sm)) is not None and not res.append(w))
        w = res[0] & 0x1FF
        return w >> 1, w & 1

    def _finish(self):
        sm = self.loom.sms[self.sm]
        self.loom.run_until(lambda: not sm.txf and sm.pc == self.offset + self.prog.labels["cmd"] + 0
                            and sm.delay == 0)

    def write(self, addr, data):
        """Returns False if any byte was not acknowledged."""
        self._cmd("start")
        ok = self._byte(addr << 1, 1)[1] == 0
        for b in data:
            if ok:
                ok = self._byte(b, 1)[1] == 0
        self._cmd("stop")
        self._finish()
        return ok

    def write_read(self, addr, wdata, n):
        self._cmd("start")
        ok = self._byte(addr << 1, 1)[1] == 0
        for b in wdata:
            ok = ok and self._byte(b, 1)[1] == 0
        self._cmd("rstart")
        ok = ok and self._byte((addr << 1) | 1, 1)[1] == 0
        out = []
        for i in range(n):
            last = i == n - 1
            out.append(self._byte(0xFF, 1 if last else 0)[0])   # ACK all but the last byte
        self._cmd("stop")
        self._finish()
        return ok, out
