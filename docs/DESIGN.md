# Craftline: design

Craftline is a software-craftsmanship operating model for Claude Code. It is the layer that makes
disciplined delivery the default: a session frames its work as tasks with acceptance criteria, builds and
reviews through subagents on different models, then reaches DONE only through a gate that refuses a
self-report. It is built on the neoize knowledge graph, which stores the work-state. It pairs with
plainvoice for writing.

This doc is the governing spec. A lead session reads it plus the graph to know what the system is and why.

## Why this exists

The failures craftline targets are coordination and enforcement failures, not model-quality failures:

1. A session ignores a direct instruction that was in context.
2. A session bypasses a rule that lives in the graph.
3. A session silently defers assigned work, discovered only after release.
4. A session invents a simpler path, so the delivered solution does not match the spec.

The root cause is that instructions and lessons are advisory context that does not survive compaction.
And "done" is a self-report that nothing independent checks. Only hooks, tests and scripts are
deterministic. So the fix is process and enforcement, never a change of model.

## 1. Architecture

The unit of work is a **Stream**: one coherent body of work such as a feature, an epic or a migration.
One disposable **lead** session runs a stream. The lead's state lives in the graph, so it can be killed
and restarted at any time with no loss; re-running `/init-stream` on the same stream resumes it.

The lead decomposes a stream into subagents (graph researcher, implementer, reviewer, test runner, docs)
at nesting depth 1. It does not build the code itself. Long-lived peer sessions are reserved for
genuinely independent multi-day streams, each in its own worktree, coordinating through the graph.

The graph is the blackboard. Streams read and write nodes for all work-state. An inter-session message
channel stays available for advisory notes, but it never carries a scope decision: scope is a node, not a
negotiation.

Craftline owns the operating model, the work-state and the `wf` gate. The graph lives in neoize; craftline
reaches it through `neoize api`. The writing path lives in plainvoice; craftline delegates to it. The boundary is
deliberate and is set out in section 7.

## 2. The loop

For each task in a stream, in order:

1. **Frame.** The lead creates the task and writes its acceptance criteria. The criteria are the contract
   the gate checks, so they are written checkable, not aspirational. This is done with the owner, not
   alone. It starts with the real usage: who uses the product, for what and how. That text is stored on
   each task and opens every implementer and reviewer brief.
2. **Build.** The implementer agent builds exactly one task to its criteria, records its own model,
   records evidence, then submits for review. It never marks DONE.
3. **Review.** The reviewer agent, on a different model from the implementer, reads the spec, the criteria
   and the diff, then records a pass, fail or needs-changes verdict. It never edits the code it judges.
   Every finding names a wrong result in real use or a criterion or project rule that is not met. The lead
   checks each finding against the usage before it goes back to the implementer.
4. **External second opinion**, on a bigger or high-risk task only: an outside-family reviewer records an
   independent Review. It never substitutes for the cross-model pass and is never silently skipped.
5. **Gate.** The lead runs `wf done`. It refuses unless every requirement is met and writes nothing on a
   refusal.

## 3. The DONE gate

DONE is reachable only through `wf done <task>`. It refuses unless:

- every acceptance criterion has satisfying Evidence,
- the diff scan is clean (no provisional-work markers in the added lines),
- the tests pass,
- a Review with verdict pass exists from a model different from the implementer.

On a bigger or high-risk task it also requires a current external review to exist. The implementer records
its own model at `wf start --model`; the gate checks each passing reviewer against that, so the cross-model
guarantee cannot be faked by a reviewer misreporting who implemented the task. Each reviewer counts only by
their latest verdict, so a pass superseded by a later fail does not count. Any failure writes nothing and
lists every unmet requirement.

The diff floor is waivable for one task with `wf done --allow-markers --reason`. An external dissent is
waivable with `wf done --allow-external-dissent --reason`; each waiver is recorded as Evidence and leaves
every other requirement in force. DEFERRED is reachable only through `wf defer`, which refuses unless a
resolved Escalation approved by the owner exists. No agent, the lead included, can self-approve a deferral.

## 4. Hooks and gates

Craftline ships the enforcement that makes the rules deterministic rather than advisory:

