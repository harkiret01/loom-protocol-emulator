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


# ------------------------------------------------------------------ input synchronizer at the pins
# docs/ISA.md "Input synchronization": an outside level is seen two clocks after the edge that first
# samples it; a uio pad carries the chip's own drive. Checked through the chip's pins only.

from cocotb.triggers import FallingEdge, RisingEdge      # noqa: E402

from loom.asm import assemble as _assemble               # noqa: E402


async def _load(host, src, **cfg):
    p = _assemble(src)
    for a, v in regs.load_ops(p, 0):
        await host.write(a, v)
    for a, v in regs.configure_ops(0, regs.config_for(p, 0, **cfg), 0):
        await host.write(a, v)
    return p


async def _edges_until(dut, pred, limit=40):
    """Rising clock edges until pred() holds just after an edge."""
    for k in range(1, limit + 1):
        await RisingEdge(dut.clk)
        await Timer(1, "ns")
        if pred():
            return k
    return None


async def _latency(dut, src, pad, **cfg):
    """Program waits on an outside level, then raises uo_out[0]. The pad changes just after a falling
    clock edge; returns the rising edges until uo_out[0] is high."""
    host = await start(dut, 0)
    if pad == "ui3":
        host._set(3, 1)
    else:
        dut.uio_in.value = 0xFF
    await _load(host, src, set_base=8, set_count=1, **cfg)
    await host.write(regs.GO, 1)
    await ClockCycles(dut.clk, 20)
    assert int(dut.uo_out.value) & 1 == 0
    await FallingEdge(dut.clk)
    if pad == "ui3":
        host._set(3, 0)
    else:
        dut.uio_in.value = 0xFF & ~(1 << 2)
    return await _edges_until(dut, lambda: int(dut.uo_out.value) & 1)


@cocotb.test()
async def test_audit_sync_latency_ui_in_wait_gpio(dut):
    """ui_in[3] falls: s1 at edge 1, s2 at edge 2, `wait` completes at 3, `set pins` lands at 4."""
    k = await _latency(dut, "wait 0 gpio 3\nset pins, 1\nirq wait 0", "ui3")
    assert k == 4, k


@cocotb.test()
async def test_audit_sync_latency_uio_wait_pin(dut):
    """uio_in[2] (pin 18) falls; same latency through the uio pad."""
    k = await _latency(dut, "wait 0 pin 0\nset pins, 1\nirq wait 0", "uio2", in_base=18)
    assert k == 4, k


@cocotb.test()
async def test_audit_sync_latency_uio_jmp_pin(dut):
    """uio_in[2] (pin 18) falls while `jmp pin` loops on it."""
    k = await _latency(dut, "top:\njmp pin top\nset pins, 1\nirq wait 0", "uio2", jmp_pin=18)
    assert k == 4, k


@cocotb.test()
async def test_audit_uio_pad_carries_own_drive(dut):
    """Open-drain release through the real pads: a pad model drives uio_in from uio_out where uio_oe
    is set (pull-up elsewhere). After `set pindirs, 0` the program reads 0, 0 (own drive in the
    synchronizer), then 1; the host reads the samples from the RX FIFO."""
    host = await start(dut, 0)
    stop = []

    async def pad():
        while not stop:
            await FallingEdge(dut.clk)
            oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
            dut.uio_in.value = (out & oe) | (0xFF & ~oe)
    cocotb.start_soon(pad())
    await _load(host, """
        set pindirs, 1 [7]
        set pindirs, 0
        in pins, 1
        in pins, 1
        in pins, 1
        push
        irq wait 0
    """, set_base=16, set_count=1, in_base=16, in_shift_right=False)
    await host.write(regs.PIN_OUT, 0)
    await host.write(regs.GO, 1)
    await ClockCycles(dut.clk, 40)
    got = (await host.read(regs.sm_reg(0, regs.RXF)))[0]
    stop.append(1)
    assert got == 0b001, bin(got)


@cocotb.test()
async def test_audit_reset_pulse_mid_run_then_host_works(dut):
    """rst_n low for one clock while a program toggles uio pins: pins released, outputs at 0, and the
    host port works on the next transaction (LEVEL shows the outside levels again)."""
    host = await start(dut, 3)
    await _load(host, """
    .wrap_target
        set pins, 0b11
        set pins, 0b00
    .wrap
    """, set_base=16, set_count=2)
    await host.write(regs.PIN_OE, 0b11 << 16)
    await host.write(regs.GO, 1)
    await ClockCycles(dut.clk, 13)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    dut.rst_n.value = 1
    assert int(dut.uio_oe.value) == 0 and int(dut.uio_out.value) == 0
    assert int(dut.uo_out.value) & 0x7F == 0
    dut.uio_in.value = 0x5A
    host._set(3, 1)
    await ClockCycles(dut.clk, 8)
    level = (await host.read(regs.LEVEL))[0]
    assert (level >> 16) & 0xFF == 0x5A and (level >> 3) & 1 == 1, hex(level)
    await ClockCycles(dut.clk, 20)
    assert int(dut.uio_oe.value) == 0                      # the SM stays disabled after reset


