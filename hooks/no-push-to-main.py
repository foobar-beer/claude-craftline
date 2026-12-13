#!/usr/bin/env python3
"""PreToolUse guard: a push to main or master asks for confirmation first.

The standing rule is branch and PR by default, a direct push to main only when explicitly asked. Warn
only gets ignored, a hard block stops the legitimate "when asked" case, so this surfaces a confirmation
(`permissionDecision: ask`): the push proceeds when a human approves it and does not when nobody does.

Handles the implicit case: a bare `git push` on a checkout standing on main is still a push to main, so
the branch is resolved when no refspec is given. A tag push (the release path, `git push origin v1.5.0`
or `--tags`) is never gated.

Reads the PreToolUse payload on stdin, writes a permission decision on stdout. On an unexpected internal
error it fails open through run_guard, which names the hook on stderr rather than passing in silence.
"""
import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hookutil  # noqa: E402

PROTECTED = {'main', 'master'}


def allow():
    sys.exit(0)


def ask(reason):
    print(json.dumps({
        'hookSpecificOutput': {
            'hookEventName': 'PreToolUse',
            'permissionDecision': 'ask',
            'permissionDecisionReason': reason,
        }
    }))
    sys.exit(0)


def current_branch(repo_dir):
    try:
        out = subprocess.run(
            ['git', '-C', repo_dir, 'symbolic-ref', '--quiet', '--short', 'HEAD'],
            capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip() or None
    except Exception:
        return None


def main():
    payload = json.load(sys.stdin)

    cmd = (payload.get('tool_input') or {}).get('command') or ''
    if not re.search(r'\bgit\b.*\bpush\b', cmd):
        allow()

    try:
        tokens = shlex.split(cmd)
    except ValueError:
        tokens = cmd.split()

    repo_dir = payload.get('cwd') or os.getcwd()
    if '-C' in tokens:
        i = tokens.index('-C')
        if i + 1 < len(tokens):
            repo_dir = tokens[i + 1]

    try:
        after = tokens[tokens.index('push') + 1:]
    except ValueError:
        after = []
    refspecs = [t for t in after if not t.startswith('-')]
    if refspecs:
        refspecs = refspecs[1:]  # drop the remote name

    if not refspecs and '--tags' in tokens:
        allow()  # moves tags only, never a branch

    targets = []
    for spec in refspecs:
        if spec.startswith('refs/tags/') or re.match(r'^v?\d+\.\d+', spec):
            continue  # a tag push is the release path, leave it alone
        targets.append(spec.split(':')[-1].removeprefix('refs/heads/'))

    if not refspecs:
        # Bare `git push` / `git push origin`: the branch currently checked out.
        branch = current_branch(repo_dir)
        if branch:
            targets = [branch]

    hit = next((t for t in targets if t in PROTECTED), None)
    if hit is None:
        allow()

    repo = os.path.basename(repo_dir.rstrip('/')) or repo_dir
    ask(
        f'Confirm: this pushes to "{hit}" in {repo}. The default is a feature branch and a PR; a push '
        'straight to main is only for when that is genuinely the right call and you have said so. '
        'Approve if you meant it, otherwise push a branch and open a PR instead.'
    )


if __name__ == '__main__':
    hookutil.run_guard('no-push-to-main', main)
