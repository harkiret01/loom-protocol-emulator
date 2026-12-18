#!/usr/bin/env python3
"""Rank the nets of the synthesized design by fanout.

  fanout_report.py LIBERTY [N]

Synthesizes src/*.v with yosys (flattened, flops mapped with dfflibmap, logic mapped with abc to
the given liberty file, e.g. the IHP sg13cmos5l slow-corner library) and prints the N nets with
the most sinks, then how many nets exceed 8, 32 and 64 sinks. This is a pre-placement view: the
flow's own synthesis and repair change the numbers, so use it to find candidates, not as PPA.
"""
import collections
import glob
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT_PINS = {"Y", "X", "Q", "Q_N", "QN", "Z", "ZN"}


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    lib, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 40
    srcs = " ".join(sorted(glob.glob(os.path.join(ROOT, "src", "*.v"))))
    with tempfile.TemporaryDirectory() as tmp:
        js = os.path.join(tmp, "top.json")
        cmd = (f"read_verilog -sv {srcs}; synth -top tt_um_harkiret01_loom -flatten; "
               f"dfflibmap -liberty {lib}; abc -liberty {lib}; opt_clean -purge; write_json {js}")
        subprocess.run(["yosys", "-q", "-p", cmd], check=True)
        m = json.load(open(js))["modules"]["tt_um_harkiret01_loom"]
    names = collections.defaultdict(list)
    for name, v in m["netnames"].items():
        for i, b in enumerate(v["bits"]):
            if isinstance(b, int):
                names[b].append(f"{name}[{i}]" if len(v["bits"]) > 1 else name)
    fan, drv = collections.Counter(), {}
    for c in m["cells"].values():
        for pin, bits in c["connections"].items():
            d = c.get("port_directions", {}).get(pin, "output" if pin in OUT_PINS else "input")
            for b in bits:
                if isinstance(b, int):
                    if d == "input":
                        fan[b] += 1
                    else:
                        drv[b] = c["type"]

    def label(b):
        named = [x for x in names[b] if not x.startswith("$")]
        return sorted(named, key=len)[0] if named else names[b][0]

    print("cells", len(m["cells"]))
    for b, f in fan.most_common(n):
        print(f, drv.get(b, "PORT"), label(b))
    print("nets >64:", sum(f > 64 for f in fan.values()), " >32:", sum(f > 32 for f in fan.values()),
          " >8:", sum(f > 8 for f in fan.values()))


if __name__ == "__main__":
    main()
