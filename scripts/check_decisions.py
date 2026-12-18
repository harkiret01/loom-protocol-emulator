#!/usr/bin/env python3
"""Validate docs/decisions/ (format: docs/decisions/README.md).

  check_decisions.py                 validate every record and INDEX.md
  check_decisions.py --commit REV    also check that REV names its decisions when it touches a guarded path

Exit 0 when everything holds, 1 otherwise. Prints one line per problem.
"""
import argparse
import glob
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DIR = os.path.join(ROOT, "docs", "decisions")
PAPERS = os.path.join(ROOT, "docs", "research", "papers.md")
FIELDS = ["id", "title", "status", "date", "commits", "sources", "metric", "baseline", "predicted", "falsified_if"]
STATUSES = {"proposed", "accepted", "verified", "refuted", "superseded", "reverted"}
SECTIONS = ["Context", "Decision", "Alternatives rejected", "Outcome", "Audit"]
GUARDED = ("src/", "loom/model.py", "docs/ISA.md", "info.yaml", ".github/workflows/gds.yaml", "docs/ppa_budget.json")


def parse(path):
    text = open(path).read()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        return None, None, text
    meta = {}
    for line in m.group(1).splitlines():
        line = re.sub(r"\s+#.*$", "", line)
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    sections = {}
    for s in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", m.group(2), re.S | re.M):
        sections[s.group(1).strip()] = s.group(2).strip()
    return meta, sections, text


def listval(v):
    v = v.strip()
    if not (v.startswith("[") and v.endswith("]")):
        return None
    return [x.strip() for x in v[1:-1].split(",") if x.strip()]


def check_log():
    errors = []
    paper_ids = set(re.findall(r"^\|\s*(P\d+)\s*\|", open(PAPERS).read(), re.M)) if os.path.exists(PAPERS) else set()
    records, carried = {}, {}
    for path in sorted(glob.glob(os.path.join(DIR, "D-*.md"))):
        name = os.path.basename(path)
        meta, sections, _ = parse(path)
        if meta is None:
            errors.append(f"{name}: no front matter")
            continue
        for f in FIELDS:
            if not meta.get(f):
                errors.append(f"{name}: field '{f}' missing or empty")
        rid = meta.get("id", "")
        if not re.fullmatch(r"D-\d{3}", rid) or not name.startswith(rid + "-"):
            errors.append(f"{name}: id '{rid}' does not match the file name")
        if rid in records:
            errors.append(f"{name}: duplicate id {rid}")
        st = meta.get("status", "")
        if st not in STATUSES:
            errors.append(f"{name}: status '{st}' not one of {sorted(STATUSES)}")
        commits, sources = listval(meta.get("commits", "")), listval(meta.get("sources", ""))
        if commits is None or sources is None:
            errors.append(f"{name}: commits and sources must be [lists]")
            commits, sources = commits or [], sources or []
        if st != "proposed" and not commits:
            errors.append(f"{name}: status {st} needs at least one commit")
        for c in commits:
            if subprocess.run(["git", "cat-file", "-e", c + "^{commit}"], cwd=ROOT, capture_output=True).returncode:
                errors.append(f"{name}: commit {c} not in this repository")
        for p in sources:
            if p not in paper_ids:
                errors.append(f"{name}: source {p} not in docs/research/papers.md")
        for s in SECTIONS:
            if s not in sections:
                errors.append(f"{name}: section '## {s}' missing")
        for s in SECTIONS[:3]:
            if s in sections and not sections[s]:
                errors.append(f"{name}: section '## {s}' is empty")
        if st in ("verified", "refuted"):
            out = sections.get("Outcome", "")
            if not re.search(r"\b[0-9a-f]{7,40}\b|run \d+", out):
                errors.append(f"{name}: {st} but Outcome names no commit or run")
            if not sections.get("Audit"):
                errors.append(f"{name}: {st} but no Audit entry")
        if st == "superseded" and not any(
                parse(p)[0] and parse(p)[0].get("supersedes") == rid for p in glob.glob(os.path.join(DIR, "D-*.md"))):
            errors.append(f"{name}: superseded but no record says 'supersedes: {rid}'")
        records[rid] = st
        carried[rid] = commits
    index = os.path.join(DIR, "INDEX.md")
    listed = {}
    if os.path.exists(index):
        for m in re.finditer(r"^\|\s*\[?(D-\d{3})\]?[^|]*\|[^|]*\|\s*(\w+)\s*\|", open(index).read(), re.M):
            listed[m.group(1)] = m.group(2)
    else:
        errors.append("INDEX.md missing")
    for rid, st in records.items():
        if rid not in listed:
            errors.append(f"INDEX.md: {rid} not listed")
        elif listed[rid] != st:
            errors.append(f"INDEX.md: {rid} listed as {listed[rid]}, record says {st}")
    for rid in listed:
        if rid not in records:
            errors.append(f"INDEX.md: {rid} has no record")
    check_log.carried = carried
    return errors, records


def only_lowers_best_cells(rev):
    """True when REV changes nothing in docs/ppa_budget.json but lowers best_cells."""
    import json

    def load(r):
        out = subprocess.run(["git", "show", f"{r}:docs/ppa_budget.json"], cwd=ROOT, capture_output=True, text=True)
        return json.loads(out.stdout) if out.returncode == 0 else None
    old, new = load(rev + "^"), load(rev)
    if old is None or new is None or set(old) != set(new):
        return False
    changed = [k for k in new if new[k] != old[k]]
    return changed == ["best_cells"] and new["best_cells"] < old["best_cells"]


def check_commit(rev, records):
    errors = []
    full = subprocess.run(["git", "rev-parse", rev], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    files = subprocess.run(["git", "show", "--name-only", "--format=", rev], cwd=ROOT,
                           capture_output=True, text=True).stdout.split()
    msg = subprocess.run(["git", "log", "-1", "--format=%B", rev], cwd=ROOT, capture_output=True, text=True).stdout
    named = re.findall(r"^Decision:\s*(D-\d{3})\s*$", msg, re.M)
    guarded = [f for f in files if f.startswith(GUARDED)]
    if guarded == ["docs/ppa_budget.json"] and only_lowers_best_cells(rev):
        guarded = []            # scripts/record_ppa.py tightening the budget after an approved change
    if guarded and not named:
        errors.append(f"{rev}: touches {', '.join(guarded[:4])} but has no 'Decision: D-NNN' trailer")
    for rid in named:
        if rid not in records:
            errors.append(f"{rev}: names {rid}, which has no record")
        elif records[rid] in ("superseded", "reverted") and not any(
                full.startswith(c) for c in check_log.carried.get(rid, [])):
            errors.append(f"{rev}: names {rid}, which is {records[rid]}")   # unless it is the commit that did it
    return errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", default=None)
    args = ap.parse_args()
    errors, records = check_log()
    if args.commit:
        errors += check_commit(args.commit, records)
    for e in errors:
        print(e)
    print(f"{len(records)} decisions, {len(errors)} problems")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
