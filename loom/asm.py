"""Assembler for Loom programs.

Syntax (one instruction per line, ';' or '//' starts a comment):

    .program uart_tx          ; name
    .side_set 1 [opt] [pindirs]
    .define BIT_CYCLES 8
    .wrap_target / .wrap
    label:
    out pins, 1   side 0  [7]

Returns a Program with 16-bit words, labels, wrap bounds and side-set setup.
"""
import re
from dataclasses import dataclass, field

from . import isa


class AsmError(Exception):
    pass


@dataclass
class Program:
    name: str
    words: list
    labels: dict
    sideset_bits: int = 0          # bits used for side-set values (not counting the opt bit)
    sideset_opt: bool = False
    sideset_pindirs: bool = False
    wrap_target: int = 0
    wrap: int = 0
    source: list = field(default_factory=list)

    @property
    def delay_bits(self):
        return 5 - self.sideset_bits - (1 if self.sideset_opt else 0)


def _num(tok, defines):
    tok = tok.strip()
    if tok in defines:
        return defines[tok]
    try:
        return int(tok, 0)
    except ValueError:
        raise AsmError(f"expected a number, got {tok!r}")


def assemble(text, name=None):
    lines = []
    for raw in text.splitlines():
        line = re.split(r";|//", raw, maxsplit=1)[0].strip()
        if line:
            lines.append((raw, line))
    defines, labels = {}, {}
    prog = Program(name or "program", [], labels)
    body = []
    wrap_set = False
    # pass 1: directives and labels
    for raw, line in lines:
        while True:
            m = re.match(r"^([A-Za-z_]\w*):\s*(.*)$", line)
            if not m:
                break
            labels[m.group(1)] = len(body)
            line = m.group(2).strip()
        if not line:
            continue
        if line.startswith("."):
            parts = line.split()
            d = parts[0].lower()
            if d == ".program":
                prog.name = parts[1]
            elif d == ".side_set":
                prog.sideset_bits = int(parts[1])
                flags = [p.lower() for p in parts[2:]]
                prog.sideset_opt = "opt" in flags
                prog.sideset_pindirs = "pindirs" in flags
                if prog.delay_bits < 0:
                    raise AsmError(".side_set uses more than 5 bits")
            elif d == ".define":
                defines[parts[1]] = _num(parts[2], defines)
            elif d == ".wrap_target":
                prog.wrap_target = len(body)
            elif d == ".wrap":
                prog.wrap = len(body) - 1
                wrap_set = True
            else:
                raise AsmError(f"unknown directive {d}")
            continue
        body.append((raw, line))
    if not wrap_set:
        prog.wrap = len(body) - 1
    if len(body) > isa.IMEM_WORDS:
        raise AsmError(f"{len(body)} instructions; the instruction memory holds {isa.IMEM_WORDS}")
    # pass 2: encode
    for addr, (raw, line) in enumerate(body):
        try:
            prog.words.append(_encode(line, prog, labels, defines))
        except AsmError as e:
            raise AsmError(f"line {raw.strip()!r}: {e}") from None
        prog.source.append(raw.strip())
    return prog


