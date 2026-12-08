# SPDX-License-Identifier: Apache-2.0
"""Audit of the SPI host port through the chip's pins only (verification-auditor).

src/loom_hostspi.v: mode 0, MSB first, SCK at most clk/8. These tests run SCK at exactly clk/8,
with its edges at several phases relative to the system clock, and raise CS in the middle of a
byte or word. Run with: make COCOTB_TEST_MODULES=test_audit
"""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from loom import regs                       # noqa: E402
from loom.asm import assemble               # noqa: E402

CLK_NS = 16
HALF_NS = 4 * CLK_NS            # SCK = clk/8 exactly


class Host:
    def __init__(self, dut, phase_ns=0):
        self.dut, self.ui, self.phase = dut, 0b010, phase_ns
        dut.ui_in.value = self.ui
        dut.uio_in.value = 0xFF

    def _set(self, bit, v):
        self.ui = (self.ui & ~(1 << bit)) | (v << bit)
        self.dut.ui_in.value = self.ui

    async def xfer(self, data, stop_after_bits=None):
        """Mode 0 transaction; returns bytes read on MISO. stop_after_bits: raise CS early."""
        out, nbits = [], 0
        self._set(1, 0)
        await Timer(HALF_NS, "ns")
        for byte in data:
            r = 0
            for i in range(7, -1, -1):
                if stop_after_bits is not None and nbits == stop_after_bits:
                    await Timer(HALF_NS // 2, "ns")
                    self._set(1, 1)
                    await Timer(6 * HALF_NS, "ns")
                    return None
                self._set(2, (byte >> i) & 1)
                await Timer(HALF_NS, "ns")
                r = (r << 1) | ((int(self.dut.uo_out.value) >> 7) & 1)   # sample, then raise SCK
                self._set(0, 1)
                await Timer(HALF_NS, "ns")
                self._set(0, 0)
                nbits += 1
            out.append(r)
        await Timer(HALF_NS, "ns")
        self._set(1, 1)
        await Timer(4 * HALF_NS, "ns")
        return bytes(out)

    async def write(self, addr, *words):
        await self.xfer(regs.spi_write(addr, words))

    async def read(self, addr, n=1):
        return regs.spi_read_words(await self.xfer(regs.spi_read(addr, n)), n)


async def start(dut, phase_ns):
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    dut.ena.value = 1
    host = Host(dut)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    if phase_ns:
        await Timer(phase_ns, "ns")                # SCK edges at this offset from clk edges
    return host


async def echo_program(host):
    """SM0: pull a word, push its complement (so a read sees every bit position change)."""
    p = assemble("""
    .wrap_target
        pull
        mov isr, ~osr
        push
    .wrap
    """)
    for a, v in regs.load_ops(p, 0):
        await host.write(a, v)
    for a, v in regs.configure_ops(0, regs.config_for(p, 0), 0):
        await host.write(a, v)
    await host.write(regs.GO, 1)


PATTERNS = [0x8000_0001, 0x7FFF_FFFE, 0xA5A5_5A5A, 0x0123_4567]


async def roundtrip(dut, phase_ns):
    host = await start(dut, phase_ns)
    await host.write(regs.PIN_OUT, 0x5A << 8)
    level = (await host.read(regs.LEVEL))[0]
    assert (level >> 8) & 0x7F == 0x5A & 0x7F, hex(level)      # uo_out[6:0] = pins 8-14
    assert (int(dut.uo_out.value) & 0x7F) == 0x5A & 0x7F
    await echo_program(host)
    for k in range(0, len(PATTERNS), 2):
        await host.write(regs.sm_reg(0, regs.TXF), *PATTERNS[k:k + 2])
        await ClockCycles(dut.clk, 40)
        st = (await host.read(regs.sm_reg(0, regs.STATUS)))[0]
        assert (st >> 4) & 7 == 2, hex(st)
        got = await host.read(regs.sm_reg(0, regs.RXF), 2)          # burst read pops both
        assert got == [~w & 0xFFFFFFFF for w in PATTERNS[k:k + 2]], [hex(g) for g in got]
        st = (await host.read(regs.sm_reg(0, regs.STATUS)))[0]
        assert st & 0x77 == 0, hex(st)


@cocotb.test()
async def test_audit_spi_clk_div8_phase0(dut):
    await roundtrip(dut, 0)


@cocotb.test()
async def test_audit_spi_clk_div8_phase_quarter(dut):
    await roundtrip(dut, 4)


@cocotb.test()
async def test_audit_spi_clk_div8_phase_half(dut):
    await roundtrip(dut, 8)


@cocotb.test()
async def test_audit_spi_clk_div8_phase_late(dut):
    await roundtrip(dut, 13)


@cocotb.test()
async def test_audit_spi_cs_raised_mid_byte(dut):
    """CS raised in the command byte, the address byte and inside a data word: nothing is written,
    and the next transaction is decoded from its first bit."""
    host = await start(dut, 5)
    await host.write(regs.PIN_OUT, 0x11 << 8)
    full = regs.spi_write(regs.PIN_OUT, [0x7F << 8])
    for stop in (3, 7, 11, 16 + 5, 16 + 31):                 # mid command/address/data word
        await host.xfer(full, stop_after_bits=stop)
        level = (await host.read(regs.LEVEL))[0]
        assert (level >> 8) & 0x7F == 0x11, (stop, hex(level))
    # aborted write into a FIFO: no word may be pushed
    await host.xfer(regs.spi_write(regs.sm_reg(1, regs.TXF), [0xDEADBEEF]), stop_after_bits=16 + 20)
    st = (await host.read(regs.sm_reg(1, regs.STATUS)))[0]
    assert st & 7 == 0, hex(st)
    # a complete transaction right after still works
    await host.write(regs.PIN_OUT, 0x22 << 8)
    level = (await host.read(regs.LEVEL))[0]
    assert (level >> 8) & 0x7F == 0x22, hex(level)


@cocotb.test()
async def test_audit_spi_write_burst_two_words_then_third_refused(dut):
    """A 3-word burst into the 2-word TX FIFO at clk/8: two land, the third is refused."""
    host = await start(dut, 2)
    await host.write(regs.sm_reg(1, regs.TXF), 1, 2, 3)
    st = (await host.read(regs.sm_reg(1, regs.STATUS)))[0]
    assert st & 7 == 2, hex(st)
