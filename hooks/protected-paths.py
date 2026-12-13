#!/usr/bin/env python3
"""PreToolUse guard: ask before writing to a secret or key file.

Credential and key material (private keys, .ssh, .aws, .gnupg, .env, rclone config, keyrings) should
almost never be written by an agent, and overwriting a private key is destructive. This does not hard
block the rare legitimate edit; it surfaces a confirmation, so an unintended write to a sensitive
location cannot land silently. Covers Write, Edit and MultiEdit by the target path alone.

Reads the PreToolUse payload on stdin. On an unexpected internal error it fails open through run_guard,
which names the hook on stderr rather than passing in silence.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hookutil  # noqa: E402

# A path containing one of these segments is secret by location.
SECRET_DIR_MARKERS = (
    "/.ssh/", "/.aws/", "/.gnupg/", "/.config/rclone/",
    "/.local/share/keyrings/", "/.gnome2/keyrings/", "/.password-store/",
)

# Exact basenames that hold credentials.
SECRET_BASENAMES = {
    ".netrc", ".pgpass", ".npmrc", ".pypirc", ".dockercfg",
    "credentials", "credentials.json", "secrets.json", ".htpasswd",
}

# Extensions that are key material.
KEY_EXTS = (".pem", ".key", ".p12", ".pfx", ".keystore", ".jks", ".gpg", ".asc")

# A private SSH key basename (the .pub counterpart is public and not guarded).
PRIVATE_KEY_RE = re.compile(r"^id_(rsa|ed25519|ecdsa|dsa)$")


def is_protected(path):
    norm = path.replace("\\", "/")
    if any(m in norm for m in SECRET_DIR_MARKERS):
        return True
    base = os.path.basename(norm)
    if base in SECRET_BASENAMES:
        return True
    if base == ".env" or base.startswith(".env."):
        return True
    if base == "config.json" and "/.docker/" in norm:
        return True
    if PRIVATE_KEY_RE.match(base):
        return True
    if base.endswith(KEY_EXTS):
        return True
    return False


def main():
    payload = json.load(sys.stdin)

    tool_input = payload.get("tool_input") or {}
    path = tool_input.get("file_path") or ""
    if not path or not is_protected(path):
        sys.exit(0)

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": (
                f"{path} looks like a secret or key file. Writing one is rarely intended and overwriting "
                "a private key is destructive, so confirm this is deliberate before it lands. If you only "
                "need to read a credential, do not write the file at all."
            ),
        }
    }))
    sys.exit(0)


if __name__ == "__main__":
    hookutil.run_guard("protected-paths", main)
