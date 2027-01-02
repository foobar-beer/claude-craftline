#!/usr/bin/env python3
"""PreToolUse guard: no direct Cypher write to the work-state labels.

The work-state layer's integrity rests on `wf` being the only writer: DONE and DEFERRED are reachable
only through `wf done` and `wf defer`, which check evidence, a cross-model review and an approved
escalation. A direct Cypher write (`neoize query "... SET t.state='DONE'"`, a request piped into `neoize
api`, `cypher-shell`, `docker exec ... cypher-shell`) would walk straight past that, so this blocks a write
clause aimed at a work-state label and points back at the CLI.

It only inspects the agent's own Bash commands. `wf` reaches the database through its own subprocess,
which this hook never sees, so the legitimate path is untouched. A read is allowed and so are schema
operations (CREATE CONSTRAINT / INDEX, as `wf migrate` makes). A write clause counts by its Cypher shape, so
`set -e` is none. The text of a quoted value is ignored when the value stands after a sign or word such as
`:`, `=` or CONTAINS and has no parentheses. All other text in the command is checked.

Reads the PreToolUse payload on stdin, writes a permission decision on stdout. On an unexpected internal
error it fails open through run_guard, which names the hook on stderr rather than passing in silence.
"""
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(_HERE, "..", "lib"), os.path.join(_HERE, "..", "scripts")]
import hookutil  # noqa: E402

# A command that runs Cypher against the graph outside wf.
CYPHER_INVOCATION = (r'\bneoize\s+query\b', r'\bneoize["\']?\s+api\b', r'\bcypher-shell\b')
# A quoted value such as the id in {id:'wfb-neoize-remove'}, known by what stands before it. It is emptied
# before the check, so its text never counts. A run with a parenthesis stays, because it can be a whole query.
VALUE = re.compile(r"""([=~<>:(\[,+]|\b(?:CONTAINS|WITH|THEN|ELSE|RETURN))\s*"""
                   r"""('\\''|'"'"'|\\*["'])(?:(?!\2)(?:\\.|[^()\\]))*\2""", re.I | re.S)

# The write clauses by their Cypher shape, so `set -e` or CREATE INDEX is none. GAP also takes the literal \n
# of a JSON request.
GAP = r'(?:\s|\\[nrt\s])'
NAME = r'(?:\\?`[^`]+`|[^\W\d]\w*\b)'
TARGET = NAME + r'(?:\.' + NAME + r'|\[[^\]]*\])*'
LABEL = r':[\w`$\\]'
NEXT_CLAUSE = (r'(?:RETURN|WITH|SET|REMOVE|DELETE|DETACH|CREATE|MERGE|MATCH|OPTIONAL|CALL|FOREACH|UNWIND|UNION'
               r'|FINISH)\b')
WRITE_CLAUSE = re.compile(
    r'(?:(?<![\w.-])|(?<=\\[nrt]))(?:'
    rf'(?:CREATE|MERGE){GAP}*(?:{NAME}{GAP}*={GAP}*)?\('
    rf'|SET{GAP}+{TARGET}{GAP}*(?:\+?=|{LABEL})'
    rf'|REMOVE{GAP}+{NAME}(?:\.{NAME}|\[|{GAP}*{LABEL})'
    rf'|DELETE{GAP}+{TARGET}[ \t]*(?:$|[\n\\,;)}}\]"\'|]|//|{NEXT_CLAUSE})'
    r')', re.I)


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
    cmd = VALUE.sub(r"\1 ''", cmd)
    if not WRITE_CLAUSE.search(cmd):
        allow()  # a read is fine and so is constraint or index work
    import wfschema  # here, because only a command that gets this far needs the labels
    m = re.search(rf':(?:{NAME}\|)*\\?`?(' + '|'.join(wfschema.labels()) + r')\b', cmd)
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
