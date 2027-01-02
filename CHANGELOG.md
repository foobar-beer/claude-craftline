# Changelog

## 0.4.1

- A project that runs its own graph or names its own container in `.neoize/project.json` now gets the list of open tasks at session start, the stop reminder, the tasks in the compaction summary and the completion gate of the implementer. These hooks asked the shared graph, where such a project has no tasks. Nothing changes for a project on the shared graph.
- The count of compactions goes to the same graph, so `wf export` and `wf backup` include it.
- `scripts/impl-worktree.sh remove` no longer says now and then that an existing worktree is not registered.
- The guard against direct task writes no longer refuses a read because of `set -e` or a word such as `remove` in an id. It looks for the form of a Cypher write clause and ignores the text of values such as `{id:'...'}`, unless the value has parentheses.
- The same guard refuses a task write also when `INDEX` or `CONSTRAINT` stands elsewhere in the command. Creating an index or a constraint is still allowed.
- The waiver commands for `wf done` in the README and the design document include the task id and `--diff-file`, so they work as written.

## 0.4.0

- Codex is the default outside reviewer. The new command `scripts/external-review` runs it on your ChatGPT subscription and sends the diff to OpenAI. An API key in the environment is not passed on. The reasoning effort is `high` and `--effort` changes it.
- If you use Grok, set `CRAFTLINE_EXTERNAL_REVIEWER=grok` or pass `--reviewer grok`. The diff then goes to xAI. A reviewer that is missing or signed out is reported and never replaced by the other one. The flags of `scripts/grok-review` and its prompt are the same as before.
- Stopping a review stops Codex or Grok too, removes the throwaway checkout and records nothing.
- An inconclusive outside review no longer clears an earlier `fail` or `needs-changes` of the same reviewer. The gate holds until that reviewer passes the change or you waive it. `wf drift` follows the same rule.
- The marker scan of `wf done` no longer skips added lines that start with `++`.
- A verdict of Grok counts also when the text before it contains braces. It was recorded as inconclusive.
- Added lines in documentation no longer count towards the 150 that require an outside review. Documentation is every `.md`, `.rst`, `.txt` and `.adoc` file except `requirements*.txt` and `CMakeLists.txt`. That includes the Markdown of commands and skills. `--high-risk` still requires the review.

## 0.3.2

- The commands name the neoize commands as Claude Code registers them, for example `/neoize:neoize-refresh`. They said `/neoize:refresh`, which Claude Code does not know. `/craftline:create-content` names `/craftline:init-stream` with its prefix.

## 0.3.1

- `/craftline:init-stream` includes `wf migrate` and the merge check that `wf done` asks for.
- The README explains the merge check, who approves a deferral, backup and restore.
- The first session after an install or an update starts with the list of open tasks too.
- A slow graph no longer hides the open tasks at session start or in the compaction summary. What did not arrive in time is named as not checked.
- `wf pack` leaves the YouTrack line out when the task has no issue.
- The guard against direct task writes covers `neoize api` too.
- When neoize does not answer, only a `wf` command that writes warns that a change may have been made.

## 0.3.0

- `wf`, the DONE gate, the `wf_*` tools, the status command, the open tasks at session start, the stop reminder and the task part of the compaction summary now come with craftline. Every command, flag and output is the same and existing tasks carry on. The status command is `/craftline:status`.
- craftline depends on neoize 0.18.0 or newer. Add its marketplace first: `claude plugin marketplace add foobar-beer/claude-neoize`. Claude Code then installs neoize together with craftline. Without it Claude Code does not load craftline and `claude plugin list` shows the reason.
- If you come from 0.2, update both plugins. The commands are in the README under "Updating from 0.2".
- `wf` needs nothing on your PATH. Claude Code finds it in every session and every subagent. If you once linked `wf` into a folder on your PATH, remove that link, because it is found first.
- A failed query stops `wf export` and `wf backup` with an error and the last good file stays. So does a graph with no tasks in it. `wf import` reports a failure instead of finishing quietly.
- An import gives true/false and number values their type back, so an open escalation still shows as open. This also holds for older export files and for tasks an older version imported.
- A text that ends in a backslash stays as you wrote it.
- New options for the Neo4j container, user and password. Set them only if you changed them in neoize.

## 0.2.2

- The reviewer learns who uses the product and how before it reads the diff. Every finding names a wrong result in real use or a criterion or project rule that is not met.
- `/init-stream` writes the real usage down with the owner, stores it on each task and puts it in every brief. The lead checks each finding against it before sending it back.
- The implementer builds and tests for that usage.
- `grok-review` takes the usage text with `--usage-file` and asks for the situation behind each finding.

## 0.2.1

- The content commands work with plainvoice 2. `/create-content` and `/audit-content` key the task on `pv gate` and leave the brief, the approval and every waiver to the author.

## 0.2.0

- The external review is honest and finishable. An inconclusive grok run is recorded as an attempt, never as a pass.
- The implementer works in a per-task worktree, with the scratch path safe by construction.
- grok-review documents the shell-diff inconclusive shape and steers the prompt for it.
- Agent prompts are product-neutral.
