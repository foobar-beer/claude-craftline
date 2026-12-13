#!/usr/bin/env python3
"""SessionStart hook: inject the standing rules so they survive compaction and reach every session.

CLAUDE.md loads at startup but is dropped by compaction, and the standing rules are the exact context
that must not fall out when it does. This re-injects a concise digest of them at every session start,
most importantly after a compaction, so a rule is never advisory context that quietly expired.

Reads the SessionStart payload on stdin (source: startup, resume, clear, compact or fork), emits the
rules through hookSpecificOutput.additionalContext. Fails open: a missing file or any error injects
nothing and never blocks the session.
"""
import json
import os
import sys

RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "context", "standing-rules.md")
CAP = 9000  # keep well under the 10,000-char additionalContext limit


def main():
    try:
        json.load(sys.stdin)  # the payload is read and not otherwise needed
    except Exception:
        pass
    try:
        with open(RULES, encoding="utf-8") as fh:
            text = fh.read().strip()
    except Exception:
        sys.exit(0)
    if not text:
        sys.exit(0)
    if len(text) > CAP:
        text = text[:CAP].rstrip() + "\n...(truncated)"
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": text,
        }
    }))
    sys.exit(0)


if __name__ == "__main__":
    main()
