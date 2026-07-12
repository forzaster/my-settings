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

Bash coverage and its limits:
  * Directory-style secrets (``.ssh/``, ``.aws/`` ...) are matched anywhere in
    the command line, so ``cat ~/.ssh/id_rsa`` is blocked.
  * File-name secrets are matched against each shell token *and* against
    substrings pulled out of quotes, so inline interpreter code such as
    ``python -c "print(open('.env').read())"`` or ``uv run -c "..."`` is
    blocked too.
  * A hook only sees the command STRING, so it cannot know that
    ``uv run leak.py`` or ``python script.py`` will read a secret at runtime
    when the filename lives inside the script rather than on the command line.
    That residual risk is covered by OS permissions and sandboxing, not here.

Outbound / exfiltration guard (the "exit"):
  * Protecting the read side is not enough -- a secret that has been read can
    still be sent out. This hook also inspects Bash commands for two things:
      - Outright secret exposure (``env``/``printenv`` dumps, ``echo $API_KEY``)
        -> denied.
      - Data leaving the machine (``curl --data``, ``wget --post-file``, ``nc``,
        ``scp``/``sftp`` ...) -> asked, so a human confirms. Plain ``curl``
        GETs and downloads are left alone to avoid friction.

Exit protocol (see the Claude Code hooks docs):
  * exit 0 with no output  -> allow, fall through to the normal permission flow
  * JSON on stdout with ``permissionDecision: "deny"`` -> block the tool call
  * JSON on stdout with ``permissionDecision: "ask"``  -> prompt the human

