# SPDX-License-Identifier: Apache-2.0
"""Chip-level test of Loom through its pins only: the host loads programs over the SPI host port,
one state machine sends UART on uio[0], the other receives it on uio[1] (looped back here),
and the host reads the bytes back out of the RX FIFO. Also checks SPI mode 0 against a target model."""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from loom import regs                       # noqa: E402
from loom.host import program               # noqa: E402

HALF = 5        # host SCK half period, in system clocks (SCK = clk/10)


class Pins:
    """Keeps ui_in / uio_in as plain integers so host SPI and devices can share them."""
    def __init__(self, dut):
        self.dut, self.ui, self.uio = dut, 0b010, 0xFF        # CS_n high, SCK low
        self.apply()

    def apply(self):
        self.dut.ui_in.value = self.ui
        self.dut.uio_in.value = self.uio

    def set_ui(self, bit, v):
        self.ui = (self.ui & ~(1 << bit)) | (v << bit)
        self.apply()


async def spi_xfer(dut, pins, data):
    """Host-side SPI mode 0 transaction; returns the bytes read on MISO."""
    out = []
    pins.set_ui(1, 0)
    await ClockCycles(dut.clk, HALF)
    for byte in data:
        r = 0
        for i in range(7, -1, -1):
            pins.set_ui(2, (byte >> i) & 1)
            await ClockCycles(dut.clk, HALF)
            pins.set_ui(0, 1)
            r = (r << 1) | ((int(dut.uo_out.value) >> 7) & 1)
            await ClockCycles(dut.clk, HALF)
            pins.set_ui(0, 0)
        out.append(r)
    await ClockCycles(dut.clk, HALF)
    pins.set_ui(1, 1)
    await ClockCycles(dut.clk, 4 * HALF)
    return bytes(out)


async def write(dut, pins, addr, *words):
    await spi_xfer(dut, pins, regs.spi_write(addr, words))


async def read(dut, pins, addr, n=1):
    return regs.spi_read_words(await spi_xfer(dut, pins, regs.spi_read(addr, n)), n)


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())
    dut.ena.value = 1
    pins = Pins(dut)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    return pins


async def load(dut, pins, n, name, offset, **cfg):
    prog = program(name)
    for a, v in regs.load_ops(prog, offset):
        await write(dut, pins, a, v)
    for a, v in regs.configure_ops(n, regs.config_for(prog, offset, **cfg), offset):
        await write(dut, pins, a, v)
    return prog


@cocotb.test()
async def test_registers_read_back_over_spi(dut):
    pins = await start(dut)
    await write(dut, pins, regs.sm_reg(0, regs.TXF), 0x11111111, 0x22222222, 0x33333333)
    status = (await read(dut, pins, regs.sm_reg(0, regs.STATUS)))[0]
    assert status & 7 == 2, hex(status)          # 2-word FIFO: the third write is refused
    pins.ui = 0b1010_1010 | 0b010
    pins.apply()
    level = (await read(dut, pins, regs.LEVEL))[0]
    assert level & 0xF8 == 0b1010_1000, hex(level)


@cocotb.test()
async def test_uart_loopback_through_pins(dut):
    pins = await start(dut)
    clkdiv = 4                     # 8 cycles per bit -> 32 system clocks per bit
    await load(dut, pins, 0, "uart_tx", 0, clkdiv=clkdiv, out_base=16, sideset_base=16)
    await load(dut, pins, 1, "uart_rx", 8, clkdiv=clkdiv, in_base=17, jmp_pin=17)
    await write(dut, pins, regs.PIN_OUT, 1 << 16)
    await write(dut, pins, regs.PIN_OE, 1 << 16)
    await write(dut, pins, regs.GO, 0b11)

    async def loopback():                    # wire uio[0] (TX) to uio[1] (RX)
        while True:
            await RisingEdge(dut.clk)
            tx = int(dut.uio_out.value) & 1 if int(dut.uio_oe.value) & 1 else 1
            pins.uio = (pins.uio & ~2) | (tx << 1)
            pins.apply()
    cocotb.start_soon(loopback())

    msg = b"Lo"                                   # 2-word FIFOs
    await write(dut, pins, regs.sm_reg(0, regs.TXF), *msg)
    await ClockCycles(dut.clk, 32 * 10 * (len(msg) + 1))
    status = (await read(dut, pins, regs.sm_reg(1, regs.STATUS)))[0]
    assert (status >> 4) & 7 == len(msg), hex(status)
    words = await read(dut, pins, regs.sm_reg(1, regs.RXF), len(msg))
    assert bytes(w >> 24 for w in words) == msg, [hex(w) for w in words]


@cocotb.test()
async def test_spi_controller_against_target(dut):
    pins = await start(dut)
    # SCK on uio[2] (pin 18), MOSI on uio[3] (19), MISO on uio[4] (20)
    await load(dut, pins, 0, "spi_mode0", 0, clkdiv=2, sideset_base=18, out_base=19, out_count=1, in_base=20,
               out_shift_right=False, in_shift_right=False, autopull=True, pull_thresh=8,
               autopush=True, push_thresh=8)
    await write(dut, pins, regs.PIN_OE, (1 << 18) | (1 << 19))
    await write(dut, pins, regs.GO, 1)
    reply, got = [0xA5, 0x3C], []

    async def target():
        sh_out, bit, prev, sr = reply[0], 7, 0, 0
        idx = 0
        while True:
            pins.uio = (pins.uio & ~(1 << 4)) | (((sh_out >> bit) & 1) << 4)
            pins.apply()
            await RisingEdge(dut.clk)
            sck = (int(dut.uio_out.value) >> 2) & 1
            if sck and not prev:
                sr = ((sr << 1) | ((int(dut.uio_out.value) >> 3) & 1)) & 0xFF
                if bit == 0:
                    got.append(sr)
            if prev and not sck:
                if bit == 0:
                    idx += 1
                    sh_out, bit = (reply[idx] if idx < len(reply) else 0xFF), 7
                else:
                    bit -= 1
            prev = sck
    cocotb.start_soon(target())
    await write(dut, pins, regs.sm_reg(0, regs.TXF), 0x9F << 24, 0x01 << 24)
    await ClockCycles(dut.clk, 200)
    words = await read(dut, pins, regs.sm_reg(0, regs.RXF), 2)
    assert got == [0x9F, 0x01]
    assert [w & 0xFF for w in words] == reply, [hex(w) for w in words]
