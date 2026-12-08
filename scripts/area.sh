#!/bin/sh
# Area with the IHP sg13g2 standard cells (typical corner), close to what the Tiny Tapeout flow maps to.
# Usage: scripts/area.sh /path/to/sg13g2_stdcell_typ_1p20V_25C.lib
LIB=${1:-/tmp/ihp_typ.lib}
cd "$(dirname "$0")/.."
yosys -q -p "read_verilog -sv src/project.v src/loom_hostspi.v src/loom_core.v src/loom_sm.v src/loom_fifo.v; \
  synth -top tt_um_harkiret01_loom -flatten; dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean; \
  tee -o /tmp/area_stat.txt stat -liberty $LIB" >/dev/null
grep -E "Chip area|Number of cells" /tmp/area_stat.txt | tail -2
