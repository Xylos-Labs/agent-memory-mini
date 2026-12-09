"""CLI: remember / recall / list / summary / sessions / forget / compact.

Usage:
  python -m agent_memory remember "fixed login bug" --tags bug,auth
  python -m agent_memory recall "login bug"
  python -m agent_memory list --limit 10
  python -m agent_memory summary --days 7
  python -m agent_memory count
  python -m agent_memory sessions
  python -m agent_memory import notes.jsonl
  python -m agent_memory forget a1b2c3d4
  python -m agent_memory edit a1b2c3d4 --text "fixed login bug properly" --tags bug,auth
  python -m agent_memory resolve login.rate_limit --at 2026-12-12 --scope mobile
  python -m agent_memory conflicts login.rate_limit
  python -m agent_memory completion bash > ~/.bash_completion.d/agent-memory
  python -m agent_memory compact --before 2026-01-01
  python -m agent_memory mcp
  python -m agent_memory init --encrypt
  python -m agent_memory encrypt
  python -m agent_memory decrypt

Store: JSONL, default .agent-memory/memory.jsonl in the current directory.
Override with --store PATH or AGENT_MEMORY_STORE. A config file
(.agent-memory/config.json in the current directory, or
~/.config/agent-memory/config.json) can set the default store and session.
An encrypted store needs its passphrase: set AGENT_MEMORY_PASSPHRASE, or
run in a terminal and answer the prompt. See crypto.py for how encryption
works.
  python -m agent_memory workspace add myproject \
      --store ~/projects/myproject/.agent-memory/memory.jsonl
  python -m agent_memory workspace use myproject
  python -m agent_memory tui

Store: JSONL, default .agent-memory/memory.jsonl in the current directory.
Override with --store PATH, AGENT_MEMORY_STORE, or a workspace (see below).
"""

import argparse
import csv
import getpass
import json
import os
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

from . import __version__
from . import compact as compact_mod
from . import crypto as crypto_mod
from . import gitsync as gitsync_mod
from . import handoff as handoff_mod
from . import history as history_mod
from . import mcp as mcp_mod
from . import resolve as resolve_mod
from . import search as search_mod
from . import store as store_mod
from . import summary as summary_mod
from . import tui as tui_mod
from . import workspaces as workspaces_mod

DEFAULT_STORE = Path(".agent-memory") / "memory.jsonl"
PASSPHRASE_ENV = "AGENT_MEMORY_PASSPHRASE"
CONFIG_ENV_VAR = "AGENT_MEMORY_CONFIG"
LOCAL_CONFIG_FILE = Path(".agent-memory") / "config.json"


def config_file_paths() -> list:
    """Config file paths, in precedence order (first wins per key).

    AGENT_MEMORY_CONFIG names a single config file when set. Otherwise the
    project-local .agent-memory/config.json wins over the global
    ~/.config/agent-memory/config.json, which lives next to the workspace
    config (workspaces.json) but is a separate file.
    """
    override = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if override:
        return [Path(override).expanduser()]
    return [
        LOCAL_CONFIG_FILE,
        Path.home() / ".config" / "agent-memory" / "config.json",
    ]


def load_config_file(paths=None) -> dict:
    """Load the config file, merged across locations.

    Returns {"store": str | None, "session": str | None}; a missing config
    file means both are None, so the defaults are unchanged. When both
    config files exist, the project-local one wins per key. Unknown keys
    are ignored. Raises ValueError with a clear message when a config
    file exists but is not a JSON object, or when "store" or "session"
    is present but is not a non-empty string.
    """
    merged: dict = {"store": None, "session": None}
    for path in reversed(paths if paths is not None else config_file_paths()):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"config file {path} is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"config file {path} must contain a JSON object")
        for key in ("store", "session"):
            if key not in data or data[key] is None:
                continue
            value = data[key]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"config file {path} has an invalid {key!r}: expected a non-empty string"
                )
            merged[key] = value.strip()
    return merged


class _NeedsExit(Exception):
    """Internal: stop the command with this exit code (error already printed)."""

    def __init__(self, code: int = 2):
        super().__init__()
        self.code = code


def _env_passphrase() -> str | None:
    """Passphrase from the environment, or None when it is not set."""
    value = os.environ.get(PASSPHRASE_ENV, "")
    return value if value else None


def _prompt_passphrase(prompt: str) -> str | None:
    """Prompt once with getpass; None when stdin is not a terminal."""
    try:
        is_tty = sys.stdin.isatty()
    except (AttributeError, ValueError):
        is_tty = False
    if not is_tty:
        return None
    try:
        return getpass.getpass(prompt)
    except (EOFError, KeyboardInterrupt):
        return None


def _passphrase_for(store_path: Path) -> str | None:
    """Passphrase to unlock *store_path*, or None for a plain store.

    An encrypted store uses AGENT_MEMORY_PASSPHRASE when set, else prompts
    on a terminal. When neither is available, prints an error and raises
    _NeedsExit.
    """
    if not store_mod.is_encrypted(store_path):
        return None
    env = _env_passphrase()
    if env is not None:
        return env
    value = _prompt_passphrase("Passphrase for the encrypted store: ")
    if value is None:
        print(
            "error: store is encrypted; set AGENT_MEMORY_PASSPHRASE or run in a terminal",
            file=sys.stderr,
        )
        raise _NeedsExit(2)
    if value == "":
        print("error: passphrase must not be empty", file=sys.stderr)
        raise _NeedsExit(2)
    return value


def _new_passphrase() -> str:
    """Passphrase for a store being encrypted now.

    AGENT_MEMORY_PASSPHRASE when set, else prompt twice on a terminal and
    require the two entries to match. Prints an error and raises _NeedsExit
    when neither is available, the passphrase is empty, or the entries differ.
    """
    env = _env_passphrase()
    if env is not None:
        return env
    first = _prompt_passphrase("New passphrase for the store: ")
    if first is None:
        print(
            "error: set AGENT_MEMORY_PASSPHRASE or run in a terminal to choose a passphrase",
            file=sys.stderr,
        )
        raise _NeedsExit(2)
    if first == "":
        print("error: passphrase must not be empty", file=sys.stderr)
        raise _NeedsExit(2)
    second = _prompt_passphrase("Repeat the passphrase: ")
    if second is None:
        print("error: passphrase entry cancelled", file=sys.stderr)
        raise _NeedsExit(2)
    if second != first:
        print("error: passphrases do not match", file=sys.stderr)
        raise _NeedsExit(2)
    return first


def _effective_store(args) -> tuple[Path, str]:
    """Effective store path and its source label."""
    if getattr(args, "store", None):
        return Path(args.store), "from flag"
    env = os.environ.get("AGENT_MEMORY_STORE", "").strip()
    if env:
        return Path(env), "from env var"
    workspace_store = workspaces_mod.current_store(workspaces_mod.config_path())
    if workspace_store is not None:
        return workspace_store, "from workspace"
    config_store = load_config_file().get("store")
    if config_store is not None:
        return Path(config_store).expanduser(), "from config file"
    return DEFAULT_STORE, "default"


def _store_path(args) -> Path:
    """Store path, in precedence order.

    --store beats AGENT_MEMORY_STORE, which beats the current workspace,
    which beats the config file, which beats the default path. A config
    file with invalid JSON raises ValueError, which main() turns into a
    clear error with exit code 2.
    """
    return _effective_store(args)[0]


