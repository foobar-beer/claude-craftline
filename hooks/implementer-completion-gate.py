#!/usr/bin/env python3
"""SubagentStop nudge for the implementer agent.

The real wall on DONE is the wf CLI, which refuses a task that is not IN_REVIEW with satisfying
evidence and a cross-model pass. This hook is the nudge in front of that wall: it keeps an implementer
from quietly stopping while its task is still mid-flight. If a task is IN_PROGRESS when the implementer
ends, the hook blocks the stop and tells it to finish the task (record evidence per criterion, then
wf submit so a different model reviews it), park it (wf block) or escalate (wf escalate). It never lets
scope be dropped in silence.

It fails OPEN: no graph, no docker or a slow query never traps the subagent (the query helper returns
None and the stop is allowed). An unexpected internal error fails open too, through run_guard, which
names the hook on stderr so a broken gate is loud rather than a silent pass. It respects stop_hook_active,
so it cannot loop past the continuation cap.

Matched in hooks.json to ^craftline:implementer$ on SubagentStop, so it runs only when the
implementer subagent stops. The task id is not a SubagentStop stdin field, so the hook reads the state
from the graph: an IN_PROGRESS task for this product is work the implementer has not handed off.

Connection and product resolve the same way as the neoize hooks: the plugin's configured options
(CLAUDE_PLUGIN_OPTION_NEO4J_*), then a hand-set NEOIZE_NEO4J_* / NEOIZE_PRODUCT, then the local default.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hookutil  # noqa: E402


def _conf(key, legacy_env, default):
    return (os.environ.get("CLAUDE_PLUGIN_OPTION_" + key)
            or os.environ.get(legacy_env)
            or default)


CONTAINER = _conf("NEO4J_CONTAINER", "NEOIZE_NEO4J_CONTAINER", "neoize-neo4j")
USER = _conf("NEO4J_USER", "NEOIZE_NEO4J_USER", "neo4j")
PASSWORD = _conf("NEO4J_PASSWORD", "NEOIZE_NEO4J_PASSWORD", "neoize-local")
SHARED = "shared"


def _product():
    env = os.environ.get("NEOIZE_PRODUCT")
    if env:
        return env
    for base in (os.environ.get("CLAUDE_PROJECT_DIR"), os.getcwd()):
        if not base:
            continue
        try:
            p = json.load(open(os.path.join(base, ".neoize", "project.json"),
                               encoding="utf-8")).get("product")
            if p:
                return p
        except Exception:
            pass
    proj = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        top = subprocess.run(["git", "-C", proj, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, check=False).stdout.strip()
        if top:
            return os.path.basename(top)
    except Exception:
        pass
    return os.path.basename(os.path.abspath(proj))


def in_progress_tasks():
    """IN_PROGRESS tasks for this product as 'id  title' lines, or None if the graph is unreachable.
    Empty list means nothing is mid-flight."""
    cur = _product()
    products = [SHARED] if cur == SHARED else [SHARED, cur]
    query = ("MATCH (t:Task) WHERE t.product IN $products AND t.state='IN_PROGRESS' "
             "RETURN t.id + '  ' + coalesce(t.title,'') AS row ORDER BY t.id")
    try:
        out = subprocess.run(
            ["docker", "exec", "-i", CONTAINER, "cypher-shell",
             "-u", USER, "-p", PASSWORD, "--format", "plain",
             "--param", f"products => {json.dumps(products)}"],
            input=query, text=True, capture_output=True, timeout=8,
        )
    except Exception:
        return None
    if out.returncode != 0:
        return None
    rows = []
    for line in out.stdout.strip().splitlines():
        t = line.strip().strip('"')
        if t and t != "row":
            rows.append(t)
    return rows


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
