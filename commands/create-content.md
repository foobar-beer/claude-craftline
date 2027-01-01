---
name: create-content
description: Run a writing task through the craftline loop with the plainvoice plugin doing the brief, the writing and the audit, so a content task goes through the same gate as code. Requires plainvoice 2; stops cleanly if it is not installed.
---

Craftline governs the work. It does not own the prose. Writing lives in the **plainvoice** plugin, which
holds the author's voice, the brief, the writer and the independent readers. This command is the seam. It
frames a piece as a task and keys the task on what plainvoice's gate says.

## 0. Require plainvoice 2

```bash
claude plugin list 2>/dev/null | grep -A1 -i "plainvoice@" || echo "plainvoice not installed"
pv voice path
```

If plainvoice is absent or its version is below 2.0.0, stop and say so plainly. Without it there is no
voice, no brief and no readers to gate on, so do not hand-roll a substitute. If `pv voice show` reports no
voice, the author runs `/plainvoice:calibrate` first.

## 1. Frame it as a task first

A piece that will be published is work, so it gets a task with acceptance criteria like any other. In a
stream, create the task now (see `/craftline:init-stream`):

```bash
wf task <task-id> --stream <stream-id> --title "<the piece, in one line>"
wf criterion --task <task-id> --kind artifact --text "pv gate passes on the final draft"
wf criterion --task <task-id> --kind manual --text "the author read the final draft and accepted it"
```

The gate criterion is satisfied by `pv gate`, which is computed from the files on disk. The author's own
read is the acceptance. Neither is satisfied by the writer's opinion of its draft.

## 2. The author runs the plainvoice skills

plainvoice's writing skills start only when the author types them. Ask the author to run them in this
order and wait for each:

```
/plainvoice:brief <slug or topic>
/plainvoice:write <slug>
```

The brief is the author's decision. Never run `pv brief approve` or `pv waive` yourself. They record
words only the author can give. `/plainvoice:write` writes the draft, audits it with fresh readers, runs
its repair rounds and prints the gate output. `/plainvoice:rewrite <slug>` repairs again after the author
has answered its questions.

## 3. Gate on pv gate

Record the gate output as the task's evidence, taken from a file and not from memory:

```bash
pv gate --draft <draft> --json --out <work dir>/gate.json; echo "exit $?"
wf evidence --task <task-id> --criterion <gate-criterion-id> --kind artifact \
  --ref "pv gate exit <code> on <draft> at sha <draft sha>, output at <path>"
```

Exit 0 means every condition holds. Any other exit is not a pass, whatever the draft looks like. A FAIL
line names what it needs. Some of those are the author's alone, such as an approval, a waiver or an asset
to capture. Report them as questions. Do not work around them.

## 4. Hand it over

Give the author the draft path and the gate output, then wait for their read. When they reject or rewrite
a line, run `/plainvoice:teach` in the same turn, before anything else. Do not call a piece clean. Say what
was checked and what the check found.
