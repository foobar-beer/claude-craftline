---
name: audit-content
description: Gate a writing task on an independent reading audit by delegating to the plainvoice plugin, then record the verdict as task evidence. Requires plainvoice; skips cleanly if it is not installed.
---

The audit is where a writing task passes or fails the craftline gate. Craftline does not run the audit
itself; the reading audit, its levels and its calibration all live in **plainvoice**. This command runs
plainvoice's audit over the piece and records the verdict as the task's evidence, so a content task is
gated on an independent read rather than on the author's own.

## 0. Require plainvoice

```bash
claude plugin list 2>/dev/null | grep -i plainvoice || echo "plainvoice not installed"
```

If plainvoice is absent, stop. There is no reading audit to run without it. The literal floor is not an
audit. Point the person at the plainvoice plugin and stop.

## 1. Run the independent audit through plainvoice

```
/plainvoice:audit <path to the piece>
```

plainvoice spawns fresh auditors that did not write the draft, returns a per-unit artifact rather than a
verdict. It controls the run with a planted fire. That independence is the whole point. The agent that
wrote a piece cannot audit its own prose, so craftline never treats a self-read as the audit.

For a headless gate, plainvoice's audit is exit-coded and emits JSON that separates the literal floor
from the reading audit. Key the task on the **reading-audit** result, never on the floor.

## 2. Record the verdict as evidence

```bash
wf evidence --task <task-id> --criterion <review-criterion-id> --kind artifact \
  --ref "plainvoice reading audit: <pass|fail> on <final version>, artifact at <path>"
```

A fail goes back for repair. A repair is text, so re-run `/plainvoice:audit` on the repaired version
before recording a pass. Record the pass only against the final version that was actually audited.

## 3. Then the gate

With the reading-audit pass recorded against the review criterion, the content task clears the same
`wf done` gate as any task. The gate reads the recorded evidence; it does not re-run the audit. So the
evidence must name the audit that really happened and the version it ran on, not a summary of it.
