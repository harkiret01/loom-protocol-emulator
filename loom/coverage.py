"""Functional coverage bins for the engine: which instruction variants have been executed,
stalled and completed. scripts/check_all.py reports the bins that no test reaches."""
JMP = ["always", "!x", "x--", "!y", "y--", "x!=y", "pin", "!osre"]
WAIT = ["gpio", "pin", "irq", "match"]
IN = {0: "pins", 1: "x", 2: "y", 3: "null", 4: "crc", 6: "isr", 7: "osr"}
OUT = {0: "pins", 1: "x", 2: "y", 3: "null", 4: "pindirs", 5: "pc", 6: "isr"}
MOV_D = {0: "pins", 1: "x", 2: "y", 3: "pindirs", 5: "pc", 6: "isr", 7: "osr"}
MOV_S = ["pins", "x", "y", "null", "crc", "status", "isr", "osr"]
SET = {0: "pins", 1: "x", 2: "y", 3: "crc", 4: "pindirs"}


def all_bins():
    b = [f"jmp.{c}" for c in JMP]
    b += [f"wait.{w}.{r}" for w in WAIT for r in ("stall", "done")]
    b += [f"in.{v}" for v in IN.values()] + ["in.autopush", "in.autopush_stall"]
    b += [f"out.{v}" for v in OUT.values()] + ["out.autopull", "out.autopull_stall"]
    b += [f"push.{m}" for m in ("block_stall", "noblock", "iffull", "ok")]
    b += [f"pull.{m}" for m in ("block_stall", "noblock", "ifempty", "ok")]
    b += [f"mov.dst.{v}" for v in MOV_D.values()] + [f"mov.src.{v}" for v in MOV_S]
    b += ["mov.op.none", "mov.op.invert", "mov.op.reverse"]
    b += ["irq.set", "irq.clear", "irq.wait_stall", "irq.wait_done"]
    b += [f"set.{v}" for v in SET.values()]
    b += ["sideset.plain", "sideset.opt", "sideset.pindirs", "crc.lsb_first", "crc.msb_first", "crc.tap_in"]
    b += ["coder.nrzi_out", "coder.nrzi_in", "coder.tx_stuff", "coder.rx_stuff"]
    return b


def bins_for(op, arg, done, c):
    out = []                     # coder.tx_stuff / coder.rx_stuff are counted by the model itself
    if op in (2, 3) and arg >> 5 == 0 and arg & 31 == 1:
        if op == 3 and c.nrzi_out:
            out.append("coder.nrzi_out")
        if op == 2 and c.nrzi_in:
            out.append("coder.nrzi_in")
    if c.sideset_bits:
        out.append("sideset.opt" if c.sideset_opt else "sideset.plain")
        if c.sideset_pindirs:
            out.append("sideset.pindirs")
    if op == 0:
        out.append(f"jmp.{JMP[arg >> 5]}")
    elif op == 1:
        out.append(f"wait.{WAIT[(arg >> 5) & 3]}.{'done' if done else 'stall'}")
    elif op == 2:
        if not done:
            out.append("in.autopush_stall")
        else:
            out.append(f"in.{IN.get(arg >> 5, 'null')}")
            if c.autopush:
                out.append("in.autopush")
            if c.crc_width and c.crc_tap == "in":
                out.append("crc.tap_in")
    elif op == 3:
        if not done:
            out.append("out.autopull_stall")
        else:
            out.append(f"out.{OUT.get(arg >> 5, 'null')}")
            if c.autopull:
                out.append("out.autopull")
            if c.crc_width and c.crc_tap == "out":
                out.append("crc.lsb_first" if c.out_shift_right else "crc.msb_first")
    elif op == 4:
        pull, cond, block = arg >> 7, (arg >> 6) & 1, (arg >> 5) & 1
        k = "pull" if pull else "push"
        if not done:
            out.append(f"{k}.block_stall")
        elif cond:
            out.append(f"{k}.{'ifempty' if pull else 'iffull'}")
        elif not block:
            out.append(f"{k}.noblock")
        out.append(f"{k}.ok")
    elif op == 5:
        out.append(f"mov.dst.{MOV_D.get(arg >> 5, 'none')}")
        out.append(f"mov.src.{MOV_S[arg & 7]}")
        out.append("mov.op." + ["none", "invert", "reverse", "none"][(arg >> 3) & 3])
    elif op == 6:
        if (arg >> 6) & 1:
            out.append("irq.clear")
        elif (arg >> 5) & 1:
            out.append("irq.wait_done" if done else "irq.wait_stall")
        else:
            out.append("irq.set")
    elif op == 7:
        out.append(f"set.{SET.get(arg >> 5, 'none')}")
    return out