def _effective_session(args) -> tuple[str, str]:
    """Effective default session and its source label."""
    if getattr(args, "session", None):
        return args.session, "from flag"
    config_session = load_config_file().get("session")
    if config_session is not None:
        return config_session, "from config file"
    return "default", "default"


def _default_session(args, *, default=None):
    """Session for *args*: --session beats the config file, which beats *default*.

    For remember, pass default="default"; for commands that filter by
    session, leave it as None so no filter applies without a config value.
    """
    if getattr(args, "session", None):
        return args.session
    config_session = load_config_file().get("session")
    if config_session is not None:
        return config_session
    return default


def _print_json(obj, *, single_line: bool = False) -> None:
    print(json.dumps(obj, indent=None if single_line else 2, ensure_ascii=False))


def _print_json_out(obj, *, single_line: bool = False, out: str | None = None) -> int:
    """Print *obj* as JSON; when *out* is given, write the same text to that file too.

    The file holds the exact JSON that is printed. Parent directories of
    *out* are created when needed. Returns 0, or 2 after printing a clear
    error when the file cannot be written.
    """
    text = json.dumps(obj, indent=None if single_line else 2, ensure_ascii=False)
    if out is not None:
        try:
            target = Path(out)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {out}: {exc}", file=sys.stderr)
            return 2
    print(text)
    return 0


def _short_text(text: str, limit: int = 60) -> str:
    """One line of *text*, truncated, for a commit message."""
    single = " ".join((text or "").split())
    return single if len(single) <= limit else single[: limit - 3] + "..."


def _maybe_commit_store(store_path: Path, message: str) -> None:
    """Commit the store after a write when it is git-backed.

    A failed commit never loses the note: the write already happened, so
    only a warning is printed and the user can commit by hand or sync.
    """
    try:
        gitsync_mod.commit_store(store_path, message)
    except gitsync_mod.GitError as exc:
        print(f"warning: could not commit memory store: {exc}", file=sys.stderr)


def _parse_moment(value: str, flag: str) -> str | None:
    """Parse an ISO 8601 datetime or YYYY-MM-DD date (midnight UTC).

    Returns a normalised ISO 8601 string, or None after printing an error.
    """
    try:
        moment = resolve_mod._parse_moment(value)
    except ValueError:
        print(
            f"error: {flag} must be an ISO 8601 datetime or YYYY-MM-DD date, got {value!r}",
            file=sys.stderr,
        )
        return None
    return moment.isoformat()