| Hook | Event | Enforces |
| --- | --- | --- |
| standing-rules injector | SessionStart | Re-inject the standing rules so they survive compaction |
| completion gate | SubagentStop (implementer) | Block the implementer from stopping while a task is IN_PROGRESS; name the honest exits |
| no-push-to-main | PreToolUse (Bash) | Ask for confirmation before a direct push to `main` or `master` |
| no-direct-workstate-write | PreToolUse (Bash) | Refuse direct Cypher that mutates work-state labels; the `wf` CLI is the only path |
| forbidden-commands | PreToolUse (Bash) | Refuse a fixed set of commands that destroy a machine |
| protected-paths | PreToolUse (Write/Edit) | Ask for confirmation before a write to a secret or key file |

Every hook is fast, idempotent and logged. Each fails with a loud specific message that names the hook,
the rule and the reason. A hook never blocks silently and never passes silently.

The completion gate degrades gracefully: a Stop or SubagentStop hook cannot hard-block forever (the runtime
caps consecutive continuations), so the real wall is the `wf` CLI refusing the DONE transition. DONE stays
unreachable without the gate either way.

## 5. Agents and models

See `agents-and-models.md` for the roster and the tool scoping. The one invariant: the reviewer runs on a
different model family from the implementer, because the spawn interface exposes families rather than
versions, so a different family is the only alias-safe way to guarantee the gate's cross-model pass is
genuine.

## 6. The external reviewer

Role: an independent cross-vendor second opinion, never an implementer. An external review never satisfies
the DONE gate on its own; the cross-model pass stays within the Claude family. The external verdict is
recorded and, on a bigger task, cannot be silently skipped.

Craftline ships one external-reviewer adapter (`scripts/grok-review`) as the default. The gate surface is
vendor-neutral, so a different or additional external reviewer later needs no gate change. The adapter runs
the reviewer against the real diff and spec in a throwaway git worktree, parses the verdict from the reply
(pass, fail, needs-changes or inconclusive), then records a Review. A refusal, a timeout or an unparseable
reply is recorded as inconclusive, never a silent pass and never a phantom fail. Inconclusive is a recorded
attempt and nothing more. It satisfies the "an external review exists" requirement, but it is not a pass, not
a dissent and not a guaranteed second opinion, so a change behind an inconclusive external review still rests
on the in-family cross-model pass alone. The adapter keeps the run bounded so a real verdict is the common
case rather than a timeout. The diff and spec go in the prompt, the prompt tells the reviewer to answer from
them instead of exploring the checkout and the agentic turn cap is low, so the reviewer finishes and replies
inside the time cap on a normal task diff. The usage text goes in with `--usage-file`, ahead of the spec. It
holds the external findings to the same rule.

Shell-heavy diffs are the exception. The adapter is honest about it. A shell-and-guard change (quoting,
globbing, `set -euo pipefail`, path-guard logic) tempts the reviewer to verify by tracing or running the
script, which a read-only bounded run cannot do, so the run tends to spend its whole budget and time out
with no verdict. This is measured, not assumed: the T4 shell diff of about 600 lines (a bash helper plus a
bash guard test) timed out with an empty reply at the time cap under the directive prompt and the low turn
cap, both with and without the shell hint. When the diff touches shell the adapter adds a focused hint
telling the reviewer to judge the shell by reading it and to return a verdict even where some behavior
cannot be fully settled from the diff. That targets the behavior which burns the run, so it may help a
lighter shell diff, but it did not make the guard-dense T4 diff finish, so it is a best-effort mitigation
rather than a proven fix. A shell-heavy diff is therefore expected to go inconclusive more often than other
shapes. An inconclusive there is a known and acceptable outcome rather than a tool failure. For such a
change the in-family cross-model pass is the substantive gate; the external review stays a best-effort
extra.

Trigger: a diff over a configurable line threshold, or a task flagged high-risk. Small tasks skip the
external step, so cost and external exposure track the stakes. Sending a diff to an outside vendor is the
operator's informed call, configured once, not a per-task gate.

## 7. The boundary: craftline, neoize, plainvoice

- **neoize** owns the knowledge graph, the MCP read server, the lesson-surfacing hook and `neoize api`, the
  interface other plugins use. Craftline depends on it.
- **craftline** owns the operating model: the work-state records, the `wf` CLI with its gate and its MCP
  tools, the lead and its subagent roster, the session commands, the standing-rules injection and the
  engineering guard hooks.
- **plainvoice** owns writing: the author's voice, the brief, the writer and the independent readers.
  Craftline's content commands delegate to it and skip cleanly when it is absent.

The dependency runs one way. Craftline needs neoize. Craftline's content path needs plainvoice. Its core
(the gate, the loop, the agents, the engineering hooks) does not.
