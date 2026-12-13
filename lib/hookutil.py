#!/usr/bin/env python3
"""Shared runner for the companion plugin's enforcement hooks (the PreToolUse guards and the
SubagentStop completion gate).

Every one of those hooks fails open on an unexpected internal error. A guard that crashes must never
brick the user's shell or trap a subagent, so a crash lets the tool call or the stop proceed. The hazard
in that default is a silent pass: a guard that was meant to block something slips because it broke with
no word, and nobody learns the guard is down. run_guard removes the silence without changing the
openness.

run_guard(name, main) runs a hook's main(). The hook signals its real decision by calling sys.exit: a
bare exit 0 to allow, or exit 0 after printing a deny / ask / block decision as JSON on stdout. Those
raise SystemExit, which is not an Exception, so they pass straight through this runner untouched. Any
OTHER exception is the crash path. It is caught, one named line is written to stderr, and the runner
exits 1.

Exit 1 is a non-blocking hook error in Claude Code: the tool call still proceeds (so the hook stays fail
open) and stderr is surfaced to the user (so the failure is loud). It is on purpose NOT an allow
decision. An allow would bypass the user's normal permission prompt for that tool; a crashed guard must
decline to block, not wave the tool through. Keep this module tiny and dependency-free so its own import
cannot be the thing that fails.
"""
import sys


def run_guard(name, main):
    try:
        main()
    except Exception as exc:  # SystemExit and KeyboardInterrupt are BaseException, so they pass through
        sys.stderr.write(
            f"[hook {name}] internal error, failing open (the tool was not blocked): "
            f"{type(exc).__name__}: {exc}\n"
        )
        sys.exit(1)
