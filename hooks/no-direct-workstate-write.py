#!/usr/bin/env python3
"""PreToolUse guard: no direct Cypher write to the work-state labels.

The work-state layer's integrity rests on `wf` being the only writer: DONE and DEFERRED are reachable
only through `wf done` and `wf defer`, which check evidence, a cross-model review and an approved
escalation. A direct Cypher write (`neoize query "... SET t.state='DONE'"`, `cypher-shell`, `docker exec
... cypher-shell`) would walk straight past that, so this blocks a write clause aimed at a work-state
label and points back at the CLI.

It only inspects the agent's own Bash commands. `wf` reaches the database through its own subprocess,
which this hook never sees, so the legitimate path is untouched. Schema operations (CREATE CONSTRAINT /
INDEX, as `wf migrate` makes) are allowed, and a read is allowed: only a mutation is blocked.

Reads the PreToolUse payload on stdin, writes a permission decision on stdout. On an unexpected internal
error it fails open through run_guard, which names the hook on stderr rather than passing in silence.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hookutil  # noqa: E402

# The work-state labels, mirroring templates/workstate.schema.json in the neoize plugin.
WORKSTATE_LABELS = [
    'Stream', 'Task', 'AcceptanceCriterion', 'Evidence', 'Review', 'Deferral',
    'Escalation', 'Blocker', 'Contract', 'Release', 'Session', 'UsageSample',
]

# A command that runs Cypher against the graph outside wf.
CYPHER_INVOCATION = (r'\bneoize\s+query\b', r'\bcypher-shell\b')
WRITE_CLAUSE = re.compile(r'\b(MERGE|CREATE|SET|DELETE|REMOVE|DETACH\s+DELETE)\b', re.I)
LABEL_REF = re.compile(r':(' + '|'.join(WORKSTATE_LABELS) + r')\b')
SCHEMA_OP = re.compile(r'\b(CONSTRAINT|INDEX)\b', re.I)


def allow():
    sys.exit(0)


def deny(reason):
    print(json.dumps({
        'hookSpecificOutput': {
            'hookEventName': 'PreToolUse',
            'permissionDecision': 'deny',
            'permissionDecisionReason': reason,
        }
    }))
    sys.exit(0)


def main():
    payload = json.load(sys.stdin)

    cmd = (payload.get('tool_input') or {}).get('command') or ''
    if not any(re.search(p, cmd, re.I) for p in CYPHER_INVOCATION):
        allow()
    if SCHEMA_OP.search(cmd):
        allow()  # constraint / index work, as wf migrate does, is not a data write
    if not WRITE_CLAUSE.search(cmd):
        allow()  # a read is fine
    m = LABEL_REF.search(cmd)
    if not m:
        allow()

    deny(
        f'Blocked: this is a direct Cypher write to the work-state label :{m.group(1)}. The work-state '
        'graph has one sanctioned writer, the wf CLI, because DONE and DEFERRED are gated (evidence, a '
        'cross-model review, an approved escalation). Writing the label directly walks past that gate.\n\n'
        'Use the wf CLI or the wf_* tools: wf start / submit / done / defer / block / escalate. '
        'To read the graph, use read_neo4j_cypher or a plain MATCH.'
    )


if __name__ == '__main__':
    hookutil.run_guard('no-direct-workstate-write', main)
