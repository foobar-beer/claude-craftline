---
name: audit-content
description: Gate a writing task on plainvoice's independent audit and record the gate output as task evidence. Requires plainvoice 2; stops cleanly if it is not installed.
---

The audit is where a writing task passes or fails the craftline gate. Craftline does not run the audit
itself. The deterministic check, the four fresh readers and the gate all live in **plainvoice**. This
command records what they found as the task's evidence, so a content task is gated on an independent read
and never on the author of the draft.

## 0. Require plainvoice 2

```bash
claude plugin list 2>/dev/null | grep -A1 -i "plainvoice@" || echo "plainvoice not installed"
```

If plainvoice is absent or below 2.0.0, stop. There is no audit to run without it.

## 1. The author runs the audit

plainvoice's audit starts only when the author types it. Ask them to run:

```
/plainvoice:audit <draft path or slug>
```

It runs `pv check`, then four fresh readers for voice, facts, requirements and a cold read. None of them
wrote the draft. pv ingests their artifacts and binds each to the draft's sha, so an audit of an older
version does not count for the current one.

## 2. Record the gate output as evidence

```bash
pv gate --draft <draft> --json --out <work dir>/gate.json; echo "exit $?"
wf evidence --task <task-id> --criterion <gate-criterion-id> --kind artifact \
  --ref "pv gate exit <code> on <draft> at sha <draft sha>, output at <path>"
```

Exit 0 is a pass. Anything else goes back for repair with `/plainvoice:rewrite <draft path or slug>`,
which audits the repaired text again. Record a pass only against the version the gate actually read.
Never run `pv waive` or `pv brief approve` yourself. Those are the author's decisions.

## 3. Then the gate

With the gate pass recorded, the content task clears the same `wf done` gate as any task. `wf done` reads
the recorded evidence and does not run the audit again. So the evidence names the gate run that really
happened and the draft version it ran on.