@cocotb.test()
async def test_audit_run_start_own_drive_at_the_pins(dut):
    """The host drives uio[0] low (PIN_OUT 0, PIN_OE bit 16) long before GO; the program releases it
    in its first instruction and samples it three times. Through the real pads (uio_in follows
    uio_out where uio_oe is set, pull-up elsewhere) the chip reads 0, 0, 1: the synchronizer holds
    the own drive for two clocks (tb/test_audit_sync.py::test_audit_run_start_released_pin_reads_own_drive_rtl
    expects the same from the model)."""
    host = await start(dut, 0)
    stop = []

    async def pad():
        while not stop:
            await FallingEdge(dut.clk)
            oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
            dut.uio_in.value = (out & oe) | (0xFF & ~oe)
    cocotb.start_soon(pad())
    await _load(host, """
        set pindirs, 0
        in pins, 1
        in pins, 1
        in pins, 1
        push
        irq wait 0
    """, set_base=16, set_count=1, in_base=16, in_shift_right=False)
    await host.write(regs.PIN_OUT, 0)
    await host.write(regs.PIN_OE, 1 << 16)
    await host.write(regs.GO, 1)
    await ClockCycles(dut.clk, 40)
    got = (await host.read(regs.sm_reg(0, regs.RXF)))[0]
    stop.append(1)
    assert got == 0b001, bin(got)


@cocotb.test()
async def test_audit_imem_rewrite_while_running_at_the_pins(dut):
    """Instruction fetch through the pins only (combinational imem read since cc651ec): SM1 runs a
    two-word wrap loop at words 10-11 (start_pc 10, clkdiv 3) that holds uo_out[1] high. Over SPI
    the host rewrites the words it is executing, then the wrap instruction into a jump, then a word
    of the jump's target loop, and restarts the SM to start_pc after rewriting it; each change
    shows at the pins or in the IRQ register while the SM keeps running."""
    host = await start(dut, 0)
    W = lambda s: _assemble(s).words[0]                  # noqa: E731
    p = _assemble("""
    .wrap_target
        set pins, 1
        set pins, 1
    .wrap
    """)
    for a, v in regs.load_ops(p, 10):
        await host.write(a, v)
    await host.write(20, W("set y, 1"))
    await host.write(21, W("jmp 20"))
    c = regs.config_for(p, 10, clkdiv=3, set_base=9, set_count=1)
    for a, v in regs.configure_ops(1, c, 10):
        await host.write(a, v)
    await host.write(regs.GO, 0b10)

    async def pin_samples(n=24):
        out = []
        for _ in range(n):
            await RisingEdge(dut.clk)
            await Timer(1, "ns")
            out.append((int(dut.uo_out.value) >> 1) & 1)
        return out

    await ClockCycles(dut.clk, 30)
    assert set(await pin_samples()) == {1}
    # the word being executed and the next one: the loop now drives 0
    await host.write(10, W("set pins, 0"))
    await host.write(11, W("set pins, 0"))
    await ClockCycles(dut.clk, 10)
    assert set(await pin_samples()) == {0}
    # the wrap instruction becomes a jump to 20; the target loop drives nothing, so rewrite it too
    await host.write(11, W("jmp 20"))
    await host.write(20, W("set pins, 1"))
    await ClockCycles(dut.clk, 10)
    assert set(await pin_samples()) == {1}
    # restart to start_pc after rewriting it: it runs `irq 3` once, then jumps back into the loop
    await host.write(regs.IRQ, 0xFF)
    assert (await host.read(regs.IRQ))[0] == 0
    await host.write(10, W("irq 3"))
    await host.write(regs.sm_reg(1, regs.CTRL), 3)
    await ClockCycles(dut.clk, 20)
    assert (await host.read(regs.IRQ))[0] == 1 << 3
    assert set(await pin_samples()) == {1}
    # the word of the running loop again
    await host.write(20, W("set pins, 0"))
    await ClockCycles(dut.clk, 10)
    assert set(await pin_samples()) == {0}


@cocotb.test()
async def test_audit_reset_values_unconfigured_sm_at_the_pins(dut):
    """docs/ISA.md "Reset values": after a mid-run rst_n pulse, SM0 is started with GO and no
    configuration write. Its pin writes drive nothing (all counts 0), `in pins, 32` reads from
    pin 0 (in_base 0), and the wrap is at 31. Through the pins: uo_out[6:0] and uio_oe stay 0, the
    host reads the IRQ the program set and the pin word it pushed."""
    host = await start(dut, 0)
    W = lambda s: _assemble(s).words[0]                  # noqa: E731
    await _load(host, """
    .wrap_target
        set pins, 1
        set pins, 0
    .wrap
    """, set_base=8, set_count=1)
    await host.write(regs.GO, 1)
    await ClockCycles(dut.clk, 20)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    dut.rst_n.value = 1
    prog = ["set pins, 31", "set pindirs, 31", "mov pins, ~null", "mov pindirs, ~null",
            "in pins, 32", "push", "irq 3"] + ["nop"] * 24 + ["irq wait 0"]
    for a, s in enumerate(prog):
        await host.write(a, W(s))
    dut.uio_in.value = 0x5A
    host._set(3, 1); host._set(4, 0); host._set(5, 1); host._set(6, 1); host._set(7, 0)
    await ClockCycles(dut.clk, 4)
    await host.write(regs.GO, 1)
    seen_out, seen_oe = 0, 0
    for _ in range(60):
        await RisingEdge(dut.clk)
        seen_out |= int(dut.uo_out.value) & 0x7F
        seen_oe |= int(dut.uio_oe.value)
    assert seen_out == 0 and seen_oe == 0, (seen_out, seen_oe)
    assert (await host.read(regs.IRQ))[0] == 1 << 3 | 1   # irq 3, then `irq wait 0` at word 31
    got = (await host.read(regs.sm_reg(0, regs.RXF)))[0]
    assert (got >> 16) & 0xFF == 0x5A, hex(got)            # uio pins 16-23 (not driven)
    assert (got >> 3) & 0x1F == 0b01101, hex(got)          # ui_in[7:3] = 0,1,1,0,1
    assert (got >> 8) & 0x7F == 0, hex(got)                # uo_out latches 0
