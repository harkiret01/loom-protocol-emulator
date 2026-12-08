import random

from loom.model import Loom
from loom import host
from loom.devices import UartSource, decode_uart, SpiTarget, I2cTarget

TX, RX = 16, 17


def test_uart_tx_matches_independent_decoder():
    lm = Loom()
    tx = host.UartTx(lm, 0, TX, clkdiv=3)
    msg = b"Loom! \x00\xff\x55\xaa"
    tx.write(msg)
    lm.run_until(lambda: not lm.sms[0].txf)
    lm.run(tx.bit_cycles * 22)
    frames = decode_uart(lm.trace, TX, tx.bit_cycles)
    assert [f[0] for f in frames] == list(msg)
    assert all(f[1] for f in frames)
    # back-to-back frames: exactly 10 bit times apart when the FIFO never runs dry
    starts = [f[2] for f in frames]
    assert starts[2] - starts[1] == 10 * tx.bit_cycles


def test_uart_rx_random_bytes_and_baud_error():
    rnd = random.Random(1)
    data = [rnd.randrange(256) for _ in range(40)]
    for bit_cycles, clkdiv in [(32, 4), (33, 4), (31, 4)]:          # nominal and +/-3 % baud error
        lm = Loom()
        rx = host.UartRx(lm, 0, RX, clkdiv=clkdiv)
        src = UartSource(RX, bit_cycles, data, gap=3)
        lm.devices.append(src)
        got = []
        lm.run_until(lambda: (got.extend(rx.read_available()) or len(got) >= len(data)), limit=src.done_cycle + 500)
        assert got == data, bit_cycles
        assert not lm.irq & (1 << 4)


def test_uart_rx_framing_error_sets_irq():
    lm = Loom()
    host.UartRx(lm, 0, RX, clkdiv=1)
    src = UartSource(RX, 8, [0x00], stop_bits=0)           # stop bit missing: line stays low
    src.wave += [0] * 8 + [1] * 40
    lm.devices.append(src)
    lm.run(len(src.wave) + 20)
    assert lm.irq & (1 << 4)


def test_uart_loopback_two_state_machines():
    lm = Loom()
    tx = host.UartTx(lm, 0, TX, offset=0, clkdiv=2)
    rx = host.UartRx(lm, 1, TX, offset=8, clkdiv=2)        # RX listens on the TX pin
    msg = list(b"two engines, one chip")
    got = []
    for b in msg:
        lm.run_until(lambda: lm.put(0, b) or (got.extend(rx.read_available()) and False))
    lm.run_until(lambda: (got.extend(rx.read_available()) or len(got) >= len(msg)), limit=5000)
    assert got == msg


def test_spi_mode0_full_duplex():
    lm = Loom()
    reply = bytes([0x9F, 0x12, 0x34, 0xAB, 0xCD])
    tgt = SpiTarget(sck=16, mosi=17, miso=18, cs=19, reply=reply)
    lm.devices.append(tgt)
    spi = host.SpiController(lm, 0, sck=16, mosi=17, miso=18, cs=19, clkdiv=2)
    sent = [0x03, 0x00, 0x10, 0xFF, 0x5A]
    got = spi.transfer(sent)
    assert tgt.received == sent
    assert got == list(reply)


def test_i2c_write_then_read_back():
    lm = Loom()
    tgt = I2cTarget(sda=20, scl=21, address=0x50)
    lm.devices.append(tgt)
    i2c = host.I2cController(lm, 0, sda=20, clkdiv=2)
    assert i2c.write(0x50, [0x10, 0xDE, 0xAD, 0xBE, 0xEF])
    assert tgt.mem[0x10:0x14] == [0xDE, 0xAD, 0xBE, 0xEF]
    ok, data = i2c.write_read(0x50, [0x10], 4)
    assert ok and data == [0xDE, 0xAD, 0xBE, 0xEF]
    kinds = [e[0] for e in tgt.log]
    assert kinds.count("start") == 3 and kinds.count("stop") == 2


def test_i2c_nack_on_wrong_address():
    lm = Loom()
    lm.devices.append(I2cTarget(sda=20, scl=21, address=0x50))
    i2c = host.I2cController(lm, 0, sda=20)
    assert not i2c.write(0x51, [0x00])


def test_i2c_clock_stretching():
    lm = Loom()
    tgt = I2cTarget(sda=20, scl=21, address=0x3C, stretch=200)
    lm.devices.append(tgt)
    i2c = host.I2cController(lm, 0, sda=20)
    t0 = lm.cycle
    assert i2c.write(0x3C, [0x00, 0x42])
    assert tgt.mem[0] == 0x42
    assert lm.cycle - t0 > 3 * 200          # the controller really waited


USB_PACKET = [0x80, 0xC3, 0xFF, 0xFF, 0x00, 0x7E, 0xFC, 0x3F, 0xA5]   # SYNC, DATA0, data with long runs of ones


def test_nrzi_bit_stuffing_transmit_matches_usb_line_coding():
    from loom.devices import usb_line_bits, usb_decode_levels
    lm = Loom()
    p = host.program("nrzi_tx")
    lm.load(p)
    lm.configure(0, p, out_base=16, autopull=True, pull_thresh=8, nrzi_out=True, stuff_n=6)
    lm.set_pins(1 << 16, 1 << 16, dirs=1 << 16)
    lm.sms[0].enabled = True
    for b in USB_PACKET:
        lm.run_until(lambda: lm.put(0, b))
    lm.run_until(lambda: not lm.sms[0].txf)
    lm.run(8 * 20)
    expected, nstuff = usb_line_bits(USB_PACKET)
    assert nstuff >= 4
    line = [(lv >> 16) & 1 for lv in lm.trace]
    first = next(i for i, v in enumerate(line) if v == 0)            # first transition (SYNC)
    sampled = [line[first + 8 * k + 4] for k in range(len(expected))]
    assert sampled == expected
    assert usb_decode_levels(sampled)[:len(USB_PACKET)] == USB_PACKET


def test_nrzi_bit_stuffing_receive():
    from loom.devices import usb_line_bits, LineSource
    levels, _ = usb_line_bits(USB_PACKET)
    lm = Loom()
    p = host.program("nrzi_rx")
    lm.load(p)
    lm.configure(0, p, in_base=17, autopush=True, push_thresh=8, nrzi_in=True, stuff_n=6)
    lm.devices.append(LineSource(17, 8, levels))
    lm.sms[0].enabled = True
    got = []
    lm.run_until(lambda: (got.extend(w >> 24 for w in iter(lambda: lm.get(0), None)) or len(got) >= len(USB_PACKET)),
                 limit=3000)
    assert got[:len(USB_PACKET)] == USB_PACKET