The hook fails open: any unexpected error exits 0 so that a bug here never
bricks the session. It is a safety net, not the only line of defence.
"""

import json
import os
import re
import shlex
import sys

# Directory-style secrets: match anywhere in a path or command line. These have
# no end anchor, so ``/.ssh/`` matches even in the middle of ``cat ~/.ssh/id``.
DIR_PATTERNS = [
    r"(^|/)\.ssh/",                  # anything under an .ssh directory
    r"(^|/)\.aws/",                  # AWS credentials / config
    r"(^|/)\.gnupg/",
    r"(^|/)secrets?/",               # secret/ or secrets/ directories
]

# File-name secrets: match a whole filename (end-anchored). For file tools the
# tool's path is tested directly; for Bash each token/quoted substring is tested.
FILE_PATTERNS = [
    r"(^|/)\.env$",                  # .env
    r"(^|/)\.env\.[^/]+$",           # .env.local, .env.production, ...
    r"\.pem$",                        # certificates / private keys
    r"\.key$",                        # private keys
    r"\.p12$",
    r"\.pfx$",
    r"\.keystore$",
    r"(^|/)id_rsa$",
    r"(^|/)id_dsa$",
    r"(^|/)id_ecdsa$",
    r"(^|/)id_ed25519$",
    r"(^|/)\.credentials\.json$",    # ~/.claude/.credentials.json
    r"(^|/)\.claude\.json$",         # ~/.claude.json
    r"(^|/)\.netrc$",
    r"(^|/)\.npmrc$",
    r"(^|/)\.pypirc$",
    r"(^|/)\.git-credentials$",
    r"(^|/)credentials$",            # e.g. ~/.aws/credentials, gcloud creds
]

COMPILED_DIR = [re.compile(p, re.IGNORECASE) for p in DIR_PATTERNS]
COMPILED_FILE = [re.compile(p, re.IGNORECASE) for p in FILE_PATTERNS]
COMPILED_ALL = COMPILED_DIR + COMPILED_FILE

# --- Outbound / exfiltration guard -------------------------------------------
# Bash commands that dump secrets outright -> deny.
EXFIL_DENY = [
    # `env` / `printenv` used to dump the whole environment (bare, or piped /
    # redirected). `env FOO=bar cmd` and `/usr/bin/env python` are NOT matched.
    re.compile(r"(^|[|&;]\s*)(printenv|env)(\s*$|\s*[|>])", re.IGNORECASE),
    re.compile(r"\bexport\s+-p\b", re.IGNORECASE),
    # echo/printf of a key-like environment variable.
    re.compile(
        r"\b(echo|printf)\b[^\n]*\$\{?[A-Za-z_]*"
        r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|APIKEY|CREDENTIAL)S?\b",
        re.IGNORECASE,
    ),
]

# Bash commands that can send data off the machine -> ask (human confirms).
# Plain `curl URL` GETs and downloads are intentionally left alone.
EXFIL_ASK = [
    re.compile(
        r"\bcurl\b[^\n]*(--data\b|--data-binary\b|--data-raw\b|--data-urlencode\b"
        r"|-d\b|--form\b|-F\b|--upload-file\b|-T\b|-X\s*(POST|PUT|PATCH))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bwget\b[^\n]*(--post-data\b|--post-file\b|--body-data\b|--body-file\b)",
        re.IGNORECASE,
    ),
    re.compile(r"\b(nc|ncat|netcat)\b", re.IGNORECASE),
    re.compile(r"\b(scp|sftp)\b", re.IGNORECASE),
    re.compile(r"\brsync\b[^\n]*(@[\w.-]+:|::)", re.IGNORECASE),
]

# Tools whose file argument should be checked.
FILE_TOOLS = {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "NotebookRead"}


def _candidates(text: str):
    """The raw text plus its ~-expanded form, so ``~/.env`` is checked too."""
    return (text, os.path.expanduser(text))


def path_is_sensitive(path: str) -> bool:
    """True if a file path (from a file tool) points at a sensitive file."""
    if not path:
        return False
    return any(rx.search(c) for c in _candidates(path) for rx in COMPILED_ALL)


def _bash_tokens(command: str):
    """Break a shell command into candidate file tokens.

    Beyond plain shell splitting, this also harvests substrings wrapped in
    single or double quotes so that a filename embedded in inline interpreter
    code (``python -c "open('.env')"``) is exposed as its own token.
    """
    tokens = []
    try:
        tokens.extend(shlex.split(command))
    except ValueError:
        tokens.extend(command.split())
    # Extract each quote style separately so nested quotes (double wrapping
    # single, or vice versa) still yield the inner filename.
    tokens.extend(re.findall(r"'([^']*)'", command))
    tokens.extend(re.findall(r'"([^"]*)"', command))
    return tokens


def command_is_sensitive(command: str) -> bool:
    """True if a Bash command reads/writes a sensitive path."""
    if not command:
        return False
    # Directory-style secrets can appear anywhere on the command line.
    for rx in COMPILED_DIR:
        if any(rx.search(c) for c in _candidates(command)):
            return True
    # File-name secrets: test each token (and quoted substring) precisely.
    for token in _bash_tokens(command):
        if any(rx.search(c) for c in _candidates(token) for rx in COMPILED_FILE):
            return True
    return False


def exfiltration_decision(command: str):
    """Classify a Bash command for the outbound guard.

    Returns ``("deny", reason)`` for an outright secret dump, ``("ask", reason)``
    for a command that can send data off the machine, or ``(None, None)``.
    """
    if not command:
        return None, None
    for rx in EXFIL_DENY:
        if rx.search(command):
            return "deny", (
                "Blocked by protect_sensitive_files hook: the command dumps "
                "environment variables or a key/token, which would expose "
                "secrets. Refusing to run it."
            )
    for rx in EXFIL_ASK:
        if rx.search(command):
            return "ask", (
                "protect_sensitive_files hook: this command can send data off "
                "the machine (outbound upload). Confirm it is not exfiltrating "
                "secrets before allowing it."
            )
    return None, None


def extract_file_path(tool_input: dict) -> str:
    """Best-effort extraction of the file path from a tool input payload."""
    for key in ("file_path", "path", "notebook_path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _emit(decision: str, reason: str) -> None:
    """Emit a permission decision ("deny"/"ask") and exit."""
    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }
    }
    print(json.dumps(output))
    sys.exit(0)


def deny(reason: str) -> None:
    """Emit a deny decision and exit."""
    _emit("deny", reason)


def ask(reason: str) -> None:
    """Emit an ask decision (prompt the human) and exit."""
    _emit("ask", reason)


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
        if path_is_sensitive(target):
            deny(
                f"Blocked by protect_sensitive_files hook: '{target}' looks like "
                "a sensitive file (secret, key, or credential). Reading or "
                "modifying it is not allowed."
            )

    elif tool_name == "Bash":
        command = tool_input.get("command", "")
        # Reading a secret path is a hard deny (highest priority: deny > ask).
        if command_is_sensitive(command):
            deny(
                "Blocked by protect_sensitive_files hook: the command references a "
                "sensitive path (secret, key, or credential). Refusing to run it "
                "to avoid leaking secrets into the conversation."
            )
        # Outbound guard: deny outright secret dumps, ask on data that leaves.
        decision, reason = exfiltration_decision(command)
        if decision == "deny":
            deny(reason)
        elif decision == "ask":
            ask(reason)

    # Nothing matched: allow the normal permission flow to proceed.
    sys.exit(0)


if __name__ == "__main__":
    main()
