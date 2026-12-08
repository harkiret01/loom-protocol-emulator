"""The MicroPython board driver must produce exactly the register writes the testbenches use."""
import importlib.util
import os

from loom import regs
from loom.host import program

spec = importlib.util.spec_from_file_location("loom_board", os.path.join(os.path.dirname(__file__), "..", "firmware", "loom_board.py"))
lb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lb)


class Pin:
    def __init__(self, v=0):
        self.v = v

    def value(self, v=None):
        if v is None:
            return self.v
        self.v = v


def capture(prog, offset, **cfg):
    lm = lb.Loom(Pin(), Pin(), Pin(), Pin())
    log = []
    lm.write = lambda addr, *w: log.extend((addr, x) for x in w)
    d = {"words": prog.words, "wrap_target": prog.wrap_target, "wrap": prog.wrap, "sideset_bits": prog.sideset_bits,
         "sideset_opt": prog.sideset_opt, "sideset_pindirs": prog.sideset_pindirs}
    lm.load(1, d, offset, **cfg)
    return log


def test_driver_matches_register_map():
    for name, cfg in [("uart_tx", dict(clkdiv=4, out_base=16, sideset_base=16)),
                      ("i2c", dict(in_base=20, out_base=20, set_base=20, sideset_base=21, out_shift_right=False,
                                   in_shift_right=False)),
                      ("nrzi_rx", dict(in_base=17, autopush=True, push_thresh=8, nrzi_in=True, stuff_n=6,
                                       crc_width=16, crc_poly=0xA001, crc_init_ones=True, crc_tap="in"))]:
        p = program(name)
        drv_cfg = {k: v for k, v in cfg.items() if k != "crc_tap"}
        if cfg.get("crc_tap") == "in":
            drv_cfg["crc_tap_in"] = 1
        got = capture(p, 6, **drv_cfg)
        want = regs.load_ops(p, 6) + regs.configure_ops(1, regs.config_for(p, 6, **cfg), 6)
        assert got == want, name


def test_spi_frames():
    lm = lb.Loom(Pin(), Pin(), Pin(), Pin())
    sent = []
    lm._xfer = lambda data: sent.append(bytes(data)) or bytearray(len(data))
    lm.write(0x29, 0x41, 0x42)
    assert sent[0] == regs.spi_write(0x29, [0x41, 0x42])
