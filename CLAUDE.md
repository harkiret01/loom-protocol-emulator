# Working on Loom

Loom is a Tiny Tapeout entry (IHP 130 nm, 8x4 tiles, 60 MHz) for Jane Street's protocol emulator competition.

## Workflow for every change
0. **decision-keeper** writes the decision record first (`docs/decisions/`, status `proposed`): baseline, predicted result, and what would prove it wrong. Any change to `src/`, `src/config.json`, `loom/model.py`, `docs/ISA.md`, `info.yaml`, the GDS workflow or the PPA budget needs one; the commit carries a `Decision: D-NNN` trailer.
1. **loom-builder** makes the change (spec → model → RTL → tests) and runs `python3 scripts/check_all.py`.
2. **verification-auditor** (for any change to `src/` or `loom/model.py`) tries to break it with new tests.
3. **loom-reviewer** and **ppa-watchdog** review the commit independently. **research-reviewer** reviews any decision that cites a paper; **decision-auditor** checks the log against the commit. All must return APPROVE (format: `docs/review_format.md`).
4. Only then: `scripts/record_ppa.py` and push. The GDS workflow on GitHub gives the real area and timing; ppa-watchdog reads it.
5. When the GDS run finishes, **decision-keeper** fills in each decision's outcome from the run and **decision-auditor** re-measures it; only then can a decision be `verified`. A missed prediction is recorded as `refuted`, never reworded.
6. New protocols go through **protocol-author**; **submission-checker** runs before every milestone and before submitting.

## Rules
- `docs/ISA.md` defines the behaviour; `loom/model.py` executes it; the RTL must match the model every cycle (`tb/compare.py`).
- Never weaken a test, the comparison, the coverage bins or the PPA budget to get a pass.
- Area never grows silently: the commit message states the cell count before and after.
- Decisions are never deleted or renumbered, and an audited outcome is never edited (add a dated correction instead).
- No mention of AI tools in commits, docs or code.
- The role files in `.claude/agents/` and this file change only when the project owner asks; a builder never edits the instructions of the agents that review it.
