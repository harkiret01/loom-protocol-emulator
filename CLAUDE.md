# Working on Loom

Loom is a Tiny Tapeout entry (IHP 130 nm, 8x4 tiles, 60 MHz) for Jane Street's protocol emulator competition.

## Workflow for every change
1. **loom-builder** makes the change (spec → model → RTL → tests) and runs `python3 scripts/check_all.py`.
2. **verification-auditor** (for any change to `src/` or `loom/model.py`) tries to break it with new tests.
3. **loom-reviewer** and **ppa-watchdog** review the commit independently. Both must return APPROVE (format: `docs/review_format.md`).
4. Only then: `scripts/record_ppa.py` and push. The GDS workflow on GitHub gives the real area and timing; ppa-watchdog reads it.
5. New protocols go through **protocol-author**; **submission-checker** runs before every milestone and before submitting.

## Rules
- `docs/ISA.md` defines the behaviour; `loom/model.py` executes it; the RTL must match the model every cycle (`tb/compare.py`).
- Never weaken a test, the comparison, the coverage bins or the PPA budget to get a pass.
- Area never grows silently: the commit message states the cell count before and after.
- No mention of AI tools in commits, docs or code.
- The role files in `.claude/agents/` and this file change only when the project owner asks; a builder never edits the instructions of the agents that review it.
