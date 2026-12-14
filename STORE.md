# Store file format

The store is one plain JSONL file. That file is the whole memory: no server, no database, no API key. You can read it with `cat`, search it with `grep`, copy it to back it up, or hand-edit it in any text editor.

## Location

Default path, relative to the current directory:

```
.agent-memory/memory.jsonl
```

Override it in this order of precedence:

1. `--store PATH` on the command line (wins over everything else).
2. The `AGENT_MEMORY_STORE` environment variable.
3. The current workspace's store (see Workspaces in the README).
4. The `store` value in the config file (see Config file in the README):
   `.agent-memory/config.json` in the current directory overrides
   `~/.config/agent-memory/config.json` per key. If the local file only sets
   `session`, the global `store` still applies.
5. The default path above.

The config file can also set a default `session`, used for new notes and
as the session filter when `--session` is not given. A config file that
is not valid JSON fails with a clear error and exit code 2.

`agent-memory init` creates the store directory and an empty store file if they are missing. `remember` also creates them on first use. If the file does not exist, the store is empty.

## One JSON object per line

Each line is one complete JSON object, written in UTF-8 with a trailing newline. Non-ASCII text is written as-is, not escaped. A record never spans more than one line, and a line never holds more than one record. Blank lines are skipped when the store is read.

Example, a plain note:

```json
{"id": "a1b2c3d4", "timestamp": "2026-11-29T11:30:00+00:00", "recorded_at": "2026-11-29T11:30:00+00:00", "session": "default", "text": "fixed login bug", "tags": ["auth", "bug"]}
```

Example, a decision note (see `resolve` in the README):

```json
{"id": "e5f6a7b8", "timestamp": "2026-12-12T00:00:00+00:00", "recorded_at": "2026-12-11T09:00:00+00:00", "session": "default", "text": "3", "tags": [], "policy_key": "login.rate_limit", "scope": "mobile", "effective_from": "2026-12-12T00:00:00+00:00"}
```

## Record fields

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string | Required. 8 lowercase hex characters, from `secrets.token_hex(4)`. Unique per record. `show` and `forget` accept a unique prefix of it. |
| `timestamp` | string | Required. ISO 8601 date-time with a UTC offset, for example `2026-11-29T11:30:00+00:00`. This is when the note is about. It defaults to `recorded_at`; `remember --date` backdates only this field, never `recorded_at`. |
| `recorded_at` | string | Required. ISO 8601 date-time with a UTC offset. This is when the note was actually stored, always set to the current UTC time. It is never backdated. |
| `session` | string | Required. Defaults to `"default"`; an empty value falls back to `"default"`. |
| `text` | string | Required. The note itself, or the decision value for a decision note. Must be non-empty after trimming whitespace; empty text is rejected. |
| `tags` | array of strings | Required, may be empty. Tag strings are trimmed, lowercased, deduplicated, and sorted. Empty entries are dropped. |
| `policy_key` | string | Decision notes only. Which decision this note is about, for example `login.rate_limit`. Plain notes omit it, and `resolve` ignores notes without it. |
| `scope` | string | Decision notes only. Lowercase, defaults to `"all"`, which means the decision applies everywhere. Other values name one app, for example `mobile` or `web`. |
| `effective_from` | string | Decision notes only. ISO 8601 date-time with a UTC offset: when the decision takes effect. Defaults to `recorded_at`. |
| `valid_until` | string | Decision notes only, optional. ISO 8601 date-time with a UTC offset: the decision applies while the queried time is before it. When absent, the decision never expires. |
| `supersedes` | string | Decision notes only, optional. The `id` of the note this decision replaces. |
| `compacted_from` | array of strings | Compaction summary notes only. The `id` values of the notes the summary covers. The same ids also appear in the summary text. |
| `compacted_before` | string | Compaction summary notes only. The `YYYY-MM-DD` cutoff the summary was made with: only notes dated strictly before it are covered. |

Decision fields are stored only when a note is recorded with `--policy-key`. The other decision flags (`--scope`, `--effective-from`, `--valid-until`, `--supersedes`) need `--policy-key` and are rejected without it. `--effective-from` and `--valid-until` accept an ISO 8601 date-time or a `YYYY-MM-DD` date, which means midnight UTC. `--supersedes` must match an existing note by id or unique prefix, and the stored value is that note's full id.

