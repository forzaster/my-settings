#!/usr/bin/env bash
# Scan a directory (default: ~/.claude) for strings that look like secrets.
# Prints the paths of files that contain a likely API key, token, or password.
#
# Usage:
#   ./audit.sh                 # scan ~/.claude
#   ./audit.sh /path/to/dir    # scan a custom directory
#
# Exit status: 0 if nothing suspicious was found, 1 if potential secrets exist.
set -euo pipefail

target="${1:-$HOME/.claude}"

if [[ ! -e "$target" ]]; then
  echo "audit: target does not exist: $target" >&2
  exit 2
fi

# -I : skip binary files, -l : list matching file names only, -E : extended regex.
pattern='sk-ant-|api[_-]?key|secret[_-]?key|password|-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}'

matches="$(grep -rIlE "$pattern" "$target" 2>/dev/null || true)"

if [[ -n "$matches" ]]; then
  echo "Potential secrets found in:"
  echo "$matches"
  exit 1
fi

echo "No obvious secrets found in $target"
