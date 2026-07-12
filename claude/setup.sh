#!/usr/bin/env bash
# Install the recommended Claude Code security setup into ~/.claude.
#
# What this does:
#   1. Tightens filesystem permissions on ~/.claude and credential files.
#   2. Installs the PreToolUse hook (protect_sensitive_files.py).
#   3. Reports how to wire up settings.json (it does NOT overwrite an existing
#      one, so your current config is never clobbered).
#
# Safe to run repeatedly. It never deletes or overwrites your settings.json.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"

echo "==> Using Claude config directory: $CLAUDE_DIR"
mkdir -p "$CLAUDE_DIR/hooks"

# 1. OS permissions -----------------------------------------------------------
echo "==> Tightening filesystem permissions"
chmod 700 "$CLAUDE_DIR"
[[ -f "$CLAUDE_DIR/.credentials.json" ]] && chmod 600 "$CLAUDE_DIR/.credentials.json"
[[ -f "$HOME/.claude.json" ]] && chmod 600 "$HOME/.claude.json"

# 2. Hook ---------------------------------------------------------------------
echo "==> Installing PreToolUse hook"
install -m 700 "$SCRIPT_DIR/hooks/protect_sensitive_files.py" \
  "$CLAUDE_DIR/hooks/protect_sensitive_files.py"

# 3. settings.json ------------------------------------------------------------
if [[ -f "$CLAUDE_DIR/settings.json" ]]; then
  echo "==> $CLAUDE_DIR/settings.json already exists — NOT overwriting."
  echo "    Merge the 'permissions.deny' and 'hooks.PreToolUse' entries from"
  echo "    $SCRIPT_DIR/settings.json into it by hand."
else
  echo "==> No settings.json found — installing the sample"
  install -m 600 "$SCRIPT_DIR/settings.json" "$CLAUDE_DIR/settings.json"
fi

echo
echo "Done. Next steps:"
echo "  - Append security-guidelines.md to $CLAUDE_DIR/CLAUDE.md"
echo "  - Run ./audit.sh to scan for any secrets already on disk"
