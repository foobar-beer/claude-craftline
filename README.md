# craftline

A software-craftsmanship operating model for Claude Code.

Craftline makes disciplined delivery the default. A session frames its work as tasks with acceptance
criteria, builds and reviews through subagents on different models, then reaches DONE only through a gate
that refuses a self-report. The standing rules are re-injected so they survive compaction. A set of
engineering hooks turn the load-bearing rules into deterministic guards rather than advisory context.

It is built on the [neoize](https://github.com/foobar-beer/claude-neoize) knowledge graph, which stores the
work-state. It pairs with plainvoice for writing: craftline's content commands delegate the
authoring and the reading audit to plainvoice when it is installed.

## What it gives you

- **A gated DONE.** `wf done` refuses to mark a task done unless every acceptance criterion has evidence,
  the diff scan is clean, the tests pass on the merge with `origin/main` and a passing review from a different
  model exists. On a bigger or high-risk task it also requires a second opinion from Codex or Grok. A refusal writes
  nothing and lists every gap.
- **Cross-model review.** The implementer and the reviewer run on different model families, so the passing
  review is a genuine second read rather than the author grading their own work.
- **A disposable lead.** One lead session owns a stream. Its whole state lives in the graph, so a killed or
  compacted lead resumes with no loss.
- **Standing rules that survive compaction.** The universal craftsmanship rules are re-injected at every
  session start, most importantly after a compaction, so a rule never quietly expires out of context.
- **Engineering guards.** PreToolUse hooks ask for confirmation before a direct push to `main` or `master`
  and before a write to a secret or key file. They refuse a direct Cypher write to work-state and a fixed
  set of commands that destroy a machine.

## Requirements

- [neoize](https://github.com/foobar-beer/claude-neoize) 0.18.0 or newer, which runs the knowledge graph
  craftline keeps its tasks in.
- For bigger tasks the [Codex CLI](https://learn.chatgpt.com/docs/codex/cli) with a ChatGPT sign-in or the Grok
  CLI with a signed-in session. See [The outside review](#the-outside-review).
- plainvoice (optional), for the writing path. Craftline's core works without it; only the content
  commands need it, which skip cleanly when it is absent.

## Install

Add the marketplace of neoize first, then the one of craftline. Run this in a terminal:

```
claude plugin marketplace add foobar-beer/claude-neoize
claude plugin marketplace add foobar-beer/claude-craftline
claude plugin install craftline@craftline
```

The last command installs neoize too. Restart Claude Code so the hooks, the agents and `wf` load. Then run
`/neoize:neoize-init` in your project. It starts the graph that keeps the tasks.

If a session starts without craftline, neoize is missing or older than 0.18.0. The commands below fix the
second case.

### Updating from 0.2

Up to craftline 0.2 the `wf` command came with neoize. Now it comes with craftline, so update both:

```
claude plugin marketplace update
claude plugin update neoize@foobar-beer
claude plugin update craftline@craftline
```

Do not skip the first command. Without it an update can answer that you already have the latest version.
Restart Claude Code after the last one. Your tasks stay in the graph.

A new craftline does not load with neoize 0.17. An old craftline has no `wf` of its own and with neoize 0.18
the open tasks no longer show at session start.

If you once linked `wf` into a folder on your PATH, remove that link. It is found before the one from
craftline and can still run the old version.

## Commands

| Command | What it does |
| --- | --- |
| `/craftline:init-session` | Where did I leave off: branch and dirty state across repos, open PRs, in-flight tickets and work-state |
| `/craftline:init-stream` | Enter stream mode: become the lead, frame the tasks and acceptance criteria, drive the build-review-gate loop |
| `/craftline:status` | The open tasks by state, what waits for the owner and the drift findings |
| `/craftline:wrap-session` | End of session: record what shipped, update durable rules, save memory |
| `/craftline:cleanup-session` | Optional tidy before ending a session |
| `/craftline:create-content` | Run a writing task through the loop, delegating the authoring to plainvoice |
| `/craftline:audit-content` | Gate a writing task on plainvoice's independent reading audit |

## Tasks with `wf`

`wf` is the command behind all of this. In a session it is there without any setup and the agents use it.
`wf help` lists the commands and `wf help <command>` explains one.

Thirteen of the commands are also tools for a session or an agent without Bash: `wf_status`, `wf_open`,
`wf_pack`, `wf_stream`, `wf_task`, `wf_criterion`, `wf_evidence`, `wf_review`, `wf_start`, `wf_submit`,
`wf_escalate`, `wf_done` and `wf_defer`. Everything else is only in the command, for example `merge-check`,
`migrate`, `backup`, `import`, `block` and `resolve-escalation`.

Run `wf migrate` once per graph. It makes the task ids unique and is safe to repeat.

### Merge check

Two branches can each pass their tests and still break main together. So every task with a diff needs a
merge check before `wf done`, also when only docs changed:

```
wf merge-check --task <id> --branch <branch> \
  --test-cmd 'python3 -m unittest discover -s tests'
```

It merges the branch into the current `origin/main` in a temporary worktree, runs your test command there
and records the result. Your checkout is not touched. A conflict or a failing test is recorded as a fail.

A pass counts only while `origin/main` and the branch stay where they were. After a new commit on either of
them run it again. `wf done` does not fetch. It compares with `origin/main` as of the last fetch, so run
`git fetch origin` before it.

If a check makes no sense for a task, skip it. The reason is recorded:

```
wf done <id> --diff-file <file> \
  --allow-stale-merge --reason "<why>"
```

A task with an empty diff needs none.

Both commands use the repository in the folder that holds `.neoize`, wherever you run them. When your
repositories lie below that folder, name the one you mean with `--repo`. When the branch you merge into is
not `origin/main`, name it with `--base`. Give the same values to both commands:

```
wf merge-check --task <id> --repo <repo> --base origin/master \
  --branch <branch> --test-cmd '<test command>'
wf done <id> --repo <repo> --base origin/master \
  --diff-file <file>
```

In a repository without a remote use the local branch, for example `--base main`. There is nothing to fetch
then.

The `wf_done` tool has neither `--repo` nor `--base` and cannot skip the check. In these cases use the command.

### The outside review

A bigger task needs a review from another company's model before `wf done`. Codex does it by default:

```
<craftline>/scripts/external-review --task <id> --repo <repo> \
  --base "$(git -C <repo> merge-base origin/main <branch>)" \
  --head <branch> --spec-file <spec> --usage-file <usage>
```

`/craftline:init-stream` gives the lead the full path. When `wf done` misses the review it prints the path too.

**The diff, the spec and the usage text leave your machine.** With Codex they go to OpenAI, with Grok to xAI. The
reviewer can also read the other files of the repository. For a private repository turn off training on your data
in your account there.

To use Grok, add the variable to `env` in `~/.claude/settings.json` or pass `--reviewer grok` for one review:

```json
{ "env": { "CRAFTLINE_EXTERNAL_REVIEWER": "grok" } }
```

If the chosen reviewer is not installed or not signed in, the command says so and sends nothing. It never switches
to the other one by itself.

A review uses your subscription and never an API key. For Codex run `codex login` once and sign in with ChatGPT.
An `OPENAI_API_KEY` in your environment is not passed on. The review uses the sign-in that your own `codex`
uses. Nothing else from your `config.toml` applies, so choose a model with `--model`. The reasoning effort is
`high` and `--effort` changes it. Your own `~/.codex/AGENTS.md` still applies. When your plan's limit is used
up, ChatGPT can go on with credits you bought for that account. Without them the review ends as inconclusive.

The review runs in a throwaway checkout and records `pass`, `fail`, `needs-changes` or `inconclusive`. The last
one means that no verdict came back, for example after a timeout. It satisfies the gate but it is not a pass. It
does not clear an earlier `fail` or `needs-changes` of the same reviewer. That one holds the gate until the
reviewer passes the change or you waive it:

```
wf done <id> --diff-file <file> \
  --allow-external-dissent --reason "<why>"
```

You can stop a review with Ctrl-C or by ending its task. Codex or Grok stops with it, the checkout is removed
and nothing is recorded. Only `kill -9` prevents the cleanup.

A task is bigger when its diff adds more than 150 lines outside documentation. Files ending in `.md`, `.rst`, `.txt`
or `.adoc` count as documentation, except `requirements*.txt` and `CMakeLists.txt`. That includes the Markdown of
commands and skills. `wf task --high-risk` requires the review whatever the size.

### Who approves a deferral

Only the owner can put a task off. An agent asks with `wf escalate`, then the owner decides:

```
wf resolve-escalation <escalation-id> --by owner
wf defer <task> --reason "<why>" --approved-by owner
```

`wf defer` refuses until an escalation of that task is resolved by the approver. The approver is called
`owner`. To use another name, set `"approver"` in `.neoize/project.json` or the variable `NEOIZE_APPROVER`,
which wins over the file.

### Backup and restore

Tasks live only in the graph. Nothing else in it can be lost for good, because lessons and the code graph
come from files. `wf backup` writes the tasks of the current product to `workstate/<product>.json`:

- With the shared graph, which is the default, the file is in `~/.neoize`. If you made that folder a git
  repository with a remote, `wf backup` also commits everything in it and pushes. Use a private repository.
- With a graph of its own for the project, the file is in the project's `.neoize`. You commit it yourself.

`wf export` only writes the file.

**Before `neoize down --wipe` make a backup for every product that has tasks.** A backup holds one product and
the wipe deletes all products in that graph. This lists the products with tasks:

```
neoize query \
  'MATCH (t:Task) RETURN t.product AS product, count(*) AS tasks'
```

Then run `wf backup` in a project of each of them. With the shared graph you can also stay in one project and
name the product:

```
NEOIZE_PRODUCT=<product> wf backup
```

To restore into an empty graph run `wf migrate` once and then `wf import` for each product, in its project or
with `NEOIZE_PRODUCT` the same way. `wf import` reads the same file or the one you give it with `--file`.

### A container with another name

If you changed the container, user or password in the options of neoize, set the same values in the options of
craftline. The options reach the hooks and the tools but not the Bash tool. For `wf` there, add the variables
to `env` in `~/.claude/settings.json`:

```json
{ "env": { "NEOIZE_NEO4J_CONTAINER": "my-neo4j" } }
```

The other two are `NEOIZE_NEO4J_USER` and `NEOIZE_NEO4J_PASSWORD`.

## Agents

The lead spawns these at nesting depth 1: `implementer`, `reviewer`, `graph-researcher`, `test-runner` and
`docs`. The reviewer runs on a different model family from the implementer so the gate's cross-model pass is
real. See [`docs/agents-and-models.md`](docs/agents-and-models.md) for the roster and the tool scoping.

## How it fits together

- **neoize** owns the graph and the interface other plugins reach it through.
- **craftline** owns the operating model: the work-state, the `wf` CLI and its gate, the lead, the subagent
  roster, the session commands, the standing-rules injection and the engineering guard hooks.
- **plainvoice** owns writing: the author's voice, the brief, the writer and the independent readers.

The full architecture is in [`docs/DESIGN.md`](docs/DESIGN.md).

## License

MIT.