def _encode(line, prog, labels, defines):
    delay, side = 0, None
    m = re.search(r"\[([^\]]+)\]\s*$", line)
    if m:
        delay = _num(m.group(1), defines)
        line = line[: m.start()].strip()
    m = re.search(r"\bside\s+(\S+)\s*$", line)
    if m:
        side = _num(m.group(1), defines)
        line = line[: m.start()].strip()
    if delay >= (1 << prog.delay_bits):
        raise AsmError(f"delay {delay} needs more than {prog.delay_bits} bits")
    if side is None and prog.sideset_bits and not prog.sideset_opt:
        raise AsmError("this program needs 'side' on every instruction")
    if side is not None and not prog.sideset_bits:
        raise AsmError("'side' used without .side_set")
    field = delay
    if prog.sideset_bits:
        sv = 0 if side is None else side
        if sv >= (1 << prog.sideset_bits):
            raise AsmError(f"side value {sv} does not fit in {prog.sideset_bits} bits")
        ss = sv
        if prog.sideset_opt:
            ss |= (1 << prog.sideset_bits) if side is not None else 0
            ss_width = prog.sideset_bits + 1
        else:
            ss_width = prog.sideset_bits
        field = (ss << (5 - ss_width)) | delay
    mn, _, rest = line.partition(" ")
    mn = mn.lower()
    args = [a.strip() for a in rest.split(",")] if rest.strip() else []
    low = [a.lower() for a in args]

    def word(op, operand):
        return (op << 13) | (field << 8) | (operand & 0xFF)

    def count(tok):
        n = _num(tok, defines)
        if not 1 <= n <= 32:
            raise AsmError("bit count must be 1-32")
        return n & 31

    def lookup(table, tok, what):
        if tok not in table:
            raise AsmError(f"unknown {what} {tok!r} (expected one of {', '.join(k for k in table if k)})")
        return table[tok]

    def target(tok):
        if tok in labels:
            return labels[tok]
        return _num(tok, defines)

    if mn == "nop":
        return word(isa.OP_MOV, (isa.MOV_DST["y"] << 5) | isa.MOV_SRC["y"])
    if mn == "jmp":
        toks = rest.replace(",", " ").split()
        cond, tgt = ("", toks[0]) if len(toks) == 1 else (toks[0].lower(), toks[1])
        return word(isa.OP_JMP, (lookup(isa.JMP_COND, cond, "condition") << 5) | target(tgt))
    if mn == "wait":
        toks = rest.replace(",", " ").lower().split()
        if toks == ["match"]:
            return word(isa.OP_WAIT, isa.WAIT_SRC["match"] << 5)
        if len(toks) != 3:
            raise AsmError("expected 'wait <0|1> <gpio|pin|irq> <n>' or 'wait match'")
        pol = _num(toks[0], defines)
        src, idx = toks[1], toks[2]
        return word(isa.OP_WAIT, (pol << 7) | (lookup(isa.WAIT_SRC, src, "wait source") << 5) | _num(idx, defines))
    if mn == "in":
        return word(isa.OP_IN, (lookup(isa.IN_SRC, low[0], "source") << 5) | count(args[1]))
    if mn == "out":
        return word(isa.OP_OUT, (lookup(isa.OUT_DST, low[0], "destination") << 5) | count(args[1]))
    if mn in ("push", "pull"):
        flags = set(low)
        cond = ("iffull" if mn == "push" else "ifempty") in flags
        block = "noblock" not in flags
        return word(isa.OP_PUSHPULL, ((mn == "pull") << 7) | (cond << 6) | (block << 5))
    if mn == "mov":
        dst, src = low
        op = ""
        if src.startswith("~") or src.startswith("!"):
            op, src = "~", src[1:].strip()
        elif src.startswith("::"):
            op, src = "::", src[2:].strip()
        return word(isa.OP_MOV, (lookup(isa.MOV_DST, dst, "destination") << 5) | (isa.MOV_OP[op] << 3)
                    | lookup(isa.MOV_SRC, src, "source"))
    if mn == "irq":
        toks = rest.replace(",", " ").lower().split()
        mode, idx = ("set", toks[0]) if len(toks) == 1 else (toks[0], toks[1])
        bits = {"set": 0, "nowait": 0, "wait": 1 << 5, "clear": 1 << 6}[mode]
        return word(isa.OP_IRQ, bits | (_num(idx, defines) & 7))
    if mn == "set":
        v = _num(args[1], defines)
        if not 0 <= v < 32:
            raise AsmError("set value must be 0-31")
        return word(isa.OP_SET, (lookup(isa.SET_DST, low[0], "destination") << 5) | v)
    raise AsmError(f"unknown instruction {mn!r}")


def assemble_file(path):
    with open(path) as f:
        return assemble(f.read())


def main(argv=None):
    """python3 -m loom.asm prog.loom [--format hex|py|json]"""
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="python3 -m loom.asm", description="Assemble a Loom program")
    ap.add_argument("file")
    ap.add_argument("--format", choices=["hex", "py", "json"], default="hex")
    a = ap.parse_args(argv)
    try:
        p = assemble_file(a.file)
    except AsmError as e:
        raise SystemExit(f"{a.file}: {e}")
    info = {"name": p.name, "words": p.words, "labels": p.labels, "wrap_target": p.wrap_target, "wrap": p.wrap,
            "sideset_bits": p.sideset_bits, "sideset_opt": p.sideset_opt, "sideset_pindirs": p.sideset_pindirs}
    if a.format == "json":
        print(json.dumps(info, indent=2))
    elif a.format == "py":
        print(f"# {p.name}: assembled from {a.file}")
        words = "[" + ", ".join(f"0x{w:04x}" for w in p.words) + "]"
        rest = ", ".join(f"{k!r}: {v!r}" for k, v in info.items() if k != "words")
        print(f"{p.name.upper()} = {{'words': {words}, {rest}}}")
    else:
        for i, (w, src) in enumerate(zip(p.words, p.source)):
            print(f"{i:2d}: {w:04x}   {src}")
        print(f"; labels {p.labels}  wrap {p.wrap_target}..{p.wrap}  side-set {p.sideset_bits}"
              f"{' opt' if p.sideset_opt else ''}{' pindirs' if p.sideset_pindirs else ''}")


if __name__ == "__main__":
    main()
