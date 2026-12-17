"""Every protocol at the fastest rate docs/protocols.md gives for it (clkdiv 1). Outside levels reach
programs through the two-clock input synchronizer (docs/ISA.md), so the fastest rates are where a
program that samples too early would show it."""
import random

from loom.model import Loom
from loom import host
from loom.devices import UartSource, SpiTarget, I2cTarget


def test_spi_mode0_clkdiv1_12mhz():
    lm = Loom()
    reply = bytes([0x9F, 0x12, 0x34, 0xAB, 0xCD])
    tgt = SpiTarget(sck=16, mosi=17, miso=18, cs=19, reply=reply)
    lm.devices.append(tgt)
    spi = host.SpiController(lm, 0, sck=16, mosi=17, miso=18, cs=19, clkdiv=1)
    sent = [0x03, 0x00, 0x10, 0xFF, 0x5A]
    got = spi.transfer(sent)
    assert tgt.received == sent and got == list(reply)
    # SCK period is 5 clocks (12 MHz at 60 MHz): rising edges 5 clocks apart
    sck = [(lv >> 16) & 1 for lv in lm.trace]
    rises = [i for i in range(1, len(sck)) if sck[i] and not sck[i - 1]]
    assert rises[1] - rises[0] == 5


def test_uart_rx_clkdiv1_7_5_mbaud():
    rnd = random.Random(7)
    data = [rnd.randrange(256) for _ in range(20)]
    lm = Loom()
    rx = host.UartRx(lm, 0, 17, clkdiv=1)
    src = UartSource(17, 8, data, gap=1)
    lm.devices.append(src)
    got = []
    lm.run_until(lambda: (got.extend(rx.read_available()) or len(got) >= len(data)), limit=src.done_cycle + 500)
    assert got == data
    assert not lm.irq & (1 << 4)


def test_i2c_clkdiv1():
    lm = Loom()
    tgt = I2cTarget(sda=20, scl=21, address=0x50)
    lm.devices.append(tgt)
    i2c = host.I2cController(lm, 0, sda=20, clkdiv=1)
    assert i2c.write(0x50, [0x10, 0xDE, 0xAD])
    ok, data = i2c.write_read(0x50, [0x10], 2)
    assert ok and data == [0xDE, 0xAD]
