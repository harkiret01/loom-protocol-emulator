#!/usr/bin/env python3
"""Mutation check: re-introduce each bug the review found, one at a time, and require that the tests
catch it. Proves the regression tests bite. Restores the RTL afterwards (also on error).
Exit 0 if every mutant is caught."""
import os
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MUTANTS = [  # (name, correct text, buggy text, tests that must catch it)
    ("counter overflow (formal)", "({1'b0, isr_cnt} + {1'b0, cnt} >= {1'b0, push_th})", "(isr_cnt + cnt >= push_th)", "full_isr"),
    ("CRC MSB-first 8-bit index", "shift_order = lsb_first ? d : (rev >> (4'd8 - n));", "shift_order = lsb_first ? d : (rev >> (4'd8 - {1'b0, n[2:0]}));", "every_shift or crc_8bit"),
    ("CRC read lags a feed by one clock", "3'd4: v = crc_q;", "3'd4: v = crc;", "latency"),
    ("IN crc lags a feed by one clock", "3'd4: in_src = crc_q;", "3'd4: in_src = crc;", "latency"),
    ("pending CRC bits use the current poly", "assign crc = p_go ? crc_feed(crc_q, p_data, p_n, crc_poly) : crc_q;", "assign crc = p_go ? crc_feed(crc_q, p_data, p_n, 32'hA001) : crc_q;", "poly_write"),
    ("restart discards instruction", "issue = tick && (delay == 5'd0) && !restart;", "issue = tick && (delay == 5'd0);", "restart"),
    ("pin write base mod 24", "rm = {m, m} << ((base >= 5'd24) ? base - 5'd24 : base);", "rm = {m, m} << base;", "bases_wrap"),
    ("pin read base mod 24", "r = {lv, lv} >> ((base >= 5'd24) ? base - 5'd24 : base);", "r = {lv, lv} >> base;", "in_base_wraps"),
    ("TX stuffing counter only when on", "n_tx_ones = (data[0] && stuff_n != 0) ? tx_ones + 1'b1 : 3'd0;", "n_tx_ones = data[0] ? tx_ones + 1'b1 : 3'd0;", "stuffing_counter"),
    ("fetch forwards host imem writes", "(imem_we && rst_n && addr[4:0] == pc_d) ? wdata[15:0]", "(1'b0) ? wdata[15:0]", "imem_write or random", "src/loom_core.v"),
    ("fetch after restart uses start_pc", "assign fetch_pc = restart ? start_pc : n_pc;", "assign fetch_pc = n_pc;", "restart or random"),
    ("fetch reloads imem[0] in reset", "(fetch[s] || !rst_n) ? fresh", "(fetch[s]) ? fresh", "reset_mid_run", "src/loom_core.v"),
    ("reset ignores a host imem write", "(imem_we && rst_n && addr[4:0] == pc_d)", "(imem_we && addr[4:0] == pc_d)", "reset_mid_run", "src/loom_core.v"),
    ("input synchronizer has two flops", "ext_s2 <= ext_s1;", "ext_s2 <= pin_ext;", "two_clocks_late", "src/loom_core.v"),
    ("own driven pins bypass the synchronizer", "assign level[p] = pin_oe[p] ? pin_out[p] : ext_s2[p];", "assign level[p] = ext_s2[p];", "same_clock", "src/loom_core.v"),
    ("LEVEL register reads the synchronized pins", "else if (addr == 8'h43) rdata = {8'd0, level};", "else if (addr == 8'h43) rdata = {8'd0, pin_ext};", "level_register", "src/loom_core.v"),
    ("RX stuffing counter only when on", "n_rx_ones = (cb && stuff_n != 0) ? rx_ones + 1'b1 : 3'd0;", "n_rx_ones = cb ? rx_ones + 1'b1 : 3'd0;", "stuffing_counter"),
]


def main():
    """Works on a temporary copy of the tracked files; the repository is never modified."""
    import tempfile
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    tmp = tempfile.mkdtemp(prefix="loom_mut_")
    for f in files:
        os.makedirs(os.path.join(tmp, os.path.dirname(f)), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, f), os.path.join(tmp, f))
    ok = True
    try:
        for name, right, wrong, k, *where in MUTANTS:
            sm = os.path.join(tmp, where[0] if where else "src/loom_sm.v")
            good = open(sm).read()
            if right not in good:
                print(f"SKIP    {name}: correct text not found (RTL changed; update this script)")
                ok = False
                continue
            open(sm, "w").write(good.replace(right, wrong, 1))
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tb", "-k", k],
                               cwd=tmp, capture_output=True, text=True)
            out = r.stdout + r.stderr
            # caught = the tests ran and failed on a mismatch, not on a build or collection error
            caught = r.returncode == 1 and "CalledProcessError" not in out and "error" not in out.splitlines()[-1].lower()
            ok &= caught
            print(f"{'CAUGHT' if caught else 'MISSED'}  {name}: {out.strip().splitlines()[-1]}")
            open(sm, "w").write(good)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
