# Review verdict format

Every reviewing agent replies with exactly one JSON object and nothing else:

```json
{
  "agent": "loom-reviewer | ppa-watchdog | verification-auditor | submission-checker | decision-auditor | research-reviewer",
  "verdict": "APPROVE | REJECT",
  "git_commit": "<from scripts/check_all.py>",
  "rtl_sha256": "<from scripts/check_all.py>",
  "gate": {"lint": "pass|fail|not_run", "model": "...", "rtl_compare": "...", "chip": "...", "size": "...", "coverage": "...", "decisions": "..."},
  "findings": [
    {"severity": "blocker | major | minor", "where": "file:line or check name", "what": "what is wrong, observed fact"}
  ],
  "metrics": {"cells": 0, "flops": 0, "best_cells": 0, "vs_best_pct": 0.0, "coverage": "hit/total", "decisions": {"D-NNN": "status"}}
}
```

Rules:
- `APPROVE` only if the gate verdict is `pass` **and** there is no blocker or major finding.
  Exception: research-reviewer runs only the `decisions` check (the rest are `not_run`); it
  approves when that check passes and there is no blocker or major finding.
- A check that could not run is a `REJECT` with that check `not_run`; never assume it would pass.
- Findings state facts (what failed, where, measured numbers). Reviewers do not write fixes.
