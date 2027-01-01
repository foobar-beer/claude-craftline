---
name: wrap-session
description: End of session. Records what shipped in the implementation log, updates CLAUDE.md only for durable rules, and saves memory. Keeps each fact in exactly one place.
---

Review the session, then write it down **once**. The three stores have different jobs, and
writing the same feature into all of them is what made them drift apart before.

| What you learned | Where it goes |
|---|---|
| What shipped: PRs, versions, what is still open | the project's implementation log or changelog |
| A rule that will bite again: a convention, a wiring checklist, a gotcha | the project's `CLAUDE.md` |
| Session state, next step, a preference the user expressed | agent memory |

## 1. Implementation log

Append to the project's implementation log or changelog, newest at the bottom, same bullet
format as its neighbours. Include repo and PR numbers, resulting versions, and anything
left open. **Do not** add this to `CLAUDE.md`.

## 2. CLAUDE.md, only if a rule changed

Edit it only for something that changes how the next session **works**: a new convention, a
new item on a wiring checklist, a gotcha that cost real time, a corrected fact. A feature
description is not a rule. If nothing durable was learned, leave the file alone and say so.

If you found a note that is now wrong, fix it in place rather than appending a correction
next to it. Superseded notes left standing are how this file grew stale before.

## 3. Memory

Update `~/.claude/projects/.../memory/`: what was completed, the logical next step, and
anything that would help pick up quickly. Prefer updating an existing file over creating a
near-duplicate, and delete a memory that turned out to be wrong.

## 4. Test surface

If a feature or a notable behaviour change shipped, keep the checks in sync:

- the project's manual test scenarios
- its automated coverage (unit, integration or e2e), for the behaviour that changed
- screenshots or other captured artifacts, if the UI changed
- the knowledge graph, if the project uses neoize and the change touched the structural surface: run
  `/neoize:neoize-refresh` to rebuild the structural projection and reload, and let it flag anything a change
  half-landed. The graph work is the neoize plugin's job, so defer to it rather than driving the
  collector by hand here.

If something shipped with neither, flag the gap rather than quietly skipping it.

## 5. Knowledge graph lessons: reconcile, never just append

A situational gotcha anchored to specific code lives in the knowledge graph's lessons layer, not in
`CLAUDE.md`. Wrapping it is a reconcile, not an append: appending without re-checking what changed is
how `CLAUDE.md` grew stale before.

If the project uses neoize, this whole step is the plugin's `/neoize:neoize-wrap` skill, so run it rather
than hand-editing lessons here. It authors new lessons with their anchors and provenance, reconciles
the lessons on the code you touched (correcting, superseding or retiring a stale one), treats a closed
ticket's number as a reconcile trigger, and shows the proposed adds, retires and supersedes for the
user to approve before anything reaches the graph. Nothing is loaded unvalidated.

## 6. Verify before claiming done

Anything that was merged but never run in the live app is **not** done. List it explicitly
as unverified, and offer to run it in the real app. Do not round it up.

## 7. Summary

Three or four bullets. What shipped, what is unverified, what is next.
