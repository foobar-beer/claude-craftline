# Agents and model allocation

The lead session decomposes a stream into these subagents at nesting depth 1. The lead itself is the
session you run; it owns scope and never self-approves a deferral. The roster here is what it spawns.

## The roster

| Agent | Model | Effort | Role |
| --- | --- | --- | --- |
| implementer | inherit (same as lead) | high | Builds one task to its criteria, records evidence, submits for review. Never marks DONE. |
| reviewer | sonnet | high | Reviews a submitted task on a different model and records the verdict. Never edits. |
| graph-researcher | haiku | medium | Answers one narrow graph question, cheaply. Read only. |
| test-runner | haiku | medium | Runs a command and reports the result honestly, cheaply. |
| docs | sonnet | medium | Writes grounded docs after work is done. |

The models above are defaults. A project may retune them in its own config, but the one invariant it must
keep is that the reviewer is a different model from the implementer, because the gate depends on it.

## Why the reviewer is a different family, not just a different version

The `wf done` gate refuses a task unless a passing Review exists from a model other than the one that
implemented it. The agent-spawn interface exposes model families (opus, sonnet, haiku, fable), not
specific versions, so it cannot express a same-family higher version as distinct from a same-family lower
version: both are the same family and the gate would read them as the same model. The only alias-safe way
to guarantee a genuinely different reviewer from an implementer is a different family, so the reviewer
defaults to Sonnet when the implementer is on Opus. A same-family, higher-version review would need
version-pinned model ids, which this interface does not offer; revisit if that changes.

For the same reason, do not set `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` for this workflow: it ignores the
per-agent model pins the cross-model guarantee rests on.

## Background and nesting

Subagents nest one level deep. The implementer and reviewer run foreground, not background, because the
background toolset is reduced and they need Write, Edit, Bash and the `wf` tools to do their work and
record evidence and verdicts.

## Tool scoping

Each agent's `tools:` is restricted to the minimum its job needs, so a wrong turn cannot reach a surface
the role has no business touching. The behaviour still comes from the instructions; the allowlist is the
floor under them.

| Agent | Built-in tools | Graph | Why |
| --- | --- | --- | --- |
| implementer | Read, Write, Edit, Bash, Glob, Grep | read_neo4j_cypher, get_neo4j_schema | Builds code and records work-state through the `wf` CLI (Bash). Reads the graph, never writes it directly. |
| reviewer | Read, Bash, Glob, Grep | read_neo4j_cypher, get_neo4j_schema | No Write or Edit: a reviewer must not fix the code it is judging. Bash runs `wf review` and the checks. |
| graph-researcher | Read, Glob, Grep | read_neo4j_cypher, get_neo4j_schema, wf_pack, wf_open, wf_status | Read-only. No Bash and no write surface, so it reads tasks through the three reading `wf_*` tools; it answers graph questions and returns facts. |
| test-runner | Read, Bash, Glob, Grep | none | Runs a command and reads its output. No Write, no Edit, no graph. |
| docs | Read, Write, Edit, Bash, Glob, Grep | read_neo4j_cypher, get_neo4j_schema | Writes docs grounded in the code and the graph it reads. |

The work-state operations (`wf start`, `submit`, `review`, `done`, `pack`) are the `wf` CLI run through
Bash, so an agent that changes work-state has Bash and the no-direct-workstate-write hook is what keeps that
path honest. The same operations are MCP tools of this plugin, named `mcp__plugin_craftline_wf__wf_pack` and so
on, for a session or an agent without Bash. `wf_start` takes no model, so an implementer starts its task with
`wf start --model`.

The graph read tools belong to neoize and are named `mcp__plugin_neoize_neo4j__read_neo4j_cypher` and
`mcp__plugin_neoize_neo4j__get_neo4j_schema`. A mistyped MCP tool name fails silently by dropping the tool.
`tests/test_wfmcp.py` checks the `wf_*` names in the agents against the server. The neoize names need a live
run to confirm.
