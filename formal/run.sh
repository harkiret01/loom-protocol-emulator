#!/bin/sh
# Bounded model check of the state-machine properties in src/loom_sm.v (FORMAL block).
# Every input (instruction word, pins, IRQs, host FIFO traffic, configuration) is free.
# Needs yosys, yosys-smtbmc and z3.
set -e
cd "$(dirname "$0")/.."
DEPTH=${DEPTH:-24}
mkdir -p formal/out
yosys -q -p "read_verilog -formal -sv src/loom_fifo.v src/loom_sm.v formal/fv_sm.v; prep -top fv_sm; \
             async2sync; dffunmap; write_smt2 -wires formal/out/fv_sm.smt2"
yosys-smtbmc -s z3 --presat -t "$DEPTH" --dump-vcd formal/out/trace.vcd formal/out/fv_sm.smt2
