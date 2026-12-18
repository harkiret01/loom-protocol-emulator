#!/usr/bin/env python3
"""Summarize a GDS workflow log: the numbers the decision log measures.

  gh run view <id> -R harkiret01/loom-protocol-emulator --log > run.log
  python3 scripts/gds_summary.py run.log [--paths N]

Prints, from the log's diagnostics step and flow messages:
  - setup/hold worst slack per corner, utilization, wirelength, routing DRC (metrics.csv lines)
  - the slow-corner paths printed in max.rpt/checks.rpt: start, end, slack, cell count, and the
    longest run of cascaded buffers with its summed cell delay
  - resizer repair messages (RSZ-*), whether global placement ran timing-driven, cell count
Every figure is copied from the log; nothing is estimated.
"""
import argparse
import re
import sys

PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t(?:\ufeff)?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def lines(path):
    for raw in open(path, encoding="utf-8", errors="replace"):
        yield ANSI.sub("", PREFIX.sub("", raw.rstrip("\n")))


def parse_paths(text):
    """Split OpenSTA path reports into dicts with start, end, slack and the cell rows."""
    paths, cur = [], None
    for ln in text:
        m = re.match(r"\s*Startpoint: (\S+)", ln)
        if m:
            cur = {"start": m.group(1), "end": None, "slack": None, "cells": []}
            paths.append(cur)
            continue
        if cur is None:
            continue
        m = re.match(r"\s*Endpoint: (\S+)", ln)
        if m:
            cur["end"] = m.group(1)
            continue
        m = re.match(r"\s*(-?[\d.]+)\s+slack \((VIOLATED|MET)\)", ln)
        if m:
            cur["slack"] = float(m.group(1))
            cur = None
            continue
        # output pin rows: "<fanout> <cap> <slew> <delay> <time> ^|v <inst>/<pin> (<cell>)"
        m = re.match(r"\s*\d+\s+[\d.]+\s+[\d.]+\s+([\d.]+)\s+[\d.]+\s+[v^]\s+(\S+)/\S+ \((\S+)\)", ln)
        if m and cur["end"] is not None and "data arrival" not in ln:
            cur["cells"].append((m.group(2), m.group(3), float(m.group(1))))
    return paths


def longest_buffer_run(cells):
    best, run = (0, 0.0, None, None), (0, 0.0, None)
    for inst, cell, d in cells:
        if "clkbuf_" in inst:          # clock tree, not data path
            continue
        if re.search(r"_buf_\d+$|_dlygate", cell):
            run = (run[0] + 1, run[1] + d, run[2] or inst)
            if run[0] > best[0]:
                best = (run[0], run[1], run[2], inst)
        else:
            run = (0, 0.0, None)
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--paths", type=int, default=10)
    a = ap.parse_args()
    text = list(lines(a.log))

    print("== metrics (final metrics.csv)")
    seen = set()
    for ln in text:
        m = re.match(r"(timing__\w+__ws(?:__corner:\S+?)?|route__wirelength|design__instance__utilization"
                     r"|route__drc_errors(?:__iter:\d+)?|design__instance__count),(\S+)$", ln.strip())
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            print(f"  {m.group(1)} = {m.group(2)}")

    print("== flow messages")
    pats = {"timing-driven placement": r"[Tt]iming-driven", "RSZ": r"\[(INFO|WARNING) RSZ-00(3[4-9]|65|98)\]",
            "synthesis cells": r"Number of cells:\s+\d+", "remove_buffers": r"remove_buffers|Removed \d+ buffers"}
    for name, p in pats.items():
        hits = [ln.strip() for ln in text if re.search(p, ln)]
        print(f"  {name}: {len(hits)} line(s)")
        for h in hits[:6]:
            print(f"    {h[:160]}")

    # the diagnostics step prints the slow-corner reports after a "==== ...nom_slow.../max.rpt" header
    start = next((i for i, ln in enumerate(text) if re.search(r"==== .*nom_slow\S*/max\.rpt", ln)), None)
    if start is None:
        start = next((i for i, ln in enumerate(text) if re.search(r"==== .*nom_slow\S*/checks\.rpt", ln)), None)
    if start is None:
        print("== no slow-corner report found in the log")
        return
    end = next((i for i in range(start + 1, len(text)) if re.search(r"==== .*summary\.rpt|^==== slow-corner", text[i])),
               len(text))
    paths = [p for p in parse_paths(text[start:end]) if p["slack"] is not None]
    print(f"== slow-corner paths printed: {len(paths)} (first {a.paths})")
    for p in paths[:a.paths]:
        n, d, first, last = longest_buffer_run(p["cells"])
        nbuf = sum(1 for i, c, _ in p["cells"] if re.search(r"_buf_\d+$|_dlygate", c) and "clkbuf_" not in i)
        print(f"  slack {p['slack']:+.3f}  {p['start']} -> {p['end']}")
        print(f"      cells {len(p['cells'])}, buffers {nbuf}, longest buffer run {n} ({d:.3f} ns)"
              + (f" {first} .. {last}" if n else ""))
    # the start/end list (top paths, names only)
    i = next((i for i, ln in enumerate(text) if ln.startswith("==== slow-corner path end points")), None)
    if i is not None:
        print("== start/end list (diagnostics step)")
        for ln in text[i + 1:i + 61]:
            if re.match(r"\s*(Startpoint|Endpoint)|.*slack \(", ln):
                print("  " + ln.strip())


if __name__ == "__main__":
    main()
