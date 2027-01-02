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
and restarted at any time with no loss; re-running `/craftline:init-stream` on the same stream resumes it.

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
5. **Merge check.** For every task with a diff the lead runs `wf merge-check`. It tests the branch
   merged into the current `origin/main` and records the result on the task.
6. **Gate.** The lead runs `wf done`. It refuses unless every requirement is met and writes nothing on a
   refusal.

## 3. The DONE gate

DONE is reachable only through `wf done <task>`. It refuses unless:

- every acceptance criterion has satisfying Evidence,
- the diff scan is clean (no provisional-work markers in the added lines),
- a task with a diff, docs included, has a merge check that passed against `origin/main` as of the last fetch
  and the current commit of its branch,
- a Review with verdict pass exists from a model different from the implementer.

On a bigger or high-risk task it also requires a current external review to exist. The implementer records
its own model at `wf start --model`; the gate checks each passing reviewer against that, so the cross-model
guarantee cannot be faked by a reviewer misreporting who implemented the task. Each reviewer counts only by
their latest verdict, so a pass superseded by a later fail does not count. Any failure writes nothing and
lists every unmet requirement.

The merge check exists because two branches can each be green and still break main together. A pass is bound
to the two commits it tested, so a new commit on either side makes it stale. `wf done` only compares the
commits. It never fetches, never merges and never runs the tests itself. `--base` and `--repo` choose another
target branch and another checkout.

The gate takes the diff, the base and the checkout from the lead (`--diff-file`, `--base`, `--repo`). It keeps
a hurried lead from skipping a step by accident. It is no protection against a lead who wants to get around it.

Three requirements are waivable for one task, each with its own flag and a reason:

```
wf done <id> --diff-file <file> \
  --allow-stale-merge --reason "<why>"
```

`--allow-stale-merge` waives a missing or stale merge check, `--allow-external-dissent` an external dissent and
`--allow-markers` the diff floor. Each waiver is recorded as Evidence and leaves every other requirement in
force. DEFERRED is reachable only through `wf defer`, which refuses unless a resolved Escalation approved by
the owner exists. The owner's name there is `NEOIZE_APPROVER`, else `approver` in `.neoize/project.json`, else
`owner`. No agent, the lead included, can self-approve a deferral.

## 4. Hooks and gates

Craftline ships the enforcement that makes the rules deterministic rather than advisory:

| Hook | Event | Enforces |
| --- | --- | --- |
| standing-rules injector | SessionStart | Re-inject the standing rules so they survive compaction |
| open tasks | SessionStart | Show the open tasks, the open escalations and the drift to a new session |
| stop reminder | Stop | Hold the session once when a task is still IN_PROGRESS and name the honest exits |
| compaction checkpoint | PreCompact | Count the compaction and tell the summary to keep the rules and the active tasks |
| completion gate | SubagentStop (implementer) | Block the implementer from stopping while a task is IN_PROGRESS; name the honest exits |
| no-push-to-main | PreToolUse (Bash) | Ask for confirmation before a direct push to `main` or `master` |
| no-direct-workstate-write | PreToolUse (Bash) | Refuse direct Cypher that mutates work-state labels; the `wf` CLI is the only path |
| forbidden-commands | PreToolUse (Bash) | Refuse a fixed set of commands that destroy a machine. The list is in the script and cannot be configured |
| protected-paths | PreToolUse (Write/Edit) | Ask for confirmation before a write to a secret or key file |

Every guard is fast and idempotent. When it refuses or asks, the message says what it found, why that is a
problem and what to do about it. It does not name the hook. Only a guard that crashes names itself, on stderr.
It then lets the action through.

The open tasks, the stop reminder, the compaction checkpoint and the completion gate read the graph. When
neoize or the graph does not answer they say nothing about tasks and never hold up the session. They ask the
server the project uses, which is the one `wf` writes to. That is the shared graph, unless
`.neoize/project.json` sets `"mode": "project"` or names its own `"container"`. The checkpoint writes its Session
node to the same server.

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

The lead calls one command, `scripts/external-review`. It picks the reviewer and runs the script of that
vendor. `scripts/codex-review` is the default and sends the diff to OpenAI. `scripts/grok-review` sends it to xAI.
`CRAFTLINE_EXTERNAL_REVIEWER=grok` or `--reviewer grok` chooses Grok. A reviewer that is missing or signed out is
reported together with the way to choose the other one. It is never replaced silently, because that would send the
code to another company. The gate does not know the vendors, so another reviewer needs no change there.

