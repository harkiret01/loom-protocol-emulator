#!/usr/bin/env python3
"""Record a passing gate report in docs/ppa_history.json and lower best_cells when it improved.
Only run after the reviewer and the PPA watchdog both returned APPROVE for this commit."""
import json
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
rep = json.load(open(sys.argv[1]))
if rep["verdict"] != "pass" or rep.get("worktree_dirty"):
    sys.exit("refusing: the report must be a passing gate run on a clean, committed tree")
hist_p, bud_p = os.path.join(ROOT, "docs/ppa_history.json"), os.path.join(ROOT, "docs/ppa_budget.json")
hist = json.load(open(hist_p)) if os.path.exists(hist_p) else []
size = rep["checks"]["size"]
entry = {"commit": rep["git_commit"], "rtl_sha256": rep["rtl_sha256"], "cells": size["cells"], "flops": size["flops"],
         "coverage": f'{rep["checks"]["coverage"]["hit"]}/{rep["checks"]["coverage"]["total"]}',
         "note": sys.argv[2] if len(sys.argv) > 2 else ""}
gds = rep.get("gds")
if gds:
    entry["gds"] = gds
hist.append(entry)
json.dump(hist, open(hist_p, "w"), indent=2)
bud = json.load(open(bud_p))
if size["cells"] < bud["best_cells"]:
    bud["best_cells"] = size["cells"]
    json.dump(bud, open(bud_p, "w"), indent=2)
print(json.dumps(entry, indent=2))
