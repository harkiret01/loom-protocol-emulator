"""Run the same scenario on the Python model and on the RTL (Icarus Verilog), compare every cycle.

The model runs live with the device models (UART, SPI, I2C targets). What the devices drive on the
pins each cycle is recorded and replayed to the RTL, together with the host's register writes, so
the RTL sees exactly what the model saw. Then the full state is compared after every clock edge:
pin latches, IRQ flags and, for each state machine, PC, X, Y, ISR/OSR and their counts, CRC,
delay counter and FIFO levels; plus every word the host reads from an RX FIFO.
"""
import os
import subprocess
import tempfile

from loom import isa
from loom.model import Loom
from loom.regs import pack_cfg

ROOT = os.path.join(os.path.dirname(__file__), "..")
RTL = ["src/loom_fifo.v", "src/loom_sm.v", "src/loom_core.v"]
FIELDS = ["pc", "x", "y", "isr", "isr_cnt", "osr", "osr_cnt", "crc", "crc_q", "delay", "tx", "rx"]


class Harness:
    def __init__(self, n_sm=2):
        self.lm = Loom(n_sm)
        self.lines = []
        self.setup_lines = 0
        self.reads = []          # values the model returned for host reads, in order

    # ---- setup (before the state machines start)
    def _bus(self, addr, data=0, we=1, re=0, ext=0xFFFFFF):
        self.lines.append((ext, we, re, addr, data & 0xFFFFFFFF))

    def load(self, prog, offset=0):
        self.lm.load(prog, offset)
        for i in range(len(prog.words)):
            self._bus(offset + i, self.lm.imem[offset + i])

    def configure(self, n, prog, offset=0, **cfg):
        sm = self.lm.configure(n, prog, offset, **cfg)
        self.start_cfg(n, offset)
        return sm

    def start_cfg(self, n, start_pc):
        c = self.lm.sms[n].cfg
        base = 0x20 + 0x10 * n
        pinctrl, execctrl, shiftctrl = pack_cfg(c, start_pc)
        for k, v in [(1, c.clkdiv), (2, pinctrl), (3, execctrl), (4, shiftctrl), (5, c.crc_poly),
                     (7, c.match_mask), (8, c.match_value), (0, 2)]:
            self._bus(base + k, v)
        self.lm.sms[n].pc = start_pc
        self.lm.sms[n].cfg.start_pc = start_pc
        from loom.model import crc_start
        self.lm.sms[n].crc = crc_start(c)

    def set_pins(self, mask, value, dirs=None):
        self.lm.set_pins(mask, value, dirs)
        self._bus(0x40, self.lm.pin_out)
        self._bus(0x41, self.lm.pin_oe)

    def put(self, n, word):
        assert self.lm.put(n, word)
        self._bus(0x20 + 0x10 * n + 9, word)

    # ---- run
    def start_lines(self, enable):
        """The clocks just before the run: the pads now carry the pins the host set up and what the
        devices drive, so two idle clocks and the enable write feed the core those levels, and the
        model's synchronizer starts from the same levels."""
        lm = self.lm
        lm.settle()
        pad = lm.level & 0xFFFFFF
        self._bus(0, we=0, ext=pad)
        self._bus(0, we=0, ext=pad)
        self._bus(0x44, sum(1 << n for n in enable), ext=pad)
        for n in enable:
            lm.sms[n].enabled = True
        self.setup_lines = len(self.lines)

    def run(self, cycles, host=None, enable=(0,)):
        lm = self.lm
        self.start_lines(enable)
        self.model_states = []
        for j in range(cycles):
            # the pad levels: what the devices drive (pull-up otherwise) and, on uio pins the chip
            # drives, its own output -- a real uio_in sees both
            ext = lm.level & 0xFFFFFF
            op = host(j, lm) if host else None          # decided on the state before this step
            lm.step()
            line = [ext, 0, 0, 0, 0]
            if op and op[0] == "put":
                accepted = lm.put(op[1], op[2])
                assert accepted or lm._in_restart_clock(lm.sms[op[1]]), "put into a full FIFO"
                line = [ext, 1, 0, 0x20 + 0x10 * op[1] + 9, op[2]]
            elif op and op[0] == "level":               # host read of the pin-level register 0x43
                self.reads.append(lm.level_reg())
                line = [ext, 0, 1, 0x43, 0]
            elif op and op[0] == "get":
                self.reads.append(lm.get(op[1]))
                line = [ext, 0, 1, 0x20 + 0x10 * op[1] + 10, 0]
            elif op and op[0] == "ctrl":                # CTRL write: bit 0 enable, bit 1 restart
                n, v = op[1], op[2]
                lm.sms[n].enabled = bool(v & 1)
                if v & 2:
                    lm.restart(n)
                line = [ext, 1, 0, 0x20 + 0x10 * n, v]
            elif op and op[0] == "shiftctrl":           # SHIFTCTRL write while running
                from loom.regs import apply_shiftctrl
                apply_shiftctrl(lm.sms[op[1]].cfg, op[2])
                line = [ext, 1, 0, 0x20 + 0x10 * op[1] + 4, op[2]]
            elif op and op[0] == "poly":                # CRC_POLY write while running
                lm.sms[op[1]].cfg.crc_poly = op[2]
                line = [ext, 1, 0, 0x20 + 0x10 * op[1] + 5, op[2]]
            elif op and op[0] == "reset":               # rst_n low for one clock; op[1:] = optional
                lm.hw_reset()                           # (addr, data) host write in the same clock,
                line = [ext, 2, 0, 0, 0]                # which reset must ignore
                if len(op) > 1:
                    line = [ext, 3, 0, op[1], op[2]]
            elif op and op[0] == "imem":                # instruction memory write while running
                lm.imem[op[1]] = op[2] & 0xFFFF
                line = [ext, 1, 0, op[1], op[2] & 0xFFFF]
            elif op:
                raise ValueError(f"unknown host operation {op[0]!r}")
            self.lines.append(tuple(line))
            self.model_states.append(self.snapshot())

    def snapshot(self):
        lm = self.lm
        st = [lm.pin_out & 0xFFFFFF, lm.pin_oe & 0xFFFFFF, lm.irq]
        for sm in lm.sms:
            st += [sm.pc, sm.x, sm.y, sm.isr, sm.isr_cnt, sm.osr, sm.osr_cnt, sm.crc, sm.crc_q, sm.delay, len(sm.txf), len(sm.rxf)]
        return st

    # ---- RTL
    def run_rtl(self, keep=None):
        d = keep or tempfile.mkdtemp(prefix="loom_cmp_")
        stim, dump, vvp = (os.path.join(d, f) for f in ("stim.hex", "dump.txt", "sim.vvp"))
        with open(stim, "w") as f:
            for ext, we, re_, addr, data in self.lines:
                f.write(f"{ext:06x}{we:02x}{re_:02x}{addr:02x}{data:08x}\n")
        subprocess.run(["iverilog", "-g2012", "-DLOOM_SIM_CHECKS", "-o", vvp, "tb/tb.v"] + RTL, cwd=ROOT, check=True)
        r = subprocess.run(["vvp", "-n", vvp, f"+stim={stim}", f"+dump={dump}", f"+n={len(self.lines)}"],
                           cwd=ROOT, capture_output=True, text=True)
        checks = [l for l in r.stdout.splitlines() if l.startswith("LOOM_SIM_CHECKS")]
        if checks:                                   # an RTL invariant failed: a design bug, not a tool error
            raise AssertionError(checks[0])
        r.check_returncode()
        states, reads = [], []
        for line in open(dump):
            if line.startswith("R "):
                v = line.split()[1]
                if "x" in v or "z" in v:
                    raise AssertionError(f"host read returned X/Z: {v}")
                reads.append(int(v, 16))
            else:
                t = line.split()
                if len(states) >= self.setup_lines and any(("x" in v or "z" in v) for v in t):
                    raise AssertionError(f"cycle {len(states) - self.setup_lines}: X/Z in RTL state: {line.strip()}")
                t = [v.replace("x", "0").replace("z", "0") for v in t]   # X allowed only during setup
                states.append([int(t[0], 16), int(t[1], 16), int(t[2], 16)] +
                              [int(v, 16) if i % 12 < 10 else int(v) for i, v in enumerate(t[3:])])
        return states[self.setup_lines:], reads

    def compare(self):
        rtl, reads = self.run_rtl()
        names = ["pin_out", "pin_oe", "irq"] + [f"sm{n}.{f}" for n in range(len(self.lm.sms)) for f in FIELDS]
        for k, (m, r) in enumerate(zip(self.model_states, rtl)):
            if m != r:
                diff = [f"{n}: model {a:#x} rtl {b:#x}" for n, a, b in zip(names, m, r) if a != b]
                raise AssertionError(f"cycle {k}: " + "; ".join(diff))
        assert len(rtl) == len(self.model_states), (len(rtl), len(self.model_states))
        assert reads == self.reads, (reads, self.reads)
        return len(rtl)