Both scripts share `scripts/extreview.py`. It runs the reviewer against the real diff and spec in a throwaway
git worktree, parses the verdict from the reply (pass, fail, needs-changes or inconclusive), then records a
Review. A refusal, a timeout, a crash or an unparseable reply is recorded as inconclusive, never a silent pass
and never a phantom fail. Inconclusive is a recorded attempt and nothing more. It satisfies the "an external
review exists" requirement, but it is not a pass, not a dissent and not a guaranteed second opinion, so a change
behind an inconclusive external review still rests on the in-family cross-model pass alone. An inconclusive run
says nothing about the change, so it does not replace an earlier verdict of the same reviewer. A fail or
needs-changes before it holds the gate until a later pass of that reviewer or a waiver. The usage text goes in
with `--usage-file`, ahead of the spec. It holds the external findings to the same rule.

A review runs on the owner's subscription and never on metered API credits. `grok-review` refuses while
`XAI_API_KEY` is set or no session is signed in. `codex-review` removes `CODEX_API_KEY`, `CODEX_ACCESS_TOKEN`
and every variable that starts with `OPENAI_` from the environment of Codex, because `codex exec` uses a key, a
token or a workload identity from there before the stored sign-in. Then it refuses unless `codex login status`
reports a ChatGPT sign-in. It ignores the user's `config.toml`, which can name a provider with its own key. The
one setting it keeps is `cli_auth_credentials_store`, so the review uses the sign-in of the user's own `codex`
and never an old one in another place. A configuration that an administrator put in `/etc/codex` stays in force.

A review that is stopped with SIGTERM, SIGHUP or Ctrl-C ends the reviewer with everything it started, removes
the checkout and records nothing. The end of the shell that waits for it counts as a stop too, because a stop
can reach only that shell. To let a review outlive its shell, start it with `nohup` or as a background task of
Claude Code. A plain `&` in an interactive shell is not enough. SIGKILL cannot be caught. Sent to the process
group it ends the reviewer and leaves the checkout registered, which `git worktree prune` clears once the folder
is gone. Sent only to the review process it leaves the reviewer running until it is finished.

Codex runs in its read-only sandbox, may read the files around the diff and answers in a fixed JSON form. Its
reasoning effort is `high` unless `--effort` says otherwise. In a trial with the default of the model it hardly
reasoned and missed a known bug.

Grok has a low cap on its turns. Its prompt therefore tells it to answer from the diff and the spec instead of
exploring the checkout, so that it finishes inside the time cap on a normal task diff.

Shell-heavy diffs are the exception for Grok. The adapter is honest about it. A shell-and-guard change (quoting,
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

Trigger: a diff that adds more lines than a configurable threshold, or a task flagged high-risk. Added lines in
documentation do not count. Documentation is every file ending in `.md`, `.rst`, `.txt` or `.adoc`, except
`requirements*.txt` and `CMakeLists.txt`. The rule looks at the extension only, so a command in `commands/*.md`
or a skill in `skills/*/SKILL.md` is documentation too. The high-risk flag is the way to require a review for
those. Small tasks skip the external step, so cost and external exposure track the stakes. Sending a diff to an
outside vendor is the operator's informed call, configured once, not a per-task gate.

## 7. The boundary: craftline, neoize, plainvoice

- **neoize** owns the knowledge graph, the MCP read server, the lesson-surfacing hook and `neoize api`, the
  interface other plugins use. It starts the graph and decides the product and the connection. It knows nothing
  about the DONE gate. When it reloads the code graph it keeps craftline's records. Craftline depends on it.
- **craftline** owns the operating model: the work-state records, the `wf` CLI with its gate and its MCP
  tools, the lead and its subagent roster, the session commands, the standing-rules injection and the
  engineering guard hooks.
- **plainvoice** owns writing: the author's voice, the brief, the writer and the independent readers.
  Craftline's content commands delegate to it and skip cleanly when it is absent.

The dependency runs one way. Craftline needs neoize. Craftline's content path needs plainvoice. Its core
(the gate, the loop, the agents, the engineering hooks) does not.

Craftline opens no connection to Neo4j of its own. Every query goes through `neoize api`. In the Bash tool that
command is on PATH. Hooks and MCP servers find it through `~/.neoize/run/location.json`, which neoize writes at
session start. The contract is in the README of neoize under "For other plugins".

Up to neoize 0.17 the task records, `wf` and three of the hooks above were part of neoize. They moved here with
craftline 0.3.0 and neoize 0.18.0. The records kept their place and their shape in the graph, so an update needs
no migration. The manifest asks for neoize 0.18.0 or newer and Claude Code does not load craftline with an older
one. The commands for the update are in the README under "Updating from 0.2".
