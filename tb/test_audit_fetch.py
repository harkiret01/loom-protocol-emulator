"""Audit: instruction fetch after the registered fetch was taken out (cc651ec).

loom_core reads imem[pc] combinationally again. These tests cover what the fetch register used to
have to get right, so a later change to the fetch path cannot break it silently: host writes to
instruction memory while programs run (the word being executed, the next word, the wrap target,
a jump target, start_pc), restarts, mid-run resets, wrap/wrap_target, jumps and `mov pc`/`out pc`,
with clkdiv 1..3, on both state machines. Every test compares the model and the RTL after every
clock (tb.compare.Harness); where the behaviour is a rule, it is also asserted on the model.
"""
import os
import random
import shutil

import pytest

from loom.asm import assemble
from loom.model import Loom
from tb.compare import Harness

pytestmark = pytest.mark.skipif(not shutil.which("iverilog"), reason="Icarus Verilog not installed")

W = lambda src: assemble(src).words[0]          # noqa: E731  one instruction word
FILL = W("set y, 3")                            # fills unused words: any PC holds a known instruction


def fill_all(h):
    """Every word not loaded gets FILL, so an RTL fetch never reads uninitialised memory."""
    for a in range(32):
        if a not in h._loaded:
            h.lm.imem[a] = FILL
            h._bus(a, FILL)


def load(h, prog, offset):
    h.load(prog, offset)
    h._loaded = getattr(h, "_loaded", set()) | set(range(offset, offset + len(prog.words)))


# A loop with a wrap in the middle of memory, a counted jump, a delay and a `mov pc`.
LOOP = """
    set x, 2
.wrap_target
top:
    set y, 5 [1]
    jmp x-- skip
    mov pc, y          ; y = 5: absolute word 5, in the FILL words before the program
skip:
    set pins, 1
    in x, 3
.wrap
    irq 7
"""


def two_sm_harness(n, clkdiv, other_clkdiv=2):
    """SM n runs LOOP at offset 8 (wrap 8+5 -> wrap_target 8+1); the other SM runs a short loop at
    offset 20, so both state machines fetch every clock."""
    h = Harness()
    p = assemble(LOOP)
    q = assemble("""
    .wrap_target
        set x, 9
        mov y, ~x [2]
        jmp !y 23
    .wrap
        set pins, 0
    """)
    load(h, p, 8)
    load(h, q, 20)
    fill_all(h)
    h.configure(n, p, 8, clkdiv=clkdiv, set_base=16 + n, set_count=1, autopush=True, push_thresh=6)
    h.configure(1 - n, q, 20, clkdiv=other_clkdiv, set_base=18, set_count=1)
    return h


def next_pc(sm):
    c = sm.cfg
    return c.wrap_target if sm.pc == c.wrap else (sm.pc + 1) % 32


NEW_WORDS = {
    "set": W("set x, 17"),
    "jmp": W("jmp 3"),             # out of the loop: into FILL words
    "delay": W("set pins, 0 [3]"),
    "irq": W("irq 4"),
}


@pytest.mark.parametrize("n", [0, 1])
@pytest.mark.parametrize("clkdiv", [1, 2, 3])
@pytest.mark.parametrize("where", ["pc", "next", "wrap_target", "wrap", "start_pc"])
@pytest.mark.parametrize("word", sorted(NEW_WORDS))
def test_audit_imem_write_while_running_rtl(n, clkdiv, where, word):
    """Host writes to instruction memory at a range of clock offsets while both SMs run; the target
    is the word SM n is on, the one it moves to next, or its wrap bounds or start_pc."""
    for at in range(0, 3 * clkdiv + 6):
        h = two_sm_harness(n, clkdiv)

        def host(j, lm, at=at):
            if j != at:
                return None
            sm = lm.sms[n]
            a = {"pc": sm.pc, "next": next_pc(sm), "wrap_target": sm.cfg.wrap_target,
                 "wrap": sm.cfg.wrap, "start_pc": sm.cfg.start_pc}[where]
            return ("imem", a, NEW_WORDS[word])
        h.run(14 * clkdiv + 10, host, enable=(0, 1))
        h.compare()


