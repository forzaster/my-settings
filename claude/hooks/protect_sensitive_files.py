#!/usr/bin/env python3
"""PreToolUse hook that blocks access to sensitive files.

Claude Code streams a JSON payload describing the pending tool call on stdin.
This hook inspects the target file (Read/Edit/Write/...) or the shell command
(Bash) and denies the call when it touches a sensitive path such as ``.env``,
private keys, ``.ssh/`` or credential stores.

Why a hook instead of only ``permissions.deny``:
  * ``deny`` rules have historically had bugs where ``.env`` stayed readable.
  * ``deny`` only guards the ``Read`` tool, so ``cat .env`` via Bash slips
    through. This hook inspects Bash commands as well.

Exit protocol (see the Claude Code hooks docs):
  * exit 0 with no output  -> allow, fall through to the normal permission flow
  * JSON on stdout with ``permissionDecision: "deny"`` -> block the tool call

The hook fails open: any unexpected error exits 0 so that a bug here never
bricks the session. It is a safety net, not the only line of defence.
"""

import json
import os
import re
import sys

# Filename / path fragments that must never be read, edited or written.
# Matched case-insensitively against the full path and against each path
# component's basename.
SENSITIVE_PATTERNS = [
    r"(^|/)\.env$",                 # .env
    r"(^|/)\.env\.[^/]+$",          # .env.local, .env.production, ...
    r"\.pem$",                       # certificates / private keys
    r"\.key$",                       # private keys
    r"\.p12$",
    r"\.pfx$",
    r"\.keystore$",
    r"(^|/)id_rsa$",
    r"(^|/)id_dsa$",
    r"(^|/)id_ecdsa$",
    r"(^|/)id_ed25519$",
    r"(^|/)\.ssh/",                  # anything under an .ssh directory
    r"(^|/)\.aws/",                  # AWS credentials / config
    r"(^|/)\.gnupg/",
    r"(^|/)secrets?/",               # secret/ or secrets/ directories
    r"(^|/)\.credentials\.json$",    # ~/.claude/.credentials.json
    r"(^|/)\.claude\.json$",         # ~/.claude.json
    r"(^|/)\.netrc$",
    r"(^|/)\.npmrc$",
    r"(^|/)\.pypirc$",
    r"(^|/)\.git-credentials$",
    r"(^|/)credentials$",            # e.g. ~/.aws/credentials, gcloud creds
]

COMPILED = [re.compile(p, re.IGNORECASE) for p in SENSITIVE_PATTERNS]

# Tools whose file argument should be checked.
FILE_TOOLS = {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "NotebookRead"}


def is_sensitive(text: str) -> bool:
    """Return True if any sensitive pattern matches the given path/command."""
    if not text:
        return False
    candidates = [text, os.path.expanduser(text)]
    return any(rx.search(c) for c in candidates for rx in COMPILED)


def extract_file_path(tool_input: dict) -> str:
    """Best-effort extraction of the file path from a tool input payload."""
    for key in ("file_path", "path", "notebook_path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def deny(reason: str) -> None:
    """Emit a deny decision and exit."""
    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    print(json.dumps(output))
    sys.exit(0)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        # Malformed input: fail open so we never block a session on a parse bug.
        sys.exit(0)

    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {}) or {}

    if tool_name in FILE_TOOLS:
        target = extract_file_path(tool_input)
        if is_sensitive(target):
            deny(
                f"Blocked by protect_sensitive_files hook: '{target}' looks like "
                "a sensitive file (secret, key, or credential). Reading or "
                "modifying it is not allowed."
            )

    elif tool_name == "Bash":
        command = tool_input.get("command", "")
        if is_sensitive(command):
            deny(
                "Blocked by protect_sensitive_files hook: the command references a "
                "sensitive path (secret, key, or credential). Refusing to run it "
                "to avoid leaking secrets into the conversation."
            )

    # Nothing matched: allow the normal permission flow to proceed.
    sys.exit(0)


if __name__ == "__main__":
    main()
