---
name: create-content
description: Run a writing task through the craftline loop by delegating the authoring to the plainvoice plugin, so a content task goes through the same gate as code. Requires plainvoice; skips cleanly if it is not installed.
---

Craftline governs the work. It does not own the prose rules. Writing quality lives in the
**plainvoice** plugin, which holds the style contract, the authoring process and the independent
reading audit. This command is the seam: it runs a writing task through the craftline stream loop and
hands the actual authoring to plainvoice, so a content task is gated exactly like a code task.

## 0. Require plainvoice

The writing path depends on plainvoice (>= 0.1.0). Check it is installed before anything else:

```bash
claude plugin list 2>/dev/null | grep -i plainvoice || echo "plainvoice not installed"
```

If plainvoice is absent, stop and say so plainly. Craftline's content path needs plainvoice. Without
it there is no style contract or reading audit to gate on, so do not hand-roll a substitute. Point the
person at the plainvoice plugin and stop.

## 1. Frame it as a task first

A piece that will be published is work, so it gets a Task with acceptance criteria like any other. If
you are in a stream, create the task now (see `/init-stream`):

```bash
wf task <task-id> --stream <stream-id> --title "<the piece, in one line>"
wf criterion --task <task-id> --kind review --text "plainvoice reading audit passes on the final version"
wf criterion --task <task-id> --kind manual --text "every fact checked at its source, recorded in NOTES.md"
```

The review criterion is the one that matters. It is satisfied by plainvoice's independent audit, never
by the author's own read and never by the literal floor alone.

## 2. Delegate the authoring to plainvoice

Hand the piece to plainvoice's authoring command. It reads the style contract (its own default, or the
project override at `.plainvoice/voice.md`), agrees the shape, drafts against the rules and audits
before anyone reads a word:

```
/plainvoice:create <what the piece is, who reads it>
```

If the project keeps its own voice, point plainvoice at it first with `/plainvoice:locate-style`.
Craftline does not duplicate any of that process here; plainvoice is the single source of it.

## 3. Gate on the reading audit, not the floor

When plainvoice returns the finished piece, record its result as the task's evidence:

```bash
wf evidence --task <task-id> --criterion <review-criterion-id> --kind artifact \
  --ref "plainvoice audit: <verdict and the per-unit artifact path>"
```

The DONE gate for a content task keys off the **reading audit** verdict that plainvoice produces, never
off the literal prose floor. A green floor means only that a handful of mechanical defects are absent;
it reads nothing about whether the piece is any good. Treating the floor as the gate is the exact trap
`/plainvoice:audit` exists to stop. So the task is DONE only when plainvoice's reading audit passes on
the final version. That audit is an independent pass, not the author certifying their own prose.

## 4. Hand it over

Report in one line what plainvoice audited and what its last round found, with the per-unit artifact
attached. Do not call a piece clean. Say what was checked and what the check found, the same discipline
the completion-claim rule imposes on every task.
