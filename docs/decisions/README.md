# Decision log

Every design or flow decision that can change behaviour, area or timing gets a record here
before the commit that carries it. A record states what we expect to happen and what result
would prove us wrong, so the outcome can be checked against the prediction instead of against
memory.

`scripts/check_decisions.py` validates this folder (it runs in `scripts/check_all.py`), and with
`--commit <rev>` checks that a commit touching a guarded path names its decisions.

## When a record is required

A commit needs a `Decision: D-NNN` trailer (one line per decision) when it touches any of:
`src/` (RTL or `src/config.json`), `loom/model.py`, `docs/ISA.md`, `info.yaml`,
`.github/workflows/gds.yaml`, `docs/ppa_budget.json`.

Test-only, doc-only and tooling commits do not, nor does the `scripts/record_ppa.py` commit when
its only change to `docs/ppa_budget.json` is a lower `best_cells`.

## File format

One file per decision, `D-NNN-short-slug.md`, numbered in order, never renumbered or deleted.

```
---
id: D-NNN
title: one line
status: proposed | accepted | verified | refuted | superseded | reverted
date: YYYY-MM-DD
commits: [abc1234]            # commits that carry it ([] while proposed)
sources: [P3, P6]             # ids from docs/research/papers.md, or [] for none
metric: what is measured, by name (e.g. timing__setup__ws__corner:nom_slow_1p08V_125C)
baseline: value and the commit or run it came from
predicted: expected value or direction, with a number
falsified_if: the observed result that would show the decision was wrong
supersedes: D-NNN             # optional
---
## Context
## Decision
## Alternatives rejected
## Outcome
## Audit
```

- **Context / Decision / Alternatives rejected** are written before the change. The change's commit
  carries the record as `proposed` (its own hash cannot be in it yet); the follow-up commit that
  records PPA sets `accepted` and adds the hash to `commits`.
- **Outcome** is filled once the measurement exists: run id or commit, the measured value copied
  from its source, and whether it met the prediction. A decision whose outcome matches
  `falsified_if` becomes `refuted`; it is then either reverted or kept with a new decision that
  says why.
- **Audit** is a dated one-line entry per audit (auditor verdict and what was checked). Only the
  decision-keeper writes it, copying the auditor's verdict.
- When several decisions ship in one GDS run, each Outcome says so: their effects cannot be
  separated, and no single decision may claim the whole change.

## Status meanings

| status | meaning |
|---|---|
| proposed | written, not yet in a commit |
| accepted | in a reviewed commit, and either the outcome is not yet measured, or the record was back-filled (its `predicted` threshold or `falsified_if` written after the measurement existed) so it can never become `verified` |
| verified | measured, prediction met, auditor agreed |
| refuted | measured, `falsified_if` met (or the prediction clearly missed) |
| superseded | replaced by a later decision (`supersedes` on the new one) |
| reverted | taken back out of the design |

A back-filled record stays `accepted` permanently even when its Outcome holds a measurement: a
prediction written after the result cannot be checked against it (D-001, D-002 and D-009 are such
records; each says so in its Outcome). It can still become `refuted` if a direction stated before
the measurement was missed (D-003).

`INDEX.md` lists every record with its status; the checker fails if the two disagree.
