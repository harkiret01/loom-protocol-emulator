"""Loom instruction encoding (16-bit words).

 15..13  opcode
 12..8   side-set + delay field (split set by the program's .side_set)
  7..0   operands
"""
OP_JMP, OP_WAIT, OP_IN, OP_OUT, OP_PUSHPULL, OP_MOV, OP_IRQ, OP_SET = range(8)

JMP_COND = {"": 0, "!x": 1, "x--": 2, "!y": 3, "y--": 4, "x!=y": 5, "pin": 6, "!osre": 7}
WAIT_SRC = {"gpio": 0, "pin": 1, "irq": 2, "match": 3}
IN_SRC = {"pins": 0, "x": 1, "y": 2, "null": 3, "crc": 4, "isr": 6, "osr": 7}
OUT_DST = {"pins": 0, "x": 1, "y": 2, "null": 3, "pindirs": 4, "pc": 5, "isr": 6}
MOV_DST = {"pins": 0, "x": 1, "y": 2, "pindirs": 3, "pc": 5, "isr": 6, "osr": 7}
MOV_SRC = {"pins": 0, "x": 1, "y": 2, "null": 3, "crc": 4, "status": 5, "isr": 6, "osr": 7}
MOV_OP = {"": 0, "~": 1, "::": 2}
SET_DST = {"pins": 0, "x": 1, "y": 2, "crc": 3, "pindirs": 4}

NUM_PINS = 24          # 0-7 ui_in (input only), 8-15 uo_out (output only), 16-23 uio (bidirectional)
IMEM_WORDS = 32
NUM_IRQ = 8
FIFO_DEPTH = 2
INPUT_ONLY = range(0, 8)
OUTPUT_ONLY = range(8, 16)
