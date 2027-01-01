---
name: init-session
description: Where did I leave off. Shows branch and dirty state across every repo, open PRs, in-progress tickets, and the outstanding items from last session, then proposes what to pick up.
allowed-tools: Bash, Read, Glob, Grep
---

`CLAUDE.md` and the agent memory are already in context. Loading them again is not useful,
so this command answers the question that context cannot: **what is the workspace actually
in the middle of right now.**

Run the checks, then give a short verdict. Do not narrate every command.

## 1. Repo state

For every git repo in the workspace root, in one pass:

```bash
cd <workspace-root>
for d in */.git; do
  r="${d%/.git}"
  b=$(git -C "$r" branch --show-current)
  dirty=$(git -C "$r" status --porcelain | wc -l)
  ahead=$(git -C "$r" rev-list --count @{u}..HEAD 2>/dev/null || echo '-')
  [ "$b" != main ] || [ "$dirty" != 0 ] || [ "$ahead" != 0 ] \
    && printf '%-42s %-34s dirty:%-4s ahead:%s\n' "$r" "$b" "$dirty" "$ahead"
done
```

Only report the repos that are **not** clean-on-main. A quiet workspace should print
almost nothing. Call out specifically:

- a repo sitting on a **feature branch** (work in flight, or a branch that was already
  merged and never cleaned up: check with `git log origin/main..HEAD --oneline`)
- **uncommitted** changes, which are the ones most easily lost
- commits **ahead** of the remote, which exist only on this machine

## 2. Open PRs

Scope the search to **this project's own repos**, not the whole GitHub org. Several projects
can share one org (everything under one GitHub org, say), so an org-wide search drags in PRs
from unrelated projects. A multirepo root is often not a repo itself, so do not ask it for an
owner. Derive the repo set from the remotes of the repos the workspace actually holds:

```bash
cd <workspace-root>
# this project's repos as owner/name, from their remotes
repos=$(for d in .git */.git; do
  r="${d%/.git}"; [ "$r" = ".git" ] && r="."
  git -C "$r" remote get-url origin 2>/dev/null
done | sed -E 's#^(git@[^:]+:|https?://[^/]+/)##; s#\.git$##' | sort -u)

# open PRs per owner, kept only when the repo is one of ours
for o in $(echo "$repos" | cut -d/ -f1 | sort -u); do
  gh search prs --owner "$o" --state open --limit 200 \
    --json repository,number,title,isDraft,updatedAt
done | jq -s 'add' \
  | jq --arg repos "$repos" '
      ($repos | split("\n")) as $ours
      | map(select(.repository.nameWithOwner as $n | $ours | index($n)))
      | sort_by(.updatedAt)'
```

Flag any PR whose head is already an ancestor of `main` (merged into the wrong base, a failure
mode this project has hit). Flag any PR older than a few days too.

## 3. Tickets in flight

If the project uses an issue tracker, query it for issues in an active or verify state. The verify
state is the important one, because it usually means shipped but never runtime-checked. Skip this step
for a project with no tracker.

## 4. Outstanding from last session

Read the memory index and pull out the explicit next steps: anything marked pending,
deferred, "not yet runtime-smoke-tested", or an open content PR waiting on a release.
Do not restate what already shipped.

## 4b. Bring up the knowledge graph

If the project uses neoize, make the graph available for every session to query. This is the neoize
plugin's job, so defer to it rather than driving Docker here: bring the graph up with `neoize up` (or
`/neoize:neoize-init` on a fresh project), and run `/neoize:neoize-refresh` after a structural change. It is
tolerant by design: if Docker is absent or Neo4j will not start, note it and move on. Skip the whole
step for a project with no graph, or when nothing this session will touch the structural surface.

## 5. Verdict

Six lines at most:

- what is in flight, and in which repos
- what is waiting on the owner (a PR to merge, an ACK, a decision)
- what is waiting on you
- **the single most useful thing to pick up next**, with a reason

If the workspace is clean and nothing is pending, say exactly that. Do not manufacture
work to look busy.
