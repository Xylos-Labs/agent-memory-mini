# agent-memory-mini

[![CI](https://github.com/Xylos-Labs/agent-memory-mini/actions/workflows/ci.yml/badge.svg)](https://github.com/Xylos-Labs/agent-memory-mini/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/Xylos-Labs/agent-memory-mini?style=flat)](https://github.com/Xylos-Labs/agent-memory-mini/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/Xylos-Labs/agent-memory-mini?style=flat)](https://github.com/Xylos-Labs/agent-memory-mini/network/members)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

Tiny file-based session memory for coding agents: remember, recall, list, summarise. No server, no API key, no GPU, no embeddings.

Built by [Xylos Labs](https://github.com/Xylos-Labs) as an open-source, reproducible project. The store is one JSONL file, one record per line, so you can read it, grep it, and back it up like any other file.

## Quick start

Install from PyPI:

```bash
pip install agent-memory-mini
```

Or install from source for development:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

```bash
# Create the store (optional: `remember` creates it on first use)
python -m agent_memory init

# Keep the store in a git repo and sync it to a remote (see Git-backed sync)
python -m agent_memory init --git --remote /path/to/remote.git
python -m agent_memory sync

# Clear all notes: preview first, then confirm (plain `init` never deletes notes)
python -m agent_memory init --force
python -m agent_memory init --force --yes

# Back up the store file to a UTC-timestamped copy in the same directory
python -m agent_memory backup

# List backups by modification time, newest first, with UTC dates and sizes
python -m agent_memory backups

# Preview cleanup by file modification time, then confirm deletion
python -m agent_memory backups --clean --older-than 30d
python -m agent_memory backups --clean --older-than 30d --yes

# Validate every line in the store file and report any corrupt records
python -m agent_memory doctor

# Save a note
python -m agent_memory remember "fixed login bug" --tags bug,auth
# {"id": "a1b2c3d4", "timestamp": "...", "session": "default",
#  "text": "fixed login bug", "tags": ["auth", "bug"]}
# Tags are normalized on remember: lowercased, stripped of surrounding
# whitespace, deduplicated and sorted, so --tags " Bug , AUTH ,bug" stores ["auth", "bug"].

# Saving the same text again within 24 hours prints a warning to stderr
# with the existing note id and when it was saved, but the note is still
# saved. Pass --no-duplicate-check to skip the warning. The comparison is
# exact text, case-insensitive, after trimming.
python -m agent_memory remember "fixed login bug" --tags bug
# warning: duplicate of a1b2c3d4 saved at 2026-12-05T02:00:00+00:00 (2 hours ago)

# Read one note back by id (full record as JSON), or just its text
python -m agent_memory show a1b2c3d4
python -m agent_memory show a1b2c3d4 --format text
# fixed login bug

# Read a note from standard input or assign a UTC date
printf '%s\n' "login review notes" | python -m agent_memory remember --stdin --tags auth --session auth
python -m agent_memory remember "login rollout" --date 2026-11-25 --tags auth --session auth

# Find it later by keyword (text + tags, best match first)
python -m agent_memory recall "login bug"

# A keyword of 3 or more letters also matches words it starts,
# so "log" finds login, logout and logs; "lo" matches nothing
python -m agent_memory recall "log"

# Match a phrase in note text, ignoring case (newest match first)
python -m agent_memory recall --exact "login bug"

# Tolerate a typo, or match a pattern in note text (ignoring case)
python -m agent_memory recall --fuzzy "logni bug"
python -m agent_memory recall --regex "bug #[0-9]+"

# Newest notes, or filtered
python -m agent_memory list --limit 10
python -m agent_memory list --tag bug
python -m agent_memory list --days 7
python -m agent_memory list --after 2026-11-01 --before 2026-11-30
python -m agent_memory list --reverse   # oldest first

# List sessions and their note counts
python -m agent_memory sessions
python -m agent_memory sessions --sort count   # most notes first, ties by name
python -m agent_memory sessions --sort name    # alphabetical

# Count notes, or only recent ones in one session or tag
python -m agent_memory count
python -m agent_memory count --days 7
python -m agent_memory count --session auth --tag bug

# Recall within one session or tag only
python -m agent_memory recall "login" --session auth
python -m agent_memory recall "login" --tag bug
python -m agent_memory recall "login" --days 7

# Sort recall by recency or filter by an inclusive UTC date range
python -m agent_memory recall "login" --sort recency
python -m agent_memory recall "login" --after 2026-11-01 --before 2026-11-30

# Save the recall result as JSON as well as printing it
python -m agent_memory recall "login" --out results.json

# Count tags across all sessions or in one session
python -m agent_memory tags
python -m agent_memory tags --session auth

# Export everything as CSV (or one session)
python -m agent_memory export --out notes.csv
python -m agent_memory export --session auth --out auth-notes.csv

# Export only notes from the last 30 days
python -m agent_memory export --days 30 --out recent-notes.csv

# Export only notes from one month, using an inclusive UTC date range
python -m agent_memory export --after 2026-11-01 --before 2026-11-30 --out november.csv

# Preserve record fields, including the tags array, as JSON Lines
python -m agent_memory export --format jsonl --out notes.jsonl

# Import notes back from a JSONL file (ids are regenerated, invalid lines are skipped)
python -m agent_memory import notes.jsonl
# Preview how many notes would import and which lines would be skipped, without writing
python -m agent_memory import notes.jsonl --dry-run

# Export a JSON array, or filter exported notes by tag
python -m agent_memory export --format json --out notes.json
python -m agent_memory export --tag auth --out auth-tagged.csv

# Export a markdown handoff brief for the next agent session
python -m agent_memory export --format handoff --out HANDOFF.md
# Covers the last 7 days by default; use --days 30 for a longer window
python -m agent_memory export --format handoff --days 30 --out HANDOFF.md

# Export only some CSV columns, in the order given
python -m agent_memory export --columns text,tags --out slim-notes.csv
# Export only notes having every listed tag
python -m agent_memory export --tags bug,auth --out bug-auth.csv

# Counts only, no invented content
python -m agent_memory summary --days 7
python -m agent_memory summary --session auth

# Print the result on one line for scripts (also available on recall and list)
python -m agent_memory summary --json

# Print the same counts as Markdown headings and bullet lists, for pasting
# into a README, issue, or daily note
python -m agent_memory summary --format markdown

# Show only the top three tags
python -m agent_memory summary --top 3

# Save the summary as JSON as well as printing it
python -m agent_memory summary --out summary.json

# Preview a date-based deletion without changing the store
python -m agent_memory forget --before 2026-11-30 --dry-run

# Preview deleting every note carrying a tag without changing the store
python -m agent_memory forget --tag old

# Delete every note carrying a tag
python -m agent_memory forget --tag old --yes

# Preview a note by unique ID prefix without deleting it
python -m agent_memory forget a1b2 --dry-run

# Delete by id (or unique prefix)
python -m agent_memory forget a1b2c3d4

# Preview deleting every note in one session, then confirm it
python -m agent_memory forget --session old
python -m agent_memory forget --session old --yes
# Update a note's text and/or tags by id (or unique prefix); id and timestamp are kept
python -m agent_memory edit a1b2c3d4 --text "fixed login bug properly"
python -m agent_memory edit a1b2 --tags bug,auth

# Preview compacting notes dated before a date (changes nothing)
python -m agent_memory compact --before 2026-01-01 --dry-run

# Summarise old notes into one note per session and archive the originals
python -m agent_memory compact --before 2026-01-01

# One summary note per tag instead, and remove the originals from the store
python -m agent_memory compact --before 2026-01-01 --group-by tag --delete-originals

# Record a decision with when it was received and when it takes effect
python -m agent_memory remember "5" --policy-key login.rate_limit --scope all
python -m agent_memory remember "3" --policy-key login.rate_limit --scope mobile \
  --effective-from 2026-12-12

# Ask what the limit was for mobile on Dec 11 (answer: 5, change not yet effective)
python -m agent_memory resolve login.rate_limit --at 2026-12-11 --scope mobile

# Ask what the limit was for mobile on Dec 12 (answer: 3, change now effective)
python -m agent_memory resolve login.rate_limit --at 2026-12-12 --scope mobile

# Proactively check whether two decision notes contradict each other
python -m agent_memory conflicts login.rate_limit
# lists each conflicting pair with both source ids and the overlap window
```

## Shell completion

Tab-complete subcommands and flags in bash and zsh:

```bash
agent-memory completion bash > ~/.bash_completion.d/agent-memory
agent-memory completion zsh > ~/.zsh/completions/_agent-memory
```

For zsh, make sure `~/.zsh/completions` is on your `fpath` before `compinit` runs, for example by adding `fpath=(~/.zsh/completions $fpath)` to `~/.zshrc`, then restart the shell. Only bash and zsh are supported; any other shell name prints an error and exits with code 2.

## MCP server

Expose the store to MCP clients (Claude Code and others) as tools, so an agent can call the memory directly instead of shelling out to the CLI:

```bash
agent-memory mcp
# JSON-RPC 2.0 on stdio; tools: remember, recall, resolve, list, summary
```

Point the client at `agent-memory mcp` (or `python -m agent_memory mcp`). It uses the same store as the CLI: pass `--store PATH` before `mcp`, set `AGENT_MEMORY_STORE`, or switch workspace with `workspace use`. Each tool mirrors its CLI command and returns the same JSON. Stdlib only, no new dependency. MCP is an open standard, so any MCP client works, not just Claude:

```bash
# Claude Code
claude mcp add agent-memory -- agent-memory mcp
```

```json
// Claude Desktop (~/.config/Claude/claude_desktop_config.json), Cursor (.cursor/mcp.json),
// Gemini CLI (~/.gemini/settings.json): under "mcpServers"
{
  "mcpServers": {
    "agent-memory": {
      "command": "agent-memory",
      "args": ["mcp"]
    }
  }
}
```

```json
// VS Code (.vscode/mcp.json): under "servers"
{
  "servers": {
    "agent-memory": {
      "command": "agent-memory",
      "args": ["mcp"]
    }
  }
}
```

## Git-backed sync

Memory should follow you across machines. Git is the sync transport, and history comes free:

```bash
# On the first machine: keep the store in a git repo, one commit per write
python -m agent_memory init --git --remote /path/to/remote.git
python -m agent_memory remember "decided: use sqlite for the prototype"
python -m agent_memory sync   # pulls, then pushes

# On the second machine: clone the store as .agent-memory and sync
git clone /path/to/remote.git .agent-memory
python -m agent_memory sync
```

The repo lives in the store's directory (`.agent-memory/` for the default store), and only the store file is ever committed, so a store inside a project repo never commits into that project. Every write commits: `remember`, `forget`, `init --force --yes`, and the MCP `remember` tool each create one commit. If a commit fails (for example git was removed after setup) the note is still saved and a warning is printed. `sync` commits any uncommitted store change, fetches `origin`, fast-forwards when one side is ahead, and when both sides added notes it merges them (notes are matched by id, a note deleted on one side stays deleted). If the same note was edited differently on both sides, sync stops with a clear conflict error naming the note id and leaves the local notes untouched, so nothing is silently overwritten; resolve it by hand with git and sync again. Without a remote, `sync` says so instead of failing obscurely. If `user.name` / `user.email` are not set anywhere, the store repo gets a local identity of `agent-memory` / `agent-memory@localhost` so auto-commits work out of the box. Git must be installed: without it, `init --git` and `sync` fail with a clear error. Stdlib only, no new dependency.

## How it works

**Store.** Default `.agent-memory/memory.jsonl` in the current directory. Override with `--store PATH`, `AGENT_MEMORY_STORE`, a workspace, or the config file (see below). Each record has `id`, `timestamp`, `session`, `text`, `tags`. See [STORE.md](STORE.md) for the full file format. `init --force` without `--yes` only previews how many notes would be cleared; add `--yes` to clear them. Plain `init` never deletes notes. With `init --git`, the store is git-backed: the repo lives in the store directory, every write commits, and `sync` pulls and pushes it (see Git-backed sync).
## Workspaces

One store per project, without passing `--store` every time:

```bash
agent-memory workspace add myproject --store ~/projects/myproject/.agent-memory/memory.jsonl
agent-memory workspace use myproject
agent-memory workspace list
#   default (.agent-memory/memory.jsonl)
# * myproject (/home/user/projects/myproject/.agent-memory/memory.jsonl)
agent-memory workspace use default
agent-memory workspace remove myproject
# Removed workspace myproject.
```

`workspace remove` only unregisters a workspace; it does not delete the store file. Switch to another workspace before removing the active one.

The current workspace is marked with `*`. Commands that use a store, such as `remember`, `recall`, `list`, and `mcp`, use the selected workspace's store unless you pass `--store PATH` or set `AGENT_MEMORY_STORE`. Switch back with `agent-memory workspace use default`. Re-adding a name updates its store. If `default` has no explicit store, commands fall back to the [config file](#config-file) and then the built-in path.

Workspace config lives in a small JSON file, `~/.config/agent-memory/workspaces.json` (override with `AGENT_MEMORY_WORKSPACES`):

```json
{"current": "myproject", "workspaces": {"myproject": {"store": "/home/user/projects/myproject/.agent-memory/memory.jsonl"}}}
```

Store precedence: `--store PATH`, then `AGENT_MEMORY_STORE`, then the current workspace's configured store, then the [config file](#config-file), then the built-in path (`.agent-memory/memory.jsonl`).

## Config file

Set the default store and session once, instead of repeating `--store` and `--session` on every command. Create `.agent-memory/config.json` in the project directory:

```json
{"store": ".agent-memory/memory.jsonl", "session": "work"}
```

A global config file, `~/.config/agent-memory/config.json`, works the same way when there is no project-local one; the project-local file wins per key when both exist, so a local `session` can sit on top of a global `store`. Point at a different config file with `AGENT_MEMORY_CONFIG`. Either key may be left out, and a missing config file means the defaults are unchanged.

Precedence for the store: `--store PATH` first, then `AGENT_MEMORY_STORE`, then the current workspace, then the config file, then the default path (`.agent-memory/memory.jsonl`). For the session, `--session` beats the config file, which beats the built-in default (`default` for `remember`, no filter for the commands that filter by session). A config file that is not valid JSON, or whose `store` or `session` is not a non-empty string, fails with a clear error and exit code 2.

Inspect the effective settings and update the config file from the CLI:

```bash
python -m agent_memory config show
python -m agent_memory config set session work
python -m agent_memory config set store ~/.local/share/agent-memory/memory.jsonl
```

## Terminal UI

Browse notes interactively instead of re-running one-shot commands:

```bash
agent-memory tui
```

| Key | Action |
| --- | ------ |
| Up/Down or j/k | Move the selection |
| Enter | View the selected note in full |
| / | Search (type to filter, Esc or Enter when done, Esc again clears) |
| a | Add a note (type the text, `#tag` words become tags, Enter saves) |
| d | Delete the selected note (y confirms, n cancels) |
| q | Quit (Esc goes back from a note) |

It uses the same store as the CLI: pass `--store PATH` before `tui`, or set `AGENT_MEMORY_STORE`. Stdlib curses only, no new dependency. Quitting restores the terminal; without an interactive terminal it exits with a clear error instead of hanging.

## How it works

**Store.** Default `.agent-memory/memory.jsonl` in the current directory. Override with `--store PATH`, `AGENT_MEMORY_STORE`, a workspace, or the config file (see above). Each record has `id`, `timestamp`, `session`, `text`, `tags`. See [STORE.md](STORE.md) for the full file format. `init --force` without `--yes` only previews how many notes would be cleared; add `--yes` to clear them. Plain `init` never deletes notes.

**List date range.** `--after` and `--before` include their boundary dates, using each note's UTC day. Use either flag alone or both together; they combine with the other filters before `--limit` and `--reverse`.

**Recall.** By default, score is how many query words appear in the text or tags, plus a recency bonus, so a recent note can outrank an older note with an equal keyword score; ties break newest first. A query word of 3 or more letters also matches a word it starts, so `log` finds `login`, `logout` and `logs`, while a shorter word such as `lo` must match exactly; at an equal score an exact match ranks above a prefix match. With `--exact`, the whole query must appear in the note text, ignoring case but preserving punctuation and whitespace. Tags do not count as phrase matches. Exact matches have equal scores and appear newest first with either `--sort` mode; an empty query lists newest notes. With `--fuzzy`, each query word scores 1 when it matches a word in the text or tags exactly or with a small typo (one edit, or two edits for words of 6 or more letters, where an insert, delete, substitute or swapped pair of letters each count as one edit; words shorter than 3 letters must match exactly). With `--regex`, the query is a regular expression searched over note text only, ignoring case; tags do not count, matches have equal scores and appear newest first, and an invalid pattern fails with a clear error and exit code 2. `--exact`, `--fuzzy` and `--regex` cannot be combined. All existing filters and `--limit` still apply. No embeddings, no LLM, so results are explainable and offline.

**Summary.** Counts by tag, by session and by UTC day for the last N days (default 7), plus the 5 newest notes. It never invents content. With `--format markdown` the same counts print as Markdown headings and bullet lists instead of JSON.

**Compact.** `compact --before DATE` summarises notes dated strictly before the date (a note dated on the date itself is kept) into one extractive summary note per session, or per tag with `--group-by tag`. Each summary note lists the note texts it covers and records their ids in its text and in a `compacted_from` field, and it carries the `compacted` tag. The originals are copied to an archive file next to the store (`memory.archive.jsonl` for the default store) and stay in the live store unless `--delete-originals` is passed, so nothing is lost either way. `--dry-run` prints what would be compacted and changes nothing.

**Resolve.** `resolve <policy_key>` answers "what did we know on this date, for this app, at that time?" A decision note carries `recorded_at` (set automatically when the note is stored, never changed by `remember --date`), `effective_from` (when it takes effect, defaults to `recorded_at`), an optional `valid_until`, a `scope` (`mobile`, `web`, or `all`), and an optional `supersedes` id. `resolve` only trusts notes with these fields, picks the applicable note with the latest `effective_from`, and returns its text plus `source_id`. `--as-of` limits the evidence to what was recorded by that time. If two applicable notes conflict it returns `ambiguous` with both notes; if none applies it returns `insufficient_evidence`.

## Recall history

Every successful `recall` (via CLI or MCP) appends an entry to `recall-history.jsonl` next to the effective `memory.jsonl` store, recording the timestamp, query, applied filters, and returned note IDs. History logging is append-only and best-effort: if writing the history file fails, `recall` still returns its results normally.

```bash
agent-memory history
# show the 20 most recent recall operations, newest first

agent-memory history --limit 10
# show at most 10 entries

agent-memory history --days 7
# restrict to the last 7 days

agent-memory history --days 7 --limit 10
# combine time window and limit
```

## Encryption

Notes can contain secrets and private decisions. Encrypt the store so it is safe to back up and sync:

```bash
agent-memory init --encrypt
# prompts for a passphrase (twice), store is encrypted from then on
agent-memory recall "login"
# prompts for the passphrase, then works as today
```

`encrypt` encrypts an existing plain store in place, and `decrypt` reverses it. Every command that reads or writes an encrypted store unlocks it the same way. For scripts, MCP clients and other non-interactive use, set `AGENT_MEMORY_PASSPHRASE` instead of prompting; the MCP server can only use that variable, because stdio is its protocol channel and it can never prompt. A wrong passphrase errors with exit code 2 and never changes the file. There is no passphrase recovery: lose it and the notes are unreadable.

How it works, in brief: PBKDF2-HMAC-SHA256 with 600,000 iterations derives separate encryption and authentication keys from the passphrase and a random salt; the notes are encrypted with HMAC-SHA256 in counter mode under a fresh random nonce, and authenticated with encrypt-then-MAC, verified before any decryption. This is a documented standard-library construction, not AES: Python's standard library has no AES, and this project has no runtime dependencies. See `src/agent_memory/crypto.py` for the construction and its limits, and [STORE.md](STORE.md) for the encrypted file format.

**Concurrent writes.** Two agents (or an agent plus a human) can write to the same store at once: every write takes an exclusive lock on the store file first, so both notes land and no line is half-written. The lock file sits next to the store (`memory.jsonl.lock`) and is left in place after release. A write waits up to 5 seconds for the lock, then fails with a clear error and exit code 2 instead of hanging; set `AGENT_MEMORY_LOCK_TIMEOUT` (seconds) to change the wait. See [STORE.md](STORE.md) for the details.
**Conflicts.** `conflicts <policy_key>` finds contradicting decision notes before they bite: pairs with the same `policy_key` whose scopes can apply to the same app (equal scopes, or one of them `all`) and whose effective windows overlap, but with different text. Notes superseded by another note are ignored, and `--scope` narrows the check to one app (default: all scopes). Each conflict lists both `source_ids`, the two notes, and the overlap window (`overlap_from`, `overlap_until`, null when the overlap never ends); with no conflicts it prints an empty list and `count` 0.
**Handoff.** `export --format handoff` writes a markdown brief for the next agent session: recent decisions, notes grouped by session, top tags, and any unresolved `resolve` ambiguities (a decision key `resolve` reports as `ambiguous`, with both source ids). It covers the last 7 days by default; `--days` controls the window. An empty store, or no notes in the window, gives a clear empty brief instead of an error. The other export filters (`--session`, `--tag`, `--tags`, `--after`, `--before`) narrow the brief the same way they narrow CSV and JSON exports.

## Why use it: agent handoff in 30 seconds

A coding agent's context ends when the session ends. This keeps the decisions:

```bash
# End of session: save what was decided
python -m agent_memory remember "use sqlite, not postgres, for the prototype" --tags decision,db --session auth-rework
python -m agent_memory remember "login rate limit is 5 attempts per minute" --tags decision,auth --session auth-rework

# Start of the next session: recall before you code
python -m agent_memory recall "login" --session auth-rework
python -m agent_memory summary --days 7
```

The file is plain JSONL, so the next agent (or you) can read it with `cat`, `grep`, or `export` it to CSV - nothing is locked in a database or a cloud account. For a ready-made brief instead, run `export --format handoff --out HANDOFF.md` at the end of the session and let the next session read that file first.

## Project layout

```
src/agent_memory/   package: store (JSONL), crypto (encryption), search (keyword), summary (counts), resolve (decisions), mcp (server), CLI
tests/              pytest: store, crypto, search, CLI subprocess, MCP client
src/agent_memory/   package: store (JSONL), search (keyword), summary (counts),
                resolve (decisions), gitsync (git sync), mcp (MCP server), CLI
tests/              pytest: store, search, resolve, CLI subprocess, MCP client, git sync
src/agent_memory/   package: store (JSONL), search (keyword), summary (counts), compact, handoff (brief),, tui (curses UI), CLI
tests/              pytest: store, search, CLI subprocess
```

## Contributors

Thanks to everyone who has contributed!

[![Contributors](https://contrib.rocks/image?repo=Xylos-Labs/agent-memory-mini)](https://github.com/Xylos-Labs/agent-memory-mini/graphs/contributors)

Want to help? See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Code: MIT (see [LICENSE](LICENSE)).
