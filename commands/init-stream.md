---
name: init-stream
description: Enter stream mode. Become the lead of one stream, frame its tasks and acceptance criteria in the graph, then drive the build, review and gate loop through subagents. Run this before shipping real work, so the change goes through the DONE gate instead of around it.
---

This turns the session into the **lead of one stream**. From here on you own the scope. You frame the
work in the graph, delegate the building and the review to subagents, then let the gate decide what is
DONE. You never build DONE by self-report. You never approve your own deferral. The human owner is in
the loop for decisions only, in conversation.

Take the stream intent from `$ARGUMENTS`: a tracker epic or issue id, or a plain goal. If it is empty,
ask the owner for one line of scope, plus the tracker epic if the project uses a tracker. Resolve the
product from `.neoize/project.json` the way neoize does; everything below is scoped to it.

### The tracker is optional and configurable

Craftline does not assume a particular issue tracker. A project may track against YouTrack, Jira, GitHub
issues or nothing at all. If the project uses one, each task carries its tracker issue id as the id of
record; the gate can reconcile against it. If the project tracks nothing, drive the stream from plain
goals and skip every tracker flag below. The graph task is the gate around the active implementation
either way; the tracker, when there is one, is the durable human-facing record.

## 1. Establish the stream

Do not create a second stream for work that already has one.

```bash
wf status            # streams and tasks that already exist for this product
wf open              # open tasks, if any
```

If a stream for this work exists, resume it: read it with `wf open --stream <id>`, then `wf pack <task>`
for any task you pick up. If none does, create one:

```bash
wf stream <stream-id> --title "<one line>" [--yt-epic <tracker-epic>]   # --yt-epic optional
```

The lead is disposable. Its whole state lives in the graph, so a killed or compacted lead resumes by
running this command again on the same stream. Keep the graph current as you go, that is what makes the
resume lossless.

## 2. Frame the tasks and their acceptance criteria

This is the lead's real work. Do it with the owner, not alone. Decompose the stream into tasks small
enough to build and review as a unit. For each one, create the task and write its acceptance criteria.
The criteria are the contract the gate checks, so write them checkable, not aspirational.

```bash
wf task <task-id> --stream <stream-id> --title "<one line>" [--yt <tracker-issue>] [--high-risk]
wf criterion --task <task-id> --text "<what must be true>" --kind test|artifact|review|manual
```

When the project uses a tracker, link every task to its issue with `--yt`; the tracker stays the record
of account, while the graph task is the gate around the active implementation. Flag `--high-risk` on
anything security-sensitive or far-reaching, so it requires the external review before DONE. Confirm the
framing with the owner before any code is written.

## 3. Drive each task through the loop

You are the lead. You do not build the code yourself. The DONE gate needs the implementer and the
reviewer to be different models. That guarantee comes from spawning them as separate agents.

For each task, in order:

1. **Build.** Spawn the `implementer` agent (Task tool, `subagent_type: craftline:implementer`)
   on exactly one task. It records its own model at `wf start --model`, builds to the criteria, records
   evidence, then runs `wf submit` (IN_PROGRESS to IN_REVIEW). It never marks DONE.
2. **Review.** Spawn the `reviewer` agent on a different Claude-family model with the spec, the criteria
   and the diff. It records `wf review --verdict pass|fail|needs-changes` on its own model. A fail or
   needs-changes goes back to the implementer; do not argue it away.
3. **External second opinion**, only on a bigger task (diff over the threshold) or a `--high-risk` one:
   run the external reviewer (`scripts/grok-review` ships as the default adapter). It records an external
   Review. An external dissent does not hard block, but it is never silently skipped.
4. **Gate.** You run it. Produce the task's diff, then hand it in:
   ```bash
   git -C <repo> diff origin/main...HEAD > /tmp/<task>.diff
   wf done <task-id> --diff-file /tmp/<task>.diff
   ```
   It refuses unless every criterion has satisfying evidence, the diff scan is clean, the tests pass and
   a passing review from a different model exists (plus the external review on a bigger task). A refusal
   is information: fix the gap, do not reach for a waiver by reflex. The two waivers (`--allow-markers`,
   `--allow-external-dissent`) each need a `--reason`. Each is recorded as evidence.

Delegate the narrow, cheap work too. A `graph-researcher` for a fact from the graph, a `test-runner` to
run and read a command, a `docs` agent for the write-up after the work lands. Spend your strongest model
on the lead and the implementer, not on a lookup.

## 4. Decisions, blockers and deferrals

- A scope question or a decision that is the owner's to make goes to `wf escalate --reason "<q>" --task
  <id>`, which notifies them. Wait for the answer; do not decide it yourself.
- A task that cannot proceed is `wf block <task> --reason "<why>"`, cleared with `wf unblock` once it can.
- A task is parked only on the owner's approval. They resolve the escalation, then
  `wf defer <task> --reason "<why>" --approved-by <owner>`. No agent, you included, can self-approve a
  deferral. Never quietly drop a task; park it visibly or keep it open.

## 5. Stay in mode

One stream per lead. If the owner turns to unrelated work, that is a new stream, so run this command
again for it rather than widening this one. When the stream's tasks are all DONE or parked, say so and
stop. If it is a release, check `wf release-readiness --stream <id>` first.