def test_audit_imem_write_to_executing_word_takes_effect_next_issue_model():
    """The word an SM issues in a clock is the one in memory at the start of that clock: a host
    write in the same clock is seen from the next issue on (what a combinational read of a
    clock-edge-written memory gives)."""
    for clkdiv in (1, 2, 3):
        h = Harness()
        p = assemble("jmp 0")                      # issues the same word every tick
        load(h, p, 0)
        fill_all(h)
        h.configure(0, p, clkdiv=clkdiv)
        xs = []

        def host(j, lm):
            xs.append(lm.sms[0].x)
            return ("imem", 0, W("set x, 17")) if j == 2 * clkdiv - 1 else None
        h.run(6 * clkdiv, host)
        xs.append(h.lm.sms[0].x)
        # ticks are at clocks clkdiv-1, 2*clkdiv-1, ...; the write lands in tick 2, so tick 2 still
        # runs `jmp 0` and tick 3 runs `set x, 17`
        first = xs.index(17)
        assert first == 3 * clkdiv, (clkdiv, xs)
        h.compare()


@pytest.mark.parametrize("n", [0, 1])
@pytest.mark.parametrize("clkdiv", [1, 2, 3])
@pytest.mark.parametrize("ctrl", [3, 2])
def test_audit_restart_with_imem_writes_around_it_rtl(n, clkdiv, ctrl):
    """A restart at every offset, with a host write to start_pc one clock before, in the restart
    clock or one clock after; the next issue must use the word in memory at that time."""
    for at in range(0, 2 * clkdiv + 5):
        for wr in (-1, 1, 2):
            if at + wr < 0:
                continue
            h = two_sm_harness(n, clkdiv)
            new = W("set x, 21")

            def host(j, lm, at=at, wr=wr):
                if j == at:
                    return ("ctrl", n, ctrl)
                if j == at + wr:
                    return ("imem", lm.sms[n].cfg.start_pc, new)
                if j == at + 4 and ctrl == 2:
                    return ("ctrl", n, 1)          # enable again
                return None
            h.run(12 * clkdiv + 14, host, enable=(0, 1))
            h.compare()


@pytest.mark.parametrize("n", [0, 1])
@pytest.mark.parametrize("clkdiv", [1, 2, 3])
def test_audit_restart_to_start_pc_mid_memory_rtl(n, clkdiv):
    """start_pc in the middle of memory, not 0, and not the wrap target: after a restart the SM
    runs from start_pc (ISA.md, Restart) and then follows the wrap."""
    h = Harness()
    p = assemble("""
        set x, 1
    .wrap_target
        set x, 2
        set y, 3 [2]
        jmp !x 30
    .wrap
        set pins, 1
    """)
    load(h, p, 12)
    fill_all(h)
    h.configure(n, p, 12, clkdiv=clkdiv)
    pcs = []

    def host(j, lm):
        pcs.append(lm.sms[n].pc)
        if j in (5 * clkdiv, 11 * clkdiv + 1):
            return ("ctrl", n, 3)
        return None
    h.run(20 * clkdiv, host, enable=(n,))
    assert 12 in pcs[5 * clkdiv + 2:5 * clkdiv + 3 + clkdiv], pcs
    assert set(pcs) <= {12, 13, 14, 15}, pcs
    h.compare()


