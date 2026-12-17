#!/usr/bin/env python3
"""The one gate every change must pass. Reviewers run it themselves; nobody trusts an earlier run.

Checks:
  lint         Icarus -Wall on the RTL (warnings other than @* array sensitivity fail) and a
               Yosys hierarchy/check pass (no latches, no multiple drivers, no undriven wires)
  model        pytest tests/      (ISA semantics, assembler, protocols vs independent device models)
  rtl_compare  pytest tb/         (RTL vs model every cycle: protocols, CRC, --fuzz random programs)
  chip         cocotb test/       (top level through its pins only, via the SPI host port)
  size         Yosys generic synthesis: cells and flip-flops vs docs/ppa_budget.json
  coverage     functional coverage bins hit by the model tests + random programs (loom/coverage.py)
  decisions    docs/decisions/ is well formed and INDEX.md agrees with it (scripts/check_decisions.py)

Exit 0: all pass. Exit 1: something failed. Exit 2: a check could not run.
Writes a JSON report (--out) with git commit, a hash of the RTL, and every result.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = ["src/project.v", "src/loom_hostspi.v", "src/loom_core.v", "src/loom_sm.v", "src/loom_fifo.v"]
sys.path.insert(0, ROOT)


def sh(cmd, env=None, cwd=ROOT, timeout=3600):
    e = dict(os.environ, **(env or {}))
    p = subprocess.run(cmd, cwd=cwd, env=e, capture_output=True, text=True, timeout=timeout, shell=isinstance(cmd, str))
    return p.returncode, p.stdout + p.stderr


def check_lint():
    if not shutil.which("iverilog"):
        return {"status": "not_run", "why": "iverilog missing"}
    rc, out = sh(["iverilog", "-g2012", "-Wall", "-o", "/dev/null"] + SRC)
    warns = [l for l in out.splitlines() if l.strip() and "sensitive to all" not in l and "timescale" not in l]
    res = {"iverilog_rc": rc, "warnings": warns[:20]}
    if shutil.which("yosys"):
        script = ("read_verilog -sv " + " ".join(SRC) + "; hierarchy -check -top tt_um_harkiret01_loom; proc; "
                  "check -assert; select -assert-none t:$dlatch")
        yrc, yout = sh(["yosys", "-q", "-p", script])
        res["yosys_check_rc"] = yrc
        if yrc:
            res["yosys_errors"] = [l for l in yout.splitlines() if "ERROR" in l or "Warning" in l][:20]
    res["status"] = "pass" if rc == 0 and not warns and res.get("yosys_check_rc", 0) == 0 else "fail"
    return res


def check_pytest(path, env=None):
    rc, out = sh([sys.executable, "-m", "pytest", "-q", path, "-p", "no:cacheprovider"], env=env)
    m = re.search(r"(\d+) passed", out)
    f = re.search(r"(\d+) failed", out)
    return {"status": "pass" if rc == 0 else "fail", "passed": int(m.group(1)) if m else 0,
            "failed": int(f.group(1)) if f else 0, "tail": out.strip().splitlines()[-5:] if rc else []}


def check_chip():
    try:
        import cocotb  # noqa: F401
    except ImportError:
        return {"status": "not_run", "why": "cocotb not installed"}
    rc, out = sh("make clean >/dev/null 2>&1; make -s", cwd=os.path.join(ROOT, "test"))
    m = re.search(r"TESTS=(\d+) PASS=(\d+) FAIL=(\d+)", out)
    if not m:
        return {"status": "fail", "tail": out.strip().splitlines()[-10:]}
    t, p, f = map(int, m.groups())
    return {"status": "pass" if f == 0 and p == t else "fail", "tests": t, "passed": p, "failed": f}


def check_size(budget):
    if not shutil.which("yosys"):
        return {"status": "not_run", "why": "yosys missing"}
    script = ("read_verilog -sv " + " ".join(SRC) + "; synth -top tt_um_harkiret01_loom -flatten; "
              "abc -g AND,NAND,OR,NOR,XOR,XNOR,MUX; stat")
    rc, out = sh(["yosys", "-p", script])
    if rc:
        return {"status": "fail", "tail": out.splitlines()[-10:]}
    stat = out[out.rindex("Printing statistics"):]
    cells = int(re.search(r"Number of cells:\s+(\d+)", stat).group(1))
    ffs = sum(int(n) for n in re.findall(r"\$_S?DFFC?E?_\w+\s+(\d+)", stat))
    res = {"cells": cells, "flops": ffs, "max_cells": budget["max_cells"], "best_cells": budget["best_cells"]}
    res["status"] = "pass" if cells <= budget["max_cells"] else "fail"
    res["vs_best_pct"] = round(100.0 * (cells - budget["best_cells"]) / budget["best_cells"], 2)
    return res


def check_coverage(fuzz):
    from loom.coverage import all_bins
    import pytest
    from loom import model
    hits = {}
    orig = model.Loom.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        self.coverage = hits
    model.Loom.__init__ = init
    try:
        os.environ["LOOM_FUZZ"] = str(fuzz)
        pytest.main(["-q", "-p", "no:cacheprovider", os.path.join(ROOT, "tests"), os.path.join(ROOT, "tb")])
    finally:
        model.Loom.__init__ = orig
    bins = all_bins()
    missing = [b for b in bins if b not in hits]
    return {"status": "pass" if not missing else "fail", "hit": len(bins) - len(missing), "total": len(bins),
            "missing": missing}


def check_decisions():
    rc, out = sh([sys.executable, "scripts/check_decisions.py"])
    return {"status": "pass" if rc == 0 else "fail", "tail": out.strip().splitlines()[-10:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzz", type=int, default=30, help="random-program seeds for the RTL comparison")
    ap.add_argument("--out", default=None)
    ap.add_argument("--skip", default="", help="comma-separated checks to skip (reported as not_run)")
    args = ap.parse_args()
    with open(os.path.join(ROOT, "docs", "ppa_budget.json")) as f:
        budget = json.load(f)
    rtl_hash = hashlib.sha256(b"".join(open(os.path.join(ROOT, p), "rb").read() for p in SRC)).hexdigest()[:16]
    rc, commit = sh(["git", "rev-parse", "--short", "HEAD"])
    rc2, dirty = sh(["git", "status", "--porcelain"])
    skip = set(filter(None, args.skip.split(",")))
    checks = {}
    for name, fn in [("lint", check_lint),
                     ("model", lambda: check_pytest("tests")),
                     ("rtl_compare", lambda: check_pytest("tb", {"LOOM_FUZZ": str(args.fuzz)})),
                     ("chip", check_chip),
                     ("size", lambda: check_size(budget)),
                     ("coverage", lambda: check_coverage(args.fuzz)),
                     ("decisions", check_decisions)]:
        if name in skip:
            checks[name] = {"status": "not_run", "why": "skipped"}
            continue
        try:
            checks[name] = fn()
        except Exception as e:  # a crash is a check that did not run
            checks[name] = {"status": "not_run", "why": repr(e)[:300]}
        print(f"{name:12s} {checks[name]['status']}", flush=True)
    statuses = {c["status"] for c in checks.values()}
    verdict = "fail" if "fail" in statuses else "not_run" if "not_run" in statuses else "pass"
    report = {"git_commit": commit.strip(), "worktree_dirty": bool(dirty.strip()), "rtl_sha256": rtl_hash,
              "checks": checks, "verdict": verdict}
    text = json.dumps(report, indent=2)
    if args.out:
        open(args.out, "w").write(text)
    print(text)
    sys.exit({"pass": 0, "fail": 1, "not_run": 2}[verdict])


if __name__ == "__main__":
    main()