def _format_age(stamp: str) -> str:
    """Human age of an ISO 8601 timestamp, e.g. "just now" or "2 hours ago"."""
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return stamp
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    seconds = (datetime.now(timezone.utc) - when).total_seconds()
    if seconds < 60:
        return "just now"
    minutes = int(seconds // 60)
    if minutes < 60:
        unit = "minute" if minutes == 1 else "minutes"
        return f"{minutes} {unit} ago"
    hours = minutes // 60
    unit = "hour" if hours == 1 else "hours"
    return f"{hours} {unit} ago"


def cmd_remember(args) -> int:
    store_path = _store_path(args)
    passphrase = _passphrase_for(store_path)
    if args.stdin and args.text is not None:
        print("error: --stdin cannot be used with a text argument", file=sys.stderr)
        return 2
    text = sys.stdin.read().strip() if args.stdin else args.text
    if text is None:
        print("error: remember requires text or --stdin", file=sys.stderr)
        return 2
    timestamp = None
    if args.date:
        try:
            parsed = datetime.fromisoformat(args.date)
        except ValueError:
            print(
                f"error: --date must be an ISO 8601 timestamp, got {args.date!r}", file=sys.stderr
            )
            return 2
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        timestamp = parsed.isoformat()
    decision = any(
        [args.policy_key, args.scope, args.effective_from, args.valid_until, args.supersedes]
    )
    if decision and not args.policy_key:
        print(
            "error: --scope, --effective-from, --valid-until and --supersedes need --policy-key",
            file=sys.stderr,
        )
        return 2
    effective_from = valid_until = None
    if args.effective_from:
        effective_from = _parse_moment(args.effective_from, "--effective-from")
        if effective_from is None:
            return 2
    if args.valid_until:
        valid_until = _parse_moment(args.valid_until, "--valid-until")
        if valid_until is None:
            return 2
    supersedes = None
    if args.supersedes:
        target = store_mod.find(store_path, args.supersedes, passphrase=passphrase)
        if target is None:
            print(f"error: no unique note with id {args.supersedes!r}", file=sys.stderr)
            return 2
        supersedes = target["id"]
    if not args.no_duplicate_check:
        duplicate = store_mod.find_recent_duplicate(
            store_mod.load_all(store_path, passphrase=passphrase), text
        )
        if duplicate is not None:
            stamp = duplicate.get("recorded_at") or duplicate.get("timestamp", "")
            print(
                f"warning: duplicate of {duplicate['id']} saved at {stamp} ({_format_age(stamp)})",
                file=sys.stderr,
            )
    try:
        record = store_mod.append(
            store_path,
            text,
            tags=args.tags.split(",") if args.tags else [],
            session=_default_session(args, default="default"),
            timestamp=timestamp,
            policy_key=args.policy_key,
            scope=args.scope,
            effective_from=effective_from,
            valid_until=valid_until,
            supersedes=supersedes,
            passphrase=passphrase,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _maybe_commit_store(_store_path(args), f"remember {record['id']}: {_short_text(text)}")
    _print_json(record)
    return 0


def cmd_resolve(args) -> int:
    at = as_of = None
    if args.at:
        at = _parse_moment(args.at, "--at")
        if at is None:
            return 2
    if args.as_of:
        as_of = _parse_moment(args.as_of, "--as-of")
        if as_of is None:
            return 2
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    _print_json(resolve_mod.resolve(records, args.policy_key, at=at, scope=args.scope, as_of=as_of))
    return 0


def cmd_conflicts(args) -> int:
    records = store_mod.load_all(_store_path(args))
    found = resolve_mod.find_conflicts(records, args.policy_key, scope=args.scope)
    _print_json(
        {
            "policy_key": args.policy_key,
            "scope": args.scope,
            "conflicts": found,
            "count": len(found),
        }
    )
    return 0


def cmd_init(args) -> int:
    store_path = _store_path(args)
    if args.remote and not args.git:
        print("error: --remote needs --git", file=sys.stderr)
        return 2
    if args.force:
        passphrase = _passphrase_for(store_path)
        records = store_mod.load_all(store_path, passphrase=passphrase)
        count = len(records)
        noun = "note" if count == 1 else "notes"
        if not args.yes:
            print(f"Would clear {count} {noun}. Re-run with --yes to clear.")
            return 0
        store_mod.write_all(store_path, [], passphrase=passphrase)
        print(f"Cleared {count} {noun}.")
        if args.git and not args.encrypt:
            return _cmd_init_git(args, store_path, "Clear memory store")
        if not args.encrypt:
            return 0
        if store_mod.is_encrypted(store_path):
            # The store is encrypted, so a passphrase was resolved above.
            assert passphrase is not None
            store_mod.decrypt_store(store_path, passphrase)
        # Fall through to encrypt the now-empty plain store below.
    if args.encrypt:
        if store_mod.is_encrypted(store_path):
            print(f"Store is already encrypted at {store_path}")
            return 0
        passphrase = _new_passphrase()
        if store_path.exists() and store_path.stat().st_size > 0:
            store_mod.encrypt_store(store_path, passphrase)
        else:
            store_mod.initialize(store_path, passphrase=passphrase)
        print(f"Encrypted store ready at {store_path}")
        if args.git:
            return _cmd_init_git(args, store_path, "Clear memory store")
        return 0
    store_mod.initialize(store_path)
    if args.git:
        return _cmd_init_git(args, store_path, "Initial memory store")
    print(f"Store ready at {store_path}")
    return 0


def cmd_encrypt(args) -> int:
    store_path = _store_path(args)
    if store_mod.is_encrypted(store_path):
        print(f"error: store is already encrypted at {store_path}", file=sys.stderr)
        return 2
    passphrase = _new_passphrase()
    store_mod.encrypt_store(store_path, passphrase)
    print(f"Store encrypted at {store_path}")
    return 0


def cmd_decrypt(args) -> int:
    store_path = _store_path(args)
    if not store_mod.is_encrypted(store_path):
        print(f"error: store is not encrypted at {store_path}", file=sys.stderr)
        return 2
    passphrase = _passphrase_for(store_path)
    # The store is encrypted, so a passphrase was resolved above.
    assert passphrase is not None
    store_mod.decrypt_store(store_path, passphrase)
    print(f"Store decrypted at {store_path}")
    return 0


def _cmd_init_git(args, store_path: Path, message: str) -> int:
    """Set up git backing for the store; *message* is used when a commit is made."""
    try:
        gitsync_mod.init_git(store_path, remote=args.remote, message=message)
    except gitsync_mod.GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Store ready at {store_path} (git-backed)")
    return 0


def cmd_sync(args) -> int:
    try:
        print(gitsync_mod.sync_store(_store_path(args)))
    except gitsync_mod.GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _validate_limit(limit: int) -> bool:
    return isinstance(limit, int) and limit >= 1


def _parse_date(value: str, flag: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        print(f"error: {flag} must be a YYYY-MM-DD date, got {value!r}", file=sys.stderr)
        return None


def cmd_recall(args) -> int:
    if not _validate_limit(args.limit):
        print("error: --limit must be a positive integer", file=sys.stderr)
        return 2
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    after = before = None
    if args.after:
        after = _parse_date(args.after, "--after")
        if after is None:
            return 2
    if args.before:
        before = _parse_date(args.before, "--before")
        if before is None:
            return 2
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    session = _default_session(args)
    if session:
        records = [r for r in records if r.get("session") == session]
    if args.tag:
        tag = args.tag.strip().lower()
        records = [r for r in records if tag in {t.lower() for t in r.get("tags", [])}]
    records = summary_mod.filter_by_tags(records, args.tags)
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    records = summary_mod.filter_by_date(records, after, before)
    try:
        results = search_mod.recall(
            records,
            args.query,
            limit=args.limit,
            sort=args.sort,
            exact=args.exact,
            fuzzy=args.fuzzy,
            regex=args.regex,
        )
    except re.error as exc:
        print(f"error: invalid regex {args.query!r}: {exc}", file=sys.stderr)
        return 2
    filters = {
        "session": session,
        "tag": args.tag,
        "tags": args.tags,
        "days": args.days,
        "after": args.after,
        "before": args.before,
        "limit": args.limit,
        "sort": args.sort,
        "exact": args.exact,
        "fuzzy": args.fuzzy,
        "regex": args.regex,
    }
    returned_ids = [r.get("id", "") for r in results if r.get("id")]
    history_mod.log_recall(_store_path(args), args.query, filters, returned_ids)
    return _print_json_out(results, single_line=args.json, out=args.out)


def cmd_history(args) -> int:
    if not _validate_limit(args.limit):
        print("error: --limit must be a positive integer", file=sys.stderr)
        return 2
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    entries, skipped = history_mod.load_history(
        _store_path(args),
        limit=args.limit,
        days=args.days,
    )
    if skipped:
        noun = "entry" if skipped == 1 else "entries"
        print(f"warning: skipped {skipped} malformed recall history {noun}", file=sys.stderr)
    print(history_mod.format_history(entries))
    return 0


def cmd_list(args) -> int:
    if not _validate_limit(args.limit):
        print("error: --limit must be a positive integer", file=sys.stderr)
        return 2
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    after = before = None
    if args.after:
        after = _parse_date(args.after, "--after")
        if after is None:
            return 2
    if args.before:
        before = _parse_date(args.before, "--before")
        if before is None:
            return 2
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    session = _default_session(args)
    if session:
        records = [r for r in records if r.get("session") == session]
    if args.tag:
        tag = args.tag.strip().lower()
        records = [r for r in records if tag in {t.lower() for t in r.get("tags", [])}]
    records = summary_mod.filter_by_tags(records, args.tags)
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    records = summary_mod.filter_by_date(records, after, before)
    selected = records[-args.limit :]
    _print_json(selected if args.reverse else selected[::-1], single_line=args.json)
    return 0


def cmd_summary(args) -> int:
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    if args.top is not None and args.top < 1:
        print("error: --top must be a positive integer", file=sys.stderr)
        return 2
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    session = _default_session(args)
    if session:
        records = [r for r in records if r.get("session") == session]
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    result = summary_mod.summarise(records, days=args.days, top=args.top)
    if args.format == "markdown":
        print(summary_mod.render_markdown(result), end="")
        return 0
    return _print_json_out(result, single_line=args.json, out=args.out)


def cmd_count(args) -> int:
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    session = _default_session(args)
    if session:
        records = [r for r in records if r.get("session") == session]
    if args.tag:
        tag = args.tag.strip().lower()
        records = [r for r in records if tag in {t.lower() for t in r.get("tags", [])}]
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    print(json.dumps({"count": len(records)}, ensure_ascii=False))
    return 0


def cmd_sessions(args) -> int:
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    counts = summary_mod.count_sessions(records)
    if args.sort == "count":
        counts = dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
    elif args.sort == "name":
        counts = dict(sorted(counts.items(), key=lambda item: item[0]))
    _print_json(counts)
    return 0


def cmd_tags(args) -> int:
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    session = _default_session(args)
    if session:
        records = [r for r in records if r.get("session") == session]
    counts = summary_mod.count_tags(records)
    if args.sort == "count":
        counts = dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
    elif args.sort == "name":
        counts = dict(sorted(counts.items(), key=lambda item: item[0]))
    _print_json(counts)
    return 0


def cmd_export(args) -> int:
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    if args.format == "handoff" and args.days is None:
        # A handoff brief covers the last 7 days unless --days says otherwise.
        args.days = 7
    columns = _parse_export_columns(args)
    if columns is None:
        return 2
    after = before = None
    if args.after:
        after = _parse_date(args.after, "--after")
        if after is None:
            return 2
    if args.before:
        before = _parse_date(args.before, "--before")
        if before is None:
            return 2
    records = store_mod.load_all(_store_path(args), passphrase=_passphrase_for(_store_path(args)))
    session = _default_session(args)
    if session:
        records = [r for r in records if r.get("session") == session]
    if args.tag:
        tag = args.tag.strip().lower()
        records = [r for r in records if tag in {t.lower() for t in r.get("tags", [])}]
    records = summary_mod.filter_by_tags(records, args.tags)
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    records = summary_mod.filter_by_date(records, after, before)
    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as out:
            return _export_records(args, records, out, columns)
    return _export_records(args, records, sys.stdout, columns)


EXPORT_COLUMNS = ("id", "timestamp", "session", "text", "tags")


def _parse_export_columns(args) -> list | None:
    """Parse --columns into a deduped column list, or None after printing an error."""
    if args.columns is None:
        return list(EXPORT_COLUMNS)
    if args.format != "csv":
        print("error: --columns only works with --format csv", file=sys.stderr)
        return None
    columns = []
    for raw_name in args.columns.split(","):
        name = raw_name.strip()
        if name not in EXPORT_COLUMNS:
            valid = ", ".join(EXPORT_COLUMNS)
            print(
                f"error: unknown export column {name!r}; valid columns: {valid}",
                file=sys.stderr,
            )
            return None
        if name not in columns:
            columns.append(name)
    return columns


def _export_column_value(record, column: str) -> str:
    if column == "tags":
        return ";".join(record.get("tags", []))
    return record.get(column, "")


def _export_records(args, records, out, columns) -> int:
    if args.format == "handoff":
        out.write(handoff_mod.render_handoff(records, days=args.days if args.days else 7))
        return 0
    if args.format == "jsonl":
        for record in records:
            print(json.dumps(record, ensure_ascii=False), file=out)
        return 0
    if args.format == "json":
        print(json.dumps(records, ensure_ascii=False, indent=2), file=out)
        return 0
    writer = csv.writer(out)
    writer.writerow(columns)
    for r in records:
        writer.writerow([_export_column_value(r, column) for column in columns])
    return 0


def cmd_import(args) -> int:
    """Import notes from a JSONL file into the store.

    Each line must be one JSON object with a non-empty string `text`;
    `tags` must be a list of strings and `session` a string when present.
    Valid lines are appended with a fresh id; invalid lines are reported
    by line number on stderr and skipped, never aborting the run.
    With `--dry-run`, validates the file and previews counts without
    modifying or unlocking the store.
    """
    dry_run = bool(getattr(args, "dry_run", False))
    store_path = _store_path(args)
    passphrase = None if dry_run else _passphrase_for(store_path)
    input_path = Path(args.file)
    if not input_path.exists():
        print(f"error: no such file: {input_path}", file=sys.stderr)
        return 2
    try:
        lines = input_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        print(f"error: cannot read {input_path}: {exc}", file=sys.stderr)
        return 2
    imported = 0
    skipped_lines: list[int] = []
    for number, raw_line in enumerate(lines, start=1):
        if not raw_line.strip():
            continue
        try:
            value = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            print(f"skipped line {number}: invalid JSON: {exc}", file=sys.stderr)
            skipped_lines.append(number)
            continue
        reason = _import_line_error(value)
        if reason is not None:
            print(f"skipped line {number}: {reason}", file=sys.stderr)
            skipped_lines.append(number)
            continue
        if not dry_run:
            store_mod.append(
                store_path,
                value["text"],
                tags=value.get("tags") or [],
                session=value.get("session") or "default",
                passphrase=passphrase,
            )
        imported += 1
    if dry_run:
        if skipped_lines:
            joined = ", ".join(str(n) for n in skipped_lines)
            print(f"Would import {imported} notes, skip {len(skipped_lines)} lines ({joined}).")
        else:
            print(f"Would import {imported} notes, skip 0 lines.")
        return 0
    print(f"Imported {imported} notes, skipped {len(skipped_lines)} lines.")
    if imported:
        _maybe_commit_store(store_path, f"import {imported} notes from {input_path.name}")
    return 0


def _import_line_error(value) -> str | None:
    """Why *value* is not an importable record, or None when it is valid."""
    if not isinstance(value, dict):
        return "line is not a JSON object"
    text = value.get("text")
    if not isinstance(text, str) or not text.strip():
        return "missing or empty text"
    tags = value.get("tags")
    if tags is not None and (
        not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
    ):
        return "tags must be a list of strings"
    session = value.get("session")
    if session is not None and not isinstance(session, str):
        return "session must be a string"
    return None


def cmd_show(args) -> int:
    record = store_mod.find(
        _store_path(args), args.record_id, passphrase=_passphrase_for(_store_path(args))
    )
    if record is None:
        print(f"error: no unique note with id {args.record_id!r}", file=sys.stderr)
        return 2
    if getattr(args, "format", "json") == "text":
        print(record.get("text", ""))
        return 0
    _print_json(record)
    return 0


def cmd_edit(args) -> int:
    store_path = _store_path(args)
    passphrase = _passphrase_for(store_path)
    if args.text is None and args.tags is None:
        print("error: edit requires --text and/or --tags", file=sys.stderr)
        return 2
    try:
        record = store_mod.update(
            store_path,
            args.record_id,
            text=args.text,
            tags=args.tags.split(",") if args.tags is not None else None,
            passphrase=passphrase,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if record is None:
        print(f"error: no unique note with id {args.record_id!r}", file=sys.stderr)
        return 2
    _maybe_commit_store(store_path, f"edit {record['id']}: {_short_text(record['text'])}")
    _print_json(record)
    return 0


def cmd_forget(args) -> int:
    targets = [bool(args.record_id), bool(args.before), bool(args.session), bool(args.tag)]
    if sum(targets) > 1 and not (args.tag and (args.record_id or args.before)):
        print(
            "error: forget takes one target at a time: record_id, --before or --session",
            file=sys.stderr,
        )
        return 2
    if args.session:
        store_path = _store_path(args)
        passphrase = _passphrase_for(store_path)
        records = store_mod.load_all(store_path, passphrase=passphrase)
        matches = sum(1 for r in records if r.get("session") == args.session)
        noun = "note" if matches == 1 else "notes"
        if not args.yes or args.dry_run:
            print(
                f"Would delete {matches} {noun} in session {args.session!r}. "
                "Re-run with --yes to delete."
            )
            return 0
        deleted = store_mod.delete_by_session(store_path, args.session, passphrase=passphrase)
        noun = "note" if deleted == 1 else "notes"
        print(f"Deleted {deleted} {noun}.")
        _maybe_commit_store(store_path, f"forget session {args.session!r}")
        return 0
    if args.record_id and args.tag:
        print("error: provide either a record_id or --tag, not both", file=sys.stderr)
        return 2
    if args.tag and args.before:
        print("error: provide either --tag or --before, not both", file=sys.stderr)
        return 2
    if args.tag:
        store_path = _store_path(args)
        passphrase = _passphrase_for(store_path)
        records = store_mod.load_all(store_path, passphrase=passphrase)
        tag = args.tag.strip().lower()
        matches = sum(1 for r in records if tag in [str(t).lower() for t in r.get("tags", [])])
        if not args.yes or args.dry_run:
            noun = "note" if matches == 1 else "notes"
            print(f"Would delete {matches} {noun} tagged '{tag}'. Re-run with --yes to delete.")
            return 0
        deleted = store_mod.delete_by_tag(store_path, tag, passphrase=passphrase)
        noun = "note" if deleted == 1 else "notes"
        print(f"Deleted {deleted} {noun}.")
        _maybe_commit_store(store_path, f"forget notes tagged {tag}")
        return 0
    if args.before:
        cutoff = _parse_date(args.before, "--before")
        if cutoff is None:
            return 2
        store_path = _store_path(args)
        passphrase = _passphrase_for(store_path)
        records = store_mod.load_all(store_path, passphrase=passphrase)
        keep = []
        matches = 0
        for r in records:
            day = date.fromisoformat(summary_mod._utc_day(summary_mod._record_timestamp(r)))
            if day <= cutoff:
                matches += 1
            else:
                keep.append(r)
        if not args.yes or args.dry_run:
            noun = "note" if matches == 1 else "notes"
            print(
                f"Would delete {matches} {noun} dated on or before {cutoff.isoformat()}. "
                "Re-run with --yes to delete."
            )
            return 0
        store_mod.write_all(store_path, keep, passphrase=passphrase)
        noun = "note" if matches == 1 else "notes"
        print(f"Deleted {matches} {noun}.")
        _maybe_commit_store(store_path, f"forget notes before {cutoff.isoformat()}")
        return 0
    if not args.record_id:
        print("error: forget requires a record_id, --before, --session or --tag", file=sys.stderr)
        return 2
    if args.dry_run:
        return cmd_show(args)
    if store_mod.delete(
        _store_path(args), args.record_id, passphrase=_passphrase_for(_store_path(args))
    ):
        print(f"forgot {args.record_id}")
        _maybe_commit_store(_store_path(args), f"forget {args.record_id}")
        return 0
    print(f"error: no record with id {args.record_id}", file=sys.stderr)
    return 2


SUPPORTED_SHELLS = ("bash", "zsh")


def _iter_subcommands(parser):
    """Yield (name, subparser, help) for every subcommand, in definition order."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub_action in action._get_subactions():
                yield sub_action.dest, action.choices[sub_action.dest], sub_action.help


def _subcommand_options(subparser):
    """Return (flags, value_flags) for one subcommand parser.

    flags lists every option string, with help last; value_flags lists the
    options that take a value, so completion can stay quiet after them.
    """
    flags = []
    value_flags = []
    help_flags = []
    for action in subparser._actions:
        if not action.option_strings:
            continue
        if isinstance(action, argparse._HelpAction):
            help_flags.extend(action.option_strings)
            continue
        flags.extend(action.option_strings)
        if action.nargs != 0:
            value_flags.extend(action.option_strings)
    return flags + help_flags, value_flags


def _option_specs(subparser):
    """Return one dict per option action: strings, help, choices, takes_value."""
    specs = []
    help_spec = None
    for action in subparser._actions:
        if not action.option_strings:
            continue
        spec = {
            "options": list(action.option_strings),
            "help": action.help or action.dest,
            "choices": action.choices if isinstance(action.choices, (list, tuple)) else None,
            "takes_value": action.nargs != 0,
            "dest": action.dest,
        }
        if isinstance(action, argparse._HelpAction):
            help_spec = spec
        else:
            specs.append(spec)
    if help_spec is not None:
        specs.append(help_spec)
    return specs


def _bash_completion(parser) -> str:
    commands = []
    cases = []
    for name, sub, _help in _iter_subcommands(parser):
        commands.append(name)
        flags, value_flags = _subcommand_options(sub)
        cases.append((name, flags, value_flags))
    global_flags, _ = _subcommand_options(parser)
    lines = [
        "# bash completion for agent-memory.",
        "# Generated by `agent-memory completion bash`.",
        "# Install: agent-memory completion bash > ~/.bash_completion.d/agent-memory",
        "_agent_memory() {",
        "    local cur prev",
        "    COMPREPLY=()",
        '    cur="${COMP_WORDS[COMP_CWORD]}"',
        '    prev="${COMP_WORDS[COMP_CWORD-1]}"',
        f'    local commands="{" ".join(commands)}"',
        f'    local global_flags="{" ".join(global_flags)}"',
        "    if [[ ${COMP_CWORD} -eq 1 ]]; then",
        '        COMPREPLY=( $(compgen -W "${commands} ${global_flags}" -- "${cur}") )',
        "        return 0",
        "    fi",
        '    local flags=""',
        '    local value_flags=""',
        '    case "${COMP_WORDS[1]}" in',
    ]
    for name, flags, value_flags in cases:
        if name == "completion":
            continue
        lines.append(f"        {name})")
        lines.append(f'            flags="{" ".join(flags)}"')
        lines.append(f'            value_flags="{" ".join(value_flags)}"')
        lines.append("            ;;")
    lines.append("        completion)")
    lines.append("            if [[ ${COMP_CWORD} -eq 2 ]]; then")
    lines.append(
        f'                COMPREPLY=( $(compgen -W "{" ".join(SUPPORTED_SHELLS)}" -- "${{cur}}") )'
    )
    lines.append("                return 0")
    lines.append("            fi")
    lines.append("            return 0")
    lines.append("            ;;")
    lines.append("        *)")
    lines.append("            return 0")
    lines.append("            ;;")
    lines.append("    esac")
    lines.append('    if [[ -n "${value_flags}" ]]; then')
    lines.append('        case " ${value_flags} " in')
    lines.append('            *" ${prev} "*)')
    lines.append("                return 0")
    lines.append("                ;;")
    lines.append("        esac")
    lines.append("    fi")
    lines.append('    COMPREPLY=( $(compgen -W "${flags}" -- "${cur}") )')
    lines.append("}")
    lines.append("complete -F _agent_memory agent-memory")
    return "\n".join(lines) + "\n"


def _zsh_escape(text: str) -> str:
    """Escape text for a single-quoted _arguments description."""
    return text.replace("'", "'\\''").replace("[", "(").replace("]", ")")


def _zsh_spec(spec) -> str:
    options = spec["options"]
    desc = _zsh_escape(str(spec["help"]))
    if len(options) > 1:
        head = f"({' '.join(options)}){{{','.join(options)}}}[{desc}]"
    else:
        head = f"{options[0]}[{desc}]"
    if not spec["takes_value"]:
        return head
    if spec["choices"]:
        return f"{head}:{spec['dest']}:({' '.join(spec['choices'])})"
    if spec["dest"] in ("store", "out"):
        return f"{head}:{spec['dest']}:_files"
    return f"{head}:{spec['dest']}:"


def _zsh_completion(parser) -> str:
    commands = []
    cases = []
    for name, sub, help_text in _iter_subcommands(parser):
        commands.append(f"        '{name}:{_zsh_escape(help_text or name)}'")
        cases.append((name, _option_specs(sub)))
    global_specs = _option_specs(parser)
    lines = [
        "#compdef agent-memory",
        "# zsh completion for agent-memory.",
        "# Generated by `agent-memory completion zsh`.",
        "# Install: agent-memory completion zsh > ~/.zsh/completions/_agent-memory",
        "",
        "# The function name uses a hyphen to match the _agent-memory file name,",
        "# so compinit autoloads it for the agent-memory command.",
        "_agent-memory() {",
        "    local context state line",
        "    local -a commands",
        "    commands=(",
        *commands,
        "    )",
        "    _arguments -C \\",
    ]
    for spec in global_specs:
        lines.append(f"        '{_zsh_spec(spec)}' \\")
    lines += [
        "        '1: :->cmd' \\",
        "        '*:: :->args'",
        "    case $state in",
        "        cmd)",
        "            _describe -t commands 'command' commands",
        "            ;;",
        "        args)",
        "            case $words[1] in",
    ]
    for name, specs in cases:
        spec_lines = [f"                        '{_zsh_spec(spec)}'" for spec in specs]
        if name == "completion":
            spec_lines.append(f"                        '1:shell:({' '.join(SUPPORTED_SHELLS)})'")
        lines.append(f"                {name})")
        lines.append("                    _arguments \\")
        for i, spec_line in enumerate(spec_lines):
            lines.append(spec_line + (" \\" if i < len(spec_lines) - 1 else ""))
        lines.append("                    ;;")
    lines += [
        "            esac",
        "            ;;",
        "    esac",
        "}",
    ]
    return "\n".join(lines) + "\n"


def generate_completion(parser, shell: str) -> str:
    """Generate a shell completion script from the argparse parser."""
    if shell == "bash":
        return _bash_completion(parser)
    if shell == "zsh":
        return _zsh_completion(parser)
    raise ValueError(f"unsupported shell {shell!r} (supported: {', '.join(SUPPORTED_SHELLS)})")


def cmd_compact(args) -> int:
    before = _parse_date(args.before, "--before")
    if before is None:
        return 2
    store_path = _store_path(args)
    archive = compact_mod.archive_path(store_path)
    records = store_mod.load_all(store_path)
    plans = compact_mod.plan_groups(records, before, args.group_by)
    old = compact_mod.old_records(records, before)
    groups = [
        {
            "group": plan["group"],
            "count": plan["count"],
            "source_ids": plan["source_ids"],
            "summary_id": None,
        }
        for plan in plans
    ]
    if args.dry_run:
        _print_json(
            {
                "before": before.isoformat(),
                "group_by": args.group_by,
                "dry_run": True,
                "groups": groups,
                "summaries_created": 0,
                "archived": 0,
                "deleted_originals": False,
                "archive_path": str(archive),
            }
        )
        return 0
    archived = compact_mod.archive_records(archive, old) if old else 0
    for plan, group in zip(plans, groups):
        record = store_mod.append(
            store_path,
            plan["text"],
            tags=plan["tags"],
            session=plan["session"],
            extra={
                "compacted_from": plan["source_ids"],
                "compacted_before": before.isoformat(),
            },
        )
        group["summary_id"] = record["id"]
    deleted = False
    if args.delete_originals and old:
        old_ids = {r.get("id") for r in old}
        current = store_mod.load_all(store_path)
        store_mod.write_all(store_path, [r for r in current if r.get("id") not in old_ids])
        deleted = True
    _print_json(
        {
            "before": before.isoformat(),
            "group_by": args.group_by,
            "dry_run": False,
            "groups": groups,
            "summaries_created": len(plans),
            "archived": archived,
            "deleted_originals": deleted,
            "archive_path": str(archive),
        }
    )
    return 0


def cmd_mcp(args) -> int:
    # Stdio is the MCP protocol channel, so the MCP server can never prompt:
    # an encrypted store is unlocked only from AGENT_MEMORY_PASSPHRASE.
    return mcp_mod.serve(_store_path(args), passphrase=_env_passphrase())


def cmd_workspace_add(args) -> int:
    name = args.name.strip()
    created, store_path = workspaces_mod.add_workspace(
        workspaces_mod.config_path(), name, args.store
    )
    verb = "Added" if created else "Updated"
    print(f"{verb} workspace {name!r} (store: {store_path})")
    return 0


def cmd_workspace_use(args) -> int:
    name = args.name.strip()
    try:
        store_path = workspaces_mod.use_workspace(workspaces_mod.config_path(), name)
    except KeyError:
        print(f"error: unknown workspace {name!r}", file=sys.stderr)
        return 2
    if store_path is None:
        print(f"Switched to workspace {name!r} (default store)")
    else:
        print(f"Switched to workspace {name!r} (store: {store_path})")
    return 0


def cmd_workspace_list(args) -> int:
    config = workspaces_mod.load_config(workspaces_mod.config_path())
    current = config["current"]
    names = sorted(config["workspaces"])
    if workspaces_mod.DEFAULT_WORKSPACE not in names:
        names = [workspaces_mod.DEFAULT_WORKSPACE, *names]
    for name in names:
        entry = config["workspaces"].get(name)
        store = entry["store"] if entry else str(DEFAULT_STORE)
        marker = "*" if name == current else " "
        print(f"{marker} {name} ({store})")
    return 0


def cmd_workspace_remove(args) -> int:
    name = args.name.strip()
    try:
        workspaces_mod.remove_workspace(workspaces_mod.config_path(), name)
    except KeyError:
        print(f"error: unknown workspace {name!r}", file=sys.stderr)
        return 2
    print(f"Removed workspace {name}.")
    return 0


def cmd_tui(args) -> int:
    return tui_mod.run_tui(_store_path(args))


def cmd_backup(args) -> int:
    store_path = _store_path(args)
    try:
        dest = store_mod.backup(store_path)
    except FileNotFoundError:
        print(f"error: store file not found: {store_path}", file=sys.stderr)
        return 2
    print(f"Backed up to {dest}")
    return 0


def _clean_backups(store_path: Path, days: int, confirm: bool) -> int:
    cutoff = time.time_ns() - days * 86_400 * 10**9
    count = 0
    for path in store_mod.list_backups(store_path):
        try:
            if path.stat().st_mtime_ns >= cutoff:
                continue
            if confirm:
                path.unlink()
        except FileNotFoundError:
            continue
        count += 1

    noun = "backup" if count == 1 else "backups"
    age = f"{days} {'day' if days == 1 else 'days'}"
    if count == 0:
        print(f"No backups older than {age}.")
    elif confirm:
        print(f"Deleted {count} {noun}.")
    else:
        print(f"Would delete {count} {noun} older than {age}. Re-run with --yes to delete.")
    return 0


def cmd_backups(args) -> int:
    if args.clean:
        if args.older_than is None:
            raise ValueError("--clean requires --older-than")
        days = store_mod.parse_older_than(args.older_than)
        if days is None:
            raise ValueError("--older-than must be a number of days followed by d (e.g. 30d)")
        return _clean_backups(_store_path(args), days, args.yes)
    if args.older_than is not None:
        raise ValueError("--older-than requires --clean")

    found = False
    for path in store_mod.list_backups(_store_path(args)):
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        modified = datetime.fromtimestamp(info.st_mtime, timezone.utc)
        print(f"{path.name}  {modified:%Y-%m-%d %H:%M:%S} UTC  {info.st_size} bytes")
        found = True
    if not found:
        print("No backups found.")
    return 0


def cmd_doctor(args) -> int:
    checked, valid, errors = store_mod.validate_store(_store_path(args))
    print(f"Checked {checked} lines: {valid} valid, {len(errors)} bad.")
    for lineno, reason in errors:
        print(f"Line {lineno}: {reason}")
    return 2 if errors else 0


def _writable_config_path() -> Path:
    """Config file path to update on `config set`."""
    paths = config_file_paths()
    if len(paths) == 1:
        return paths[0]
    if LOCAL_CONFIG_FILE.exists():
        return LOCAL_CONFIG_FILE
    return paths[-1]


def cmd_config_show(args) -> int:
    """Print the effective store and session along with where each came from."""
    store_val, store_source = _effective_store(args)
    session_val, session_source = _effective_session(args)
    print(f"store: {store_val} ({store_source})")
    print(f"session: {session_val} ({session_source})")
    return 0


def cmd_config_set(args) -> int:
    """Write a `store` or `session` setting to the active config file."""
    key = args.key
    if key not in ("store", "session"):
        print(
            f"error: unknown config key {key!r}; expected 'store' or 'session'",
            file=sys.stderr,
        )
        return 2
    value = args.value.strip()
    if not value:
        print(f"error: value for {key!r} must not be empty", file=sys.stderr)
        return 2

    target = _writable_config_path()
    data: dict = {}
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"config file {target} is not valid JSON: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"config file {target} must contain a JSON object")
        data = loaded

    data[key] = value
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Set {key} to {value} in {target}.")
    return 0


def cmd_completion(args) -> int:
    try:
        script = generate_completion(build_parser(), args.shell)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(script)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-memory",
        description="Tiny file-based session memory for coding agents.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--store", default=None, help="Path to the JSONL store (default .agent-memory/memory.jsonl)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Create the memory store.")
    p.add_argument(
        "--force",
        action="store_true",
        help="Clear all notes in the store (preview only, unless --yes is given).",
    )
    p.add_argument("--yes", action="store_true", help="Confirm clearing the store with --force.")
    p.add_argument(
        "--git",
        action="store_true",
        help="Keep the store in a git repo (created in the store directory) "
        "and commit every write.",
    )
    p.add_argument(
        "--remote",
        default=None,
        help="Remote URL for the git-backed store, e.g. a bare repo path "
        "or git@github.com:user/memory.git (needs --git).",
    )
    p.add_argument(
        "--encrypt",
        action="store_true",
        help="Encrypt the store with a passphrase (prompts, or set AGENT_MEMORY_PASSPHRASE).",
    )
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("encrypt", help="Encrypt a plain store with a passphrase.")
    p.set_defaults(func=cmd_encrypt)

    p = sub.add_parser("decrypt", help="Decrypt an encrypted store back to plain JSONL.")
    p.set_defaults(func=cmd_decrypt)

    p = sub.add_parser("sync", help="Pull and push a git-backed store (needs init --git).")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("remember", help="Save a note.")
    p.add_argument("text", nargs="?", default=None)
    p.add_argument("--tags", default="")
    p.add_argument(
        "--session",
        default=None,
        help="Session for the note (default: the config file session, else 'default').",
    )
    p.add_argument(
        "--stdin", action="store_true", help="Read the note text from stdin instead of an argument."
    )
    p.add_argument(
        "--no-duplicate-check",
        action="store_true",
        help="Skip the warning when the same text was saved in the last 24 hours.",
    )
    p.add_argument(
        "--date", default=None, help="Backdate the note, ISO 8601 timestamp (default: now)."
    )
    p.add_argument(
        "--policy-key", default=None, help="Mark the note as a decision, e.g. login.rate_limit."
    )
    p.add_argument(
        "--scope", default=None, help="Which app the decision applies to, e.g. mobile, web, all."
    )
    p.add_argument(
        "--effective-from",
        default=None,
        help="When the decision takes effect, ISO 8601 datetime or date.",
    )
    p.add_argument(
        "--valid-until",
        default=None,
        help="When the decision stops applying, ISO 8601 datetime or date.",
    )
    p.add_argument(
        "--supersedes", default=None, help="ID or unique prefix of the note this decision replaces."
    )
    p.set_defaults(func=cmd_remember)

    p = sub.add_parser("resolve", help="Look up one decision at a point in time.")
    p.add_argument("policy_key", help="Decision to look up, e.g. login.rate_limit.")
    p.add_argument(
        "--at", default=None, help="Time the question is about, ISO 8601 datetime or date."
    )
    p.add_argument("--scope", default="all", help="Which app the question is about (default: all).")
    p.add_argument(
        "--as-of",
        default=None,
        help="Knowledge cutoff: only evidence recorded by this time counts.",
    )
    p.set_defaults(func=cmd_resolve)
    p = sub.add_parser(
        "conflicts", help="List decision notes that contradict each other for one policy key."
    )
    p.add_argument("policy_key", help="Decision to check, e.g. login.rate_limit.")
    p.add_argument(
        "--scope",
        default="all",
        help="Only check notes applying to this app (default: all scopes).",
    )
    p.set_defaults(func=cmd_conflicts)

    p = sub.add_parser("history", help="Show recent recall history.")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--days", type=int, default=None, help="Only entries from the last N days.")
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("recall", help="Search notes by keyword, fuzzy match, regex.")
    p.add_argument("query")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--exact",
        action="store_true",
        help="Match the query as a case-insensitive phrase in note text only.",
    )
    mode.add_argument(
        "--fuzzy",
        action="store_true",
        help="Match query words tolerantly, so a small typo still matches.",
    )
    mode.add_argument(
        "--regex",
        action="store_true",
        help="Match the query as a regular expression over note text, ignoring case.",
    )
    p.add_argument("--limit", type=int, default=5)
    p.add_argument(
        "--session",
        default=None,
        help="Only use notes in this session (default: the config file session).",
    )
    p.add_argument("--tag", default=None)
    p.add_argument("--tags", default=None, help="Only search notes having all of these tags.")
    p.add_argument("--days", type=int, help="Only search notes from the last N days.")
    p.add_argument("--after", default=None, help="Only search notes on or after YYYY-MM-DD.")
    p.add_argument("--before", default=None, help="Only search notes on or before YYYY-MM-DD.")
    p.add_argument(
        "--sort",
        choices=("score", "recency"),
        default="score",
        help="Order results by score (default) or recency.",
    )
    p.add_argument("--json", action="store_true", help="Print the JSON result on one line.")
    p.add_argument(
        "--out",
        default=None,
        help="Also write the printed JSON to this file (parent directories are created).",
    )
    p.set_defaults(func=cmd_recall)

    p = sub.add_parser("list", help="List newest notes.")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument(
        "--session",
        default=None,
        help="Only use notes in this session (default: the config file session).",
    )
    p.add_argument("--after", default=None, help="Only list notes on or after YYYY-MM-DD.")
    p.add_argument("--before", default=None, help="Only list notes on or before YYYY-MM-DD.")
    p.add_argument("--tag", default=None)
    p.add_argument("--tags", default=None, help="Only list notes having all of these tags.")
    p.add_argument("--days", type=int, help="Only list notes from the last N days.")
    p.add_argument("--reverse", action="store_true", help="Show the selected notes oldest first.")
    p.add_argument("--json", action="store_true", help="Print the JSON result on one line.")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("summary", help="Counts by tag and session.")
    p.add_argument("--days", type=int, default=7)
    p.add_argument(
        "--session",
        default=None,
        help="Only use notes in this session (default: the config file session).",
    )
    p.add_argument(
        "--top", type=int, default=None, help="Limit by_tag and by_session to the top N entries."
    )
    p.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Print the summary as JSON (default) or as Markdown headings "
        "and bullet lists (ignores --json).",
    )
    p.add_argument("--json", action="store_true", help="Print the JSON result on one line.")
    p.add_argument(
        "--out",
        default=None,
        help="Also write the printed JSON to this file (parent directories are created).",
    )
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("count", help="Print the number of notes as JSON.")
    p.add_argument(
        "--session",
        default=None,
        help="Only use notes in this session (default: the config file session).",
    )
    p.add_argument("--tag", default=None, help="Only count notes having this tag.")
    p.add_argument("--days", type=int, help="Only count notes from the last N days.")
    p.set_defaults(func=cmd_count)

    p = sub.add_parser("sessions", help="List sessions and their note counts.")
    p.add_argument(
        "--sort",
        choices=("count", "name"),
        default=None,
        help="Order sessions by count (highest first) or name.",
    )
    p.set_defaults(func=cmd_sessions)

    p = sub.add_parser("tags", help="List tags and their note counts.")
    p.add_argument(
        "--session",
        default=None,
        help="Only use notes in this session (default: the config file session).",
    )
    p.add_argument(
        "--sort",
        choices=("count", "name"),
        default=None,
        help="Order tags by count (highest first) or name.",
    )
    p.set_defaults(func=cmd_tags)

    p = sub.add_parser("export", help="Export notes as CSV, JSONL, JSON or a handoff brief.")
    p.add_argument("--format", choices=("csv", "jsonl", "json", "handoff"), default="csv")
    p.add_argument(
        "--columns",
        default=None,
        help="Comma-separated CSV columns to export, in order "
        "(default: id,timestamp,session,text,tags). CSV only.",
    )
    p.add_argument("--out", default=None, help="Write to this file (default: stdout)")
    p.add_argument(
        "--session",
        default=None,
        help="Only use notes in this session (default: the config file session).",
    )
    p.add_argument("--tag", default=None, help="Only export notes having this tag.")
    p.add_argument("--tags", default=None, help="Only export notes having all of these tags.")
    p.add_argument("--days", type=int, help="Only export notes from the last N days.")
    p.add_argument("--after", default=None, help="Only export notes on or after YYYY-MM-DD.")
    p.add_argument("--before", default=None, help="Only export notes on or before YYYY-MM-DD.")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("import", help="Import notes from a JSONL file.")
    p.add_argument("file", help="Path to the JSONL file to import.")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate the file and preview counts without writing to the store.",
    )
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("show", help="Print one note.")
    p.add_argument("record_id", help="Note ID or unique ID prefix.")
    p.add_argument(
        "--format",
        choices=("json", "text"),
        default="json",
        help="Print the full record as JSON (default) or just the note text.",
    )
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("edit", help="Update a note by id.")
    p.add_argument("record_id", help="Note ID or unique ID prefix.")
    p.add_argument("--text", default=None, help="New note text.")
    p.add_argument("--tags", default=None, help="New tags, comma-separated (replaces old tags).")
    p.set_defaults(func=cmd_edit)

    p = sub.add_parser(
        "forget",
        help="Delete a note by id or bulk-delete with --before, --session or --tag.",
    )
    p.add_argument("record_id", nargs="?", default=None)
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the record that would be deleted, without deleting it.",
    )
    p.add_argument("--before", default=None, help="Delete notes dated on or before YYYY-MM-DD.")
    p.add_argument(
        "--session",
        default=None,
        help="Delete all notes in this session (preview only, unless --yes is given).",
    )
    p.add_argument(
        "--tag",
        default=None,
        help="Delete notes carrying this tag (use --yes to confirm).",
    )
    p.add_argument("--yes", action="store_true", help="Confirm bulk deletion without prompting.")
    p.set_defaults(func=cmd_forget)

    p = sub.add_parser("compact", help="Summarise old notes into one note per session or tag.")
    p.add_argument(
        "--before",
        required=True,
        help="Compact notes dated strictly before YYYY-MM-DD.",
    )
    p.add_argument(
        "--group-by",
        choices=("session", "tag"),
        default="session",
        help="One summary note per session (default) or per tag.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be compacted, without changing anything.",
    )
    p.add_argument(
        "--delete-originals",
        action="store_true",
        help="Remove the originals from the store after archiving them (default: keep them).",
    )
    p.set_defaults(func=cmd_compact)

    p = sub.add_parser("mcp", help="Serve the store as an MCP server on stdio.")
    p.set_defaults(func=cmd_mcp)

    p = sub.add_parser("workspace", help="Manage named workspaces (one store per project).")
    ws = p.add_subparsers(dest="workspace_command", required=True)

    wp = ws.add_parser("add", help="Add a workspace with its store path.")
    wp.add_argument("name", help="Workspace name, e.g. myproject.")
    wp.add_argument("--store", required=True, help="Path to the workspace JSONL store.")
    wp.set_defaults(func=cmd_workspace_add)

    wp = ws.add_parser("use", help="Switch the current workspace.")
    wp.add_argument("name", help="Workspace name to switch to.")
    wp.set_defaults(func=cmd_workspace_use)

    wp = ws.add_parser("list", help="List workspaces, marking the current one with *.")
    wp.set_defaults(func=cmd_workspace_list)

    wp = ws.add_parser("remove", help="Remove a named workspace from the config.")
    wp.add_argument("name", help="Workspace name to remove.")
    wp.set_defaults(func=cmd_workspace_remove)
    p = sub.add_parser("config", help="Inspect or update config file settings.")
    cfg = p.add_subparsers(dest="config_command", required=True)

    cp = cfg.add_parser("show", help="Show the effective store and session and their source.")
    cp.add_argument(
        "--session",
        default=None,
        help="Override session to inspect flag precedence.",
    )
    cp.set_defaults(func=cmd_config_show)

    cp = cfg.add_parser("set", help="Set store or session in the config file.")
    cp.add_argument("key", help="Config key to set ('store' or 'session').")
    cp.add_argument("value", help="Value to save.")
    cp.set_defaults(func=cmd_config_set)
    p = sub.add_parser(
        "tui",
        help="Browse notes in an interactive terminal UI.",
        description="Browse notes in an interactive terminal UI (stdlib curses).",
    )
    p.set_defaults(func=cmd_tui)

    p = sub.add_parser("backup", help="Copy the store file to a timestamped backup.")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("backups", help="List or prune store backups.")
    p.add_argument("--clean", action="store_true", help="Prune old backups with --older-than.")
    p.add_argument("--older-than", metavar="Nd", help="Minimum backup age for --clean (e.g. 30d).")
    p.add_argument("--yes", action="store_true", help="Confirm bulk deletion without prompting.")
    p.set_defaults(func=cmd_backups)

    p = sub.add_parser("doctor", help="Validate the JSONL store line by line.")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("completion", help="Print a shell completion script.")
    p.add_argument("shell", help="Shell to generate completion for (bash or zsh).")
    p.set_defaults(func=cmd_completion)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except _NeedsExit as exc:
        return exc.code
    except store_mod.EncryptedStoreError:
        print(
            "error: store is encrypted; set AGENT_MEMORY_PASSPHRASE or run in a terminal",
            file=sys.stderr,
        )
        return 2
    except crypto_mod.DecryptionError:
        print("error: wrong passphrase for the encrypted store", file=sys.stderr)
        return 2
    except ValueError as exc:
        # A bad workspace config (or any other bad value a command raises)
        # fails cleanly instead of printing a traceback.
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