@pytest.mark.parametrize("clkdiv", [1, 2, 3])
@pytest.mark.parametrize("stop", range(0, 7))
@pytest.mark.parametrize("post", [None, 0, 1])
def test_audit_reset_mid_run_both_sms_rtl(clkdiv, stop, post):
    """Reset held low for one to three clocks at several offsets while both SMs run, with a host
    write to word 0 in the last reset clock (ignored) and, right after reset, no write or a write
    to word `post`; then both SMs are re-enabled and run from PC 0. Their configuration is back at reset values, so the program at
    word 0 only uses registers (no pins)."""
    for length in (1, 3):
        h = Harness()
        p = assemble("""
            set x, 1
            set y, 2 [1]
            mov x, ~y
            jmp x-- 0
        """)
        load(h, p, 0)
        q = assemble("""
        .wrap_target
            set x, 9
            mov y, x [2]
        .wrap
        """)
        load(h, q, 20)
        fill_all(h)
        h.configure(0, p, 0, clkdiv=clkdiv)
        h.configure(1, q, 20, clkdiv=4 - clkdiv)
        a, b = W("set x, 30"), W("set y, 29")

        def host(j, lm, stop=stop, length=length):
            if stop <= j < stop + length:
                return ("reset", 0, a) if j == stop + length - 1 else ("reset",)
            if j == stop + length and post is not None:
                return ("imem", post, b)
            if j == stop + length + 1:
                return ("ctrl", 0, 1)
            if j == stop + length + 2:
                return ("ctrl", 1, 1)
            return None
        h.run(30, host, enable=(0, 1))
        assert h.lm.imem[0] == (b if post == 0 else p.words[0])   # the write in reset is ignored
        h.compare()


# ------------------------------------------------------------------ jumps, mov pc, out pc, wrap

@pytest.mark.parametrize("n", [0, 1])
@pytest.mark.parametrize("clkdiv", [1, 2, 3])
@pytest.mark.parametrize("kind", ["jmp", "mov", "out"])
def test_audit_pc_write_with_target_rewritten_rtl(n, clkdiv, kind):
    """A jump / `mov pc` / `out pc` whose target word the host rewrites in the clock the jump
    issues, the clock before and the clocks after (ISA.md: jumps take effect on the next cycle,
    so the target word fetched is the one in memory then). The jump instruction is also `wrap`."""
    jump = {"jmp": "jmp 9", "mov": "mov pc, y", "out": "out pc, 5"}[kind]
    for at in range(0, 4 * clkdiv + 4):
        h = Harness()
        p = assemble(f"""
            set y, 9
        .wrap_target
            pull noblock
            set x, 9 [1]
            {jump}
        .wrap
            irq 2
        """)
        load(h, p, 0)
        fill_all(h)
        h.lm.imem[9] = W("set x, 7")
        h._bus(9, h.lm.imem[9])
        h.configure(n, p, 0, clkdiv=clkdiv, out_shift_right=True)
        # `pull noblock` takes the FIFO word first, then copies X (9) once the FIFO is empty
        if kind == "out":
            h._bus(0, we=0)                        # a FIFO write in the restart clock is dropped
            h.put(n, 9)
        new = W("jmp 1")                           # back to the wrap target

        def host(j, lm, at=at):
            return ("imem", 9, new) if j == at else None
        h.run(16 * clkdiv + 6, host, enable=(n,))
        assert not (h.lm.irq >> 2) & 1             # the instruction after `wrap` never runs
        h.compare()


@pytest.mark.parametrize("n", [0, 1])
@pytest.mark.parametrize("clkdiv", [1, 2, 3])
def test_audit_wrap_target_rewritten_and_wrap_at_31_rtl(n, clkdiv):
    """wrap = 31 and wrap_target = 30: the PC must go 31 -> 30, never 31 -> 0, while the host
    rewrites the wrap target word at every offset."""
    for at in range(0, 3 * clkdiv + 3):
        h = Harness()
        p = assemble("""
        .wrap_target
            set x, 1 [1]
            mov y, ~x
        .wrap
        """)
        load(h, p, 30)
        fill_all(h)
        h.lm.imem[0] = W("irq 6")
        h._bus(0, h.lm.imem[0])
        h.configure(n, p, 30, clkdiv=clkdiv)

        def host(j, lm, at=at):
            return ("imem", 30, W("set x, 3 [2]")) if j == at else None
        h.run(12 * clkdiv + 6, host, enable=(n,))
        assert h.lm.irq == 0
        assert h.lm.sms[n].pc in (30, 31)
        h.compare()


# ------------------------------------------------------------------ dense random host traffic

def _random_word(rnd):
    w = rnd.getrandbits(16)
    if w >> 13 == 1 and rnd.random() < .7:          # keep most WAITs from stalling forever
        w = W("set y, 1")
    return w