## Archive file

`compact --before DATE` copies the compacted originals to an archive file next to the store, named after the store file: `memory.jsonl` archives to `memory.archive.jsonl`. The archive is plain JSONL with the same record format, one full original record per line, and re-running `compact` never archives the same `id` twice. The originals stay in the live store unless `compact --delete-originals` is passed, so the archive is a second copy by default and the only copy of a deleted original.

With `--group-by tag`, a note appears in each of its tag summaries, but its original is archived only once. Notes without tags form the `(untagged)` group.

Older notes written before `recorded_at` existed may lack that field. `resolve` treats their `timestamp` as the recorded time in that case.

## Bad lines

Normal reads such as `list` fail on invalid JSON instead of skipping the bad line.
For a plain JSONL store, run `agent-memory doctor` to report bad line numbers
without modifying the file. It checks JSON syntax and requires each record to
have an `id` and `text`, but does not validate every field. Back up the file
before editing it, then rerun `doctor` to check your corrections.

## Concurrent writes

Every write (`remember`, `forget`, `compact`, `encrypt`, `decrypt`, and
the MCP `remember` tool) takes an exclusive lock on the store before
touching the file, so two processes writing at once are serialised:
both notes land, none is lost, and no line is half-written. The lock
file lives next to the store, named after it with `.lock` appended
(`memory.jsonl.lock`); it is left in place after release, so an empty
lock file next to a store is normal, not a leftover. The lock is
released by the operating system when the holder exits, so a crashed
writer never leaves a stale lock behind. On Linux it is `fcntl.flock`,
on Windows `msvcrt.locking`, and the standard library only - there are
no new dependencies.

A write waits up to 5 seconds for the lock, then fails with a clear
`store is locked by another process` error and exit code 2 instead of
hanging. Set `AGENT_MEMORY_LOCK_TIMEOUT` (seconds) to change the wait.
Reads (`recall`, `list`, `summary`, `resolve`) never take the lock.

## Encrypted stores

`init --encrypt` or `encrypt` turns the store into one line: a JSON envelope holding base64 fields (`format`, `kdf`, `iterations`, `salt`, `nonce`, `ciphertext`, `tag`). The note text, tags, sessions and ids are inside the ciphertext, so the file is not readable as plain JSONL; only the size and the fact that it is encrypted are visible. `decrypt` turns it back into plain JSONL. See `src/agent_memory/crypto.py` for the construction (PBKDF2-HMAC-SHA256 key derivation, HMAC-SHA256 counter-mode encryption, encrypt-then-MAC authentication) and its limits: it is not AES, there is no passphrase recovery, and a wrong passphrase fails before anything is written, so the file is never corrupted by a bad unlock attempt.

An encrypted store needs its passphrase for every command: `AGENT_MEMORY_PASSPHRASE` when set, else an interactive prompt. Without either, commands fail with exit code 2. A plain store never asks for a passphrase, and no command silently changes a store from encrypted to plain or back: writing an encrypted store without a passphrase is refused, and encrypting or decrypting is only done by `init --encrypt`, `encrypt` or `decrypt`.

`encrypt --change-passphrase` rotates the passphrase: the current passphrase (`AGENT_MEMORY_PASSPHRASE` or a prompt) is verified first, then the new one (`AGENT_MEMORY_NEW_PASSPHRASE` or two matching prompts) re-encrypts the same records under a fresh salt and nonce, under the store lock. A wrong current passphrase fails with exit code 2 before anything is written, so the file is left untouched and the old passphrase still unlocks it.

## Hand-editing

Only hand-edit a plain JSONL store, not an encrypted store. Keep these rules so the file stays readable by the tool:

- One valid JSON object per line, each line ending with a newline.
- Keep `id` values unique, 8 lowercase hex characters.
- Keep `timestamp`, `recorded_at`, `effective_from`, and `valid_until` as ISO 8601 date-times with a UTC offset.
- Keep `text` non-empty and `tags` lowercase, sorted, and unique.
- Do not change what `recorded_at` means: it is when the note was stored, not when it takes effect. Use `timestamp` or `effective_from` for that.
- Do not add fields the tool does not know: unknown fields are kept on load and written back unchanged, but no command reads them.
