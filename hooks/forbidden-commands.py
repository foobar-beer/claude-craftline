#!/usr/bin/env python3
"""PreToolUse guard: deny a catastrophic shell command.

This blocks the handful of commands that are never a legitimate step and destroy a machine when they
run: a recursive-force delete of root, home or a system directory; a raw write to a disk device; making
a filesystem; a fork bomb; and a recursive chmod/chown of a system root. These are unambiguous, so the
decision is a hard deny rather than a prompt.

It splits the command on the shell separators and parses each part, so a dangerous command hidden after
`&&` or a pipe is still seen. It is deliberately narrow: a delete of a specific deep path, a dd to a
file, a scratch-directory wipe all pass. Reads the PreToolUse payload on stdin. On an unexpected
internal error it fails open through run_guard, which names the hook on stderr rather than passing in
silence.
"""
import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hookutil  # noqa: E402

HOME = os.path.expanduser("~")

# A target that names one of these (exactly, or with a trailing / or /*) makes a recursive delete or a
# recursive permission change catastrophic.
DANGER_ROOTS = {
    "/", "/*", "~", "~/", "$HOME", "${HOME}", HOME, HOME + "/",
    "/etc", "/usr", "/var", "/bin", "/sbin", "/lib", "/lib64", "/boot",
    "/dev", "/proc", "/sys", "/root", "/home", "/opt", "/srv", "/mnt",
}

FORK_BOMB_RE = re.compile(r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:")
DISK_DEV_RE = re.compile(r"/dev/(sd[a-z]|nvme\d+n\d+|vd[a-z]|hd[a-z]|disk\d+|mmcblk\d+)")

# Command prefixes that wrap the real command, so the real command name is not tokens[0] until they are
# stripped. Without this, "sudo rm -rf /" reads as the command "sudo" and slips through.
WRAPPERS = {"sudo", "doas", "nice", "nohup", "time", "command", "exec", "builtin",
            "ionice", "setsid", "stdbuf", "env", "nocorrect", "then", "do"}
WRAPPERS_TAKING_ARG = {"nice", "ionice", "timeout", "stdbuf"}
# Wrapper flags (sudo mainly) that consume the next token as their argument, e.g. "sudo -u root".
ARG_SHORT = set("ughpCrtUDT")
ARG_LONG = {"--user", "--group", "--host", "--prompt", "--role", "--type",
            "--close-from", "--chdir", "--command-timeout"}


def strip_wrappers(tokens):
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if re.match(r"^\w+=", t):  # leading FOO=bar environment assignment
            i += 1
            continue
        if t == "timeout" or t in WRAPPERS:
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):  # the wrapper's own flags
                flag = tokens[i]
                i += 1
                if flag.startswith("--"):
                    if "=" not in flag and flag in ARG_LONG and i < len(tokens):
                        i += 1  # "--user root"
                elif len(flag) == 2 and flag[1] in ARG_SHORT and i < len(tokens):
                    i += 1  # "-u root"
            if t in WRAPPERS_TAKING_ARG and i < len(tokens) and re.match(r"^\d", tokens[i]):
                i += 1  # a duration or priority argument
            continue
        break
    return tokens[i:]


def split_subcommands(command):
    # Split on the shell operators that start a new command; keep it simple and robust.
    return [p for p in re.split(r"&&|\|\||;|\||\bthen\b|\bdo\b|\n", command) if p.strip()]


def tokenize(part):
    try:
        return shlex.split(part, comments=False, posix=True)
    except Exception:
        return part.split()


def is_danger_target(tok):
    t = tok.rstrip("/")
    if tok in DANGER_ROOTS or t in DANGER_ROOTS or (t + "/") in DANGER_ROOTS:
        return True
    # a root with a wildcard: /, /etc, $HOME followed by /*
    if tok.endswith("/*") and tok[:-2] in DANGER_ROOTS:
        return True
    return False


def rm_is_lethal(tokens, cwd):
    if not tokens or os.path.basename(tokens[0]) != "rm":
        return False
    recursive = force = False
    operands = []
    for a in tokens[1:]:
        if a.startswith("--"):
            if a == "--recursive":
                recursive = True
            elif a == "--force":
                force = True
        elif a.startswith("-") and len(a) > 1:
            if "r" in a[1:].lower():
                recursive = True
            if "f" in a[1:]:
                force = True
        else:
            operands.append(a)
    if not (recursive and force):
        return False
    for op in operands:
        if is_danger_target(op):
            return True
        # a bare wildcard or current dir while sitting at a danger root
        if op in ("*", ".", "./", "..") and cwd and cwd.rstrip("/") in {r.rstrip("/") for r in DANGER_ROOTS}:
            return True
    return False


def chmod_chown_is_lethal(tokens):
    if not tokens or os.path.basename(tokens[0]) not in ("chmod", "chown"):
        return False
    recursive = any(
        a == "--recursive" or (a.startswith("-") and not a.startswith("--") and "R" in a[1:])
        for a in tokens[1:]
    )
    if not recursive:
        return False
    return any(is_danger_target(a) for a in tokens[1:] if not a.startswith("-"))


def dd_is_lethal(tokens):
    if not tokens or os.path.basename(tokens[0]) != "dd":
        return False
    return any(a.startswith("of=") and DISK_DEV_RE.search(a) for a in tokens[1:])


def mkfs_is_lethal(tokens):
    return bool(tokens) and os.path.basename(tokens[0]).startswith("mkfs")


def main():
    payload = json.load(sys.stdin)

    tool_input = payload.get("tool_input") or {}
    command = tool_input.get("command") or ""
    if not command.strip():
        sys.exit(0)
    cwd = payload.get("cwd") or ""

    if FORK_BOMB_RE.search(command):
        deny("a fork bomb", command)
    # a truncating redirect straight to a disk device
    for m in re.finditer(r">\s*(\S+)", command):
        if DISK_DEV_RE.search(m.group(1)):
            deny("a redirect that overwrites a disk device", command)

    for part in split_subcommands(command):
        tokens = strip_wrappers(tokenize(part))
        if rm_is_lethal(tokens, cwd):
            deny("a recursive, forced delete of root, home or a system directory", command)
        if chmod_chown_is_lethal(tokens):
            deny("a recursive permission change on a system root", command)
        if dd_is_lethal(tokens):
            deny("a raw write to a disk device with dd", command)
        if mkfs_is_lethal(tokens):
            deny("making a filesystem (mkfs), which destroys the target", command)

    sys.exit(0)


def deny(what, command):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"Blocked: this command contains {what}, which is destructive and never a legitimate "
                f"step.\n\n  {command.strip()[:300]}\n\n"
                "If you truly need an operation like this, do it yourself outside the agent."
            ),
        }
    }))
    sys.exit(0)


if __name__ == "__main__":
    hookutil.run_guard("forbidden-commands", main)