@pytest.mark.parametrize("seed", range(int(os.environ.get("LOOM_AUDIT_FETCH", "40"))))
def test_audit_fetch_random_host_traffic_rtl(seed):
    """Random programs on both SMs (clkdiv 1..3, random wrap bounds and start_pc) under host
    traffic aimed at the fetch: about one clock in five writes instruction memory (mostly the
    word an SM is on or moves to next, or its start_pc / wrap target), plus restarts, enable
    toggles and FIFO traffic. (Mid-run resets are in the tests above: after a reset the
    configuration registers are at reset values, see test_audit_config_reset_values_rtl.)"""
    rnd = random.Random(1000 + seed)
    h = Harness()

    class P:
        words = [_random_word(rnd) for _ in range(32)]
        labels = {}
        wrap_target, wrap = 0, 31
        sideset_bits = sideset_opt = sideset_pindirs = 0

    load(h, P, 0)
    for n in range(2):
        sm = h.lm.configure(n, P, 0, clkdiv=rnd.choice([1, 2, 3]),
                            out_base=rnd.randrange(24), out_count=rnd.randrange(0, 6),
                            set_base=rnd.randrange(24), set_count=rnd.randrange(0, 4),
                            in_base=rnd.randrange(24), jmp_pin=rnd.randrange(24),
                            autopull=rnd.random() < .5, pull_thresh=rnd.randint(1, 32),
                            autopush=rnd.random() < .5, push_thresh=rnd.randint(1, 32))
        sm.cfg.sideset_bits = rnd.randint(0, 2)
        sm.cfg.sideset_opt = sm.cfg.sideset_bits > 0 and rnd.random() < .5
        sm.cfg.sideset_base = rnd.randrange(24)
        sm.cfg.wrap_target, sm.cfg.wrap = rnd.randrange(32), rnd.randrange(32)
        h.start_cfg(n, rnd.randrange(32))
    def host(j, lm):
        n = rnd.randrange(2)
        sm = lm.sms[n]
        r = rnd.random()
        if r < .20:
            a = rnd.choice([sm.pc, sm.pc, next_pc(sm), sm.cfg.start_pc, sm.cfg.wrap_target, rnd.randrange(32)])
            return ("imem", a, _random_word(rnd))
        if r < .24 and not any(s.restart_pending for s in lm.sms):
            return ("ctrl", n, rnd.choice([3, 3, 2, 1, 0]))
        if r < .30 and not sm.enabled:
            return ("ctrl", n, 1)
        if r < .40 and len(sm.txf) < 2:
            return ("put", n, rnd.getrandbits(32))
        if r < .50 and sm.rxf and not sm.restart_pending:
            return ("get", n)
        return None

    h.run(1200, host, enable=(0, 1))
    h.compare()


# ------------------------------------------------------------------ configuration after reset

@pytest.mark.parametrize("when", ["power_on", "mid_run_reset"])
def test_audit_config_reset_values_rtl(when):
    """A state machine enabled after a reset without its configuration being written again runs
    with the configuration registers' reset values (docs/ISA.md, "Reset values"). The model
    (reset_config(), used by Loom() and Loom.hw_reset) and the RTL (loom_core reset: PINCTRL = 0,
    EXECCTRL = 0x7C00) must agree on them. Until 4e3c212 the model used SMConfig()'s defaults and
    differed on the pin mapping (set_base/set_count, out_base/out_count, in_base, sideset_base,
    jmp_pin); this test found it."""
    h = Harness()
    p = assemble("""
        set pins, 1
        mov pins, ~null
        jmp pin 0
        set x, 5
    """)
    load(h, p, 0)
    fill_all(h)
    if when == "power_on":                         # nothing configured: enable straight away
        h.run(8, None, enable=(0,))
    else:
        h.configure(0, p, 0, set_base=8, set_count=1, out_base=9, out_count=1, jmp_pin=8)

        def host(j, lm):
            if j == 3:
                return ("reset",)
            if j == 5:
                return ("ctrl", 0, 1)              # enable again, configuration not rewritten
            return None
        h.run(14, host)
    h.compare()
