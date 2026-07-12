# claude

Recommended security hardening for Claude Code's `~/.claude` directory. The
goal is to keep API keys and other secrets from leaking into a conversation,
a commit, or an external service.

## Threat model

Claude Code can read files and run shell commands on your behalf. Two things
can go wrong:

1. A file with secrets (`.env`, a private key, `~/.claude/.credentials.json`)
   ends up in the conversation and is echoed back or sent somewhere.
2. A version-controlled dotfiles repo accidentally commits credentials or
   per-machine state.

No single control fully prevents this, so the setup below is **defence in
depth** — layered so that if one layer fails, another still holds.

## Defence layers (most reliable first)

| # | Layer | File | Notes |
|---|-------|------|-------|
| 1 | OS permissions | `setup.sh` | `chmod 700 ~/.claude`, `600` on credential files. The one control that does not depend on Claude Code behaving correctly. |
| 2 | PreToolUse hook | `hooks/protect_sensitive_files.py` | Inspects every Read/Edit/Write **and Bash** call, denies access to sensitive paths, and guards the exit too (denies secret/env dumps, asks before outbound uploads). The only layer that also catches `cat .env`. |
| 3 | `permissions.deny` | `settings.json` | Declarative deny rules. Useful but only guards the `Read` tool, and has had bugs — treat as a backstop, not the primary defence. |
| 4 | Prompt rules | `security-guidelines.md` | A "never do this" list for `~/.claude/CLAUDE.md`. Advisory, but sets expectations every session. |
| 5 | `.gitignore` | `gitignore.sample` | Keeps credentials and state out of a dotfiles repo. |
| 6 | Auditing | `audit.sh` | Greps for secrets already sitting on disk. |

Why the hook matters most among the software controls: `permissions.deny`
only applies to the `Read` tool, so a shell command like `cat ~/.env` bypasses
it entirely. The PreToolUse hook inspects Bash commands too, and blocks the
call before it runs. Permission rules are evaluated **deny → ask → allow**,
first match wins, so a deny always beats a broader allow.

## Files

| File | Description |
|------|-------------|
| `hooks/protect_sensitive_files.py` | PreToolUse hook. Reads the tool payload from stdin and denies access to `.env`, `*.pem`, `*.key`, `.ssh/`, `.aws/`, `secrets/`, credential stores, etc. Fails open on error so it can never brick a session. |
| `settings.json` | Sample `~/.claude/settings.json` that registers the hook and adds `permissions.deny` rules. |
| `security-guidelines.md` | A forbidden-actions list to append to `~/.claude/CLAUDE.md`. |
| `gitignore.sample` | Recommended `.gitignore` entries for a version-controlled `~/.claude`. |
| `setup.sh` | Applies OS permissions and installs the hook. Never overwrites an existing `settings.json`. |
| `audit.sh` | Scans a directory (default `~/.claude`) for likely secrets. |

## Install

```bash
# From this repository root:
./claude/setup.sh

# Then add the prompt rules and scan for existing secrets:
cat claude/security-guidelines.md   # copy the block into ~/.claude/CLAUDE.md
./claude/audit.sh
```

`setup.sh` is safe to run more than once. If you already have a
`~/.claude/settings.json`, it will not touch it — merge the `permissions.deny`
and `hooks.PreToolUse` entries from `settings.json` by hand.

## Verifying the hook

After installing, confirm the hook blocks a sensitive read:

```bash
echo '{"tool_name":"Read","tool_input":{"file_path":"/home/me/.env"}}' \
  | python3 ~/.claude/hooks/protect_sensitive_files.py
# -> prints a JSON deny decision

echo '{"tool_name":"Read","tool_input":{"file_path":"/home/me/notes.md"}}' \
  | python3 ~/.claude/hooks/protect_sensitive_files.py
# -> prints nothing, exit 0 (allowed)
```

## Home directory and the `~` question

`permissions.deny` globs are evaluated relative to the project directory, so
`**/.ssh/**` is not a dependable way to cover an absolute home path like
`~/.ssh/id_rsa`. Two things close that gap:

- The **hook** expands `~` and matches secret path fragments at any depth, so
  home-directory files (`~/.ssh/…`, `~/.aws/…`, `~/.env`) are blocked
  regardless of glob semantics. This is the layer to trust.
- `settings.json` also carries explicit `~/`-anchored deny rules
  (`Read(~/.ssh/**)`, `Read(~/.aws/**)`, …) as a backstop.

## Outbound guard (the "exit")

Blocking reads is only half the job — a secret that has been read can still be
sent out. The hook also inspects Bash commands for data leaving the machine:

- **Denied** — outright secret dumps: `env` / `printenv` (whole-environment
  dumps), `export -p`, and `echo $API_KEY` / `printf "%s" "$TOKEN"`.
- **Asked** — commands that can upload data, so a human confirms first:
  `curl --data` / `-F` / `-T` / `-X POST`, `wget --post-file`, `nc`,
  `scp`/`sftp`, and `rsync` to a remote host.

Everyday commands are intentionally left alone: `curl URL` GETs and `-o`
downloads, `wget file`, `env FOO=bar cmd`, `/usr/bin/env python`, `echo $HOME`,
`printenv PATH`, and local `rsync` all pass without a prompt.

## What the hook cannot do

A hook only sees the tool payload — for Bash, the command *string*. It cannot
inspect what a program does at runtime:

- Blocked: `cat ~/.env`, `python -c "print(open('.env').read())"` — the secret
  path appears on the command line (inline references in quotes are covered).
- **Not** blocked: `uv run leak.py` or `python script.py` where the filename
  lives inside the script. No command-line hook can see that. Rely on OS
  permissions and sandboxing for untrusted code.

## Caveats

- The hook and deny rules are pattern-based. They cover common secret files
  but are not exhaustive — keep secrets out of unusual locations too.
- `permissions.deny` behaviour has varied across Claude Code versions. Do not
  rely on it alone; the hook and OS permissions are the dependable layers.
- Optionally add `"Bash(curl:*)"` (and `wget`) to `permissions.deny` if you
  want to block outbound network commands entirely. It is left out of the
  sample because it is disruptive for everyday use.
