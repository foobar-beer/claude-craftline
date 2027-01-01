#!/usr/bin/env python3
"""SessionStart hook: inject the work-state pack so a session sees what is in flight.

Work state (streams, tasks, escalations) lives only in the graph, so a session resuming or a session
after compaction has no way to know what is open unless it is told. This emits this product's open tasks,
any open escalations and the drift count through hookSpecificOutput.additionalContext, so the session starts
already aware of the work in flight and can resume a task's full context with `wf pack <id>`.

Fails open by design: no neoize (on the very first session it may not have published its place yet), no
graph, a slow query or an empty board injects nothing and never blocks the session. It reads the global
server, scoped to this product.
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(_HERE, "..", "lib"), os.path.join(_HERE, "..", "scripts")]

CAP = 9000


def work_state():
    """The text for the session, or an empty string when nothing is open."""
    import graph
    import wfdrift
    answer = graph.ask(
        "MATCH (t:Task) WHERE t.product IN $products AND NOT t.state IN ['DONE','DEFERRED','CANCELLED'] "
        "RETURN t.state AS state, t.id AS id, coalesce(t.ytIssue,'') AS yt, t.title AS title "
        "ORDER BY t.state",
        f"MATCH (e:Escalation) WHERE e.product IN $products AND {wfdrift.OPEN_ESCALATION} "
        "RETURN count(*) AS n",
        *wfdrift.QUERIES, server="global", timeout=14)
    tasks, [escalations], *drift = answer["results"]
    if not tasks:
        return ""
    lines = [f"Work state for product '{answer['product']}' ({len(tasks)} open task(s)):"]
    for r in tasks[:25]:
        yt = f" [{r['yt']}]" if r["yt"] else ""
        lines.append(f"  {r['state']:<12} {r['id']}{yt}  {r['title']}")
    if len(tasks) > 25:
        lines.append(f"  ... and {len(tasks) - 25} more")
    if escalations["n"]:
        lines.append(f"  open escalations needing a decision: {escalations['n']}")
    slipped = wfdrift.summary(wfdrift.findings(drift, answer["project"]))
    if slipped:
        lines.append(f"  {slipped}")
    lines.append("Resume a task's full context (criteria, evidence, reviews) with: wf pack <id>")
    return "\n".join(lines)


def main():
    try:
        text = work_state()
    except Exception:
        return
    if not text:
        return
    if len(text) > CAP:
        text = text[:CAP].rstrip() + "\n...(truncated)"
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": text,
        }
    }))


if __name__ == "__main__":
    main()
