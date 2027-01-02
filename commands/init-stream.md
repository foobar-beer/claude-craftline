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
wf migrate           # once per graph, safe to repeat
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

This is the lead's real work. Do it with the owner, not alone.

Start with the real usage. Write down with the owner who uses the product, what they are trying to get
done and how they use the part this stream changes. Name a few ordinary situations with the real inputs
and environments. Say whether it faces attackers or untrusted input, because a public server does and a
tool people run on their own files usually does not. Keep it short and concrete. Do not guess it: if the
project does not say and the owner has not told you, ask.

Decompose the stream into tasks small
enough to build and review as a unit. For each one, create the task and write its acceptance criteria.
The criteria are the contract the gate checks, so write them checkable, not aspirational.

```bash
wf task <task-id> --stream <stream-id> --title "<one line>" [--yt <tracker-issue>] [--high-risk]
wf criterion --task <task-id> --text "<what must be true>" --kind test|artifact|review|manual
wf evidence --task <task-id> --kind manual --ref "USAGE: <who uses it, for what, how>"
```

The `USAGE:` note goes on every task. It carries no `--criterion`, so it satisfies nothing at the gate. It
is there so that `wf pack` shows the usage to every agent and to a resumed lead.

When the project uses a tracker, link every task to its issue with `--yt`; the tracker stays the record
of account, while the graph task is the gate around the active implementation. Flag `--high-risk` on
anything security-sensitive or far-reaching, so it requires the external review before DONE. Confirm the
framing with the owner before any code is written.

## 3. Drive each task through the loop

You are the lead. You do not build the code yourself. The DONE gate needs the implementer and the
reviewer to be different models. That guarantee comes from spawning them as separate agents.

Open every implementer and reviewer brief with the usage text from section 2.

For each task, in order:

1. **Build.** Spawn the `implementer` agent (Task tool, `subagent_type: craftline:implementer`)
   on exactly one task. It records its own model at `wf start --model`, builds to the criteria, records
   evidence, then runs `wf submit` (IN_PROGRESS to IN_REVIEW). It never marks DONE.
2. **Review.** Spawn the `reviewer` agent on a different Claude-family model with the spec, the criteria
   and the diff. It records `wf review --verdict pass|fail|needs-changes` on its own model. Check
   each finding against the usage before you act on it (see below). The ones that hold go back to the
   implementer; do not argue them away.
3. **External second opinion**, only on a bigger task or a `--high-risk` one. A task is bigger when its diff
   adds more than 150 lines outside documentation. Files ending in `.md`, `.rst`, `.txt` or `.adoc` are
   documentation, except `requirements*.txt` and `CMakeLists.txt`. That includes `commands/*.md` and
   `skills/*/SKILL.md`, so flag a task that changes them in a risky way `--high-risk`. Run it in the
   background, because it can take longer than a Bash call may:
   ```bash
   "${CLAUDE_PLUGIN_ROOT}/scripts/external-review" \
     --task <task-id> --repo <repo> --head <branch> \
     --base "$(git -C <repo> merge-base origin/main <branch>)" \
     --spec-file <spec> --usage-file <usage>
   ```
   The diff, the spec and the usage text go to OpenAI, or to xAI when the owner chose Grok. Add `--private`
   for a private repository. The command records an external Review. Its findings get the same check. An
   external dissent holds the gate until a later pass of that reviewer or a waiver with a reason. An
   inconclusive run does not clear it. A review that is stopped records nothing.

   Codex is the default reviewer. The owner chooses Grok with `CRAFTLINE_EXTERNAL_REVIEWER=grok` or
   `--reviewer grok`. When the chosen one is missing or signed out the command says so and sends nothing.
   Tell the owner then. Do not switch to the other reviewer yourself, because that sends the code to another
   company.
4. **Gate.** You run it. Every task with a diff needs the merge check first, also when only docs changed. It
   tests the branch merged into the current `origin/main` and has to be repeated when either of them gets a
   new commit. Then produce the task's diff and hand it in:
   ```bash
   wf merge-check --task <task-id> --repo <repo> --branch <branch> --test-cmd '<test command>'
   git -C <repo> diff origin/main...<branch> > /tmp/<task-id>.diff
   git -C <repo> fetch origin      # wf done does not fetch
   wf done <task-id> --repo <repo> --diff-file /tmp/<task-id>.diff
   ```
   If the work merges into another branch, for example `origin/master`, use it in the diff and add
   `--base origin/master` to both `wf` commands. In a repository without a remote that is the local branch,
   for example `--base main`. Leave out the fetch there.

   It refuses unless every criterion has satisfying evidence, the diff scan is clean, the merge check passed
   and a passing review from a different model exists (plus the external review on a bigger task). A refusal
   is information: fix the gap, do not reach for a waiver by reflex. The three waivers (`--allow-markers`,
   `--allow-external-dissent`, `--allow-stale-merge`) each need a `--reason`. Each is recorded as evidence.

**Check each finding before you send it back.** You decide what the implementer works on, so an invented
finding that you pass on is your mistake as much as the reviewer's. A finding holds if it names a real user,
what they do and the wrong result they get, or a criterion or project rule the change does not meet. One
that does neither is not sent back to the implementer. Tell the owner which findings you set aside. If a fix
would limit something users do today, that is the owner's decision, so ask first.

The gate still reads the recorded verdict, so clear one that rests only on findings you set aside:

- **The reviewer agent.** Tell it which findings do not hold and why, then ask once for a new verdict on the
  same diff. Never record one yourself. If it still does not pass, escalate to the owner with the findings.
- **The external reviewer.** Add `--allow-external-dissent --reason "<why>"` to the `wf done` command above and
  name each finding you set aside and why. This is what that waiver is for.

After that the review is over. Do not start another round to look for more.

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
