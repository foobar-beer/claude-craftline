#!/usr/bin/env python3
"""SubagentStop nudge for the implementer agent.

The real wall on DONE is the wf CLI, which refuses a task that is not IN_REVIEW with satisfying
evidence and a cross-model pass. This hook is the nudge in front of that wall: it keeps an implementer
from quietly stopping while its task is still mid-flight. If a task is IN_PROGRESS when the implementer
ends, the hook blocks the stop and tells it to finish the task (record evidence per criterion, then
wf submit so a different model reviews it), park it (wf block) or escalate (wf escalate). It never lets
scope be dropped in silence.

It fails OPEN: no neoize, no graph or a slow query never traps the subagent (the query helper returns
None and the stop is allowed). An unexpected internal error fails open too, through run_guard, which
names the hook on stderr so a broken gate is loud rather than a silent pass. It respects stop_hook_active,
so it cannot loop past the continuation cap.

Matched in hooks.json to ^craftline:implementer$ on SubagentStop, so it runs only when the
implementer subagent stops. The task id is not a SubagentStop stdin field, so the hook reads the state
from the graph: an IN_PROGRESS task for this product is work the implementer has not handed off. It asks the
server this project uses, the same one `wf` writes to.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import graph  # noqa: E402
import hookutil  # noqa: E402


def in_progress_tasks():
    """IN_PROGRESS tasks for this product as 'id  title' lines, or None if the graph is unreachable.
    Empty list means nothing is mid-flight."""
    try:
        rows = graph.ask("MATCH (t:Task) WHERE t.product IN $products AND t.state='IN_PROGRESS' "
                         "RETURN t.id AS id, coalesce(t.title,'') AS title ORDER BY t.id",
                         server="project", timeout=7)["results"][0]
    except Exception:
        return None
    return [f"{r['id']}  {r['title']}" for r in rows]


def main():
    payload = json.load(sys.stdin)

    # Already asked to continue once by a stop hook: let it end, so the nudge cannot loop to the cap.
    if payload.get("stop_hook_active"):
        sys.exit(0)

    rows = in_progress_tasks()
    if not rows:
        # None (graph unreachable, fail open) or [] (nothing mid-flight): allow the stop.
        sys.exit(0)

    listing = "; ".join(rows)
    reason = (
        f"You are stopping with work still IN_PROGRESS: {listing}. An implementer does not leave a task "
        f"mid-flight. Before you stop, do one of these: finish it (record evidence for each acceptance "
        f"criterion with wf evidence, then wf submit so a different model reviews it); park it with "
        f"wf block --reason \"...\" if a real blocker stops you; or raise wf escalate if it genuinely "
        f"cannot be finished. Do not drop scope silently. The wf done gate will refuse this task while it "
        f"is not IN_REVIEW regardless, so hand it off properly."
    )
    print(json.dumps({"decision": "block", "reason": reason}))
    sys.exit(0)


if __name__ == "__main__":
    hookutil.run_guard("implementer-completion-gate", main)
