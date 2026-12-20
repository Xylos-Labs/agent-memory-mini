"""Public Python API for embedding agent-memory-mini in other tools.

Example:

    from agent_memory import Memory

    memory = Memory()  # same store resolution as the CLI
    memory.remember("Deploys go through the staging gate first", tags=["ops"])
    hits = memory.recall("deploy gate")

Store resolution matches the CLI: an explicit ``store`` argument beats
``AGENT_MEMORY_STORE``, which beats the current workspace, which beats
the config file, which beats the default ``.agent-memory/memory.jsonl``.
No new dependencies; everything wraps the same store functions the CLI
uses, so notes written through the API are visible to the CLI and the
MCP server, and the other way round.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import resolve as resolve_mod
from . import search as search_mod
from . import store as store_mod
from . import workspaces as workspaces_mod

DEFAULT_STORE = Path(".agent-memory") / "memory.jsonl"
PASSPHRASE_ENV = "AGENT_MEMORY_PASSPHRASE"


def _config_store() -> Path | None:
    """Store path from the config file, mirroring the CLI lookup."""
    override = os.environ.get("AGENT_MEMORY_CONFIG", "").strip()
    if override:
        paths = [Path(override)]
    else:
        paths = [
            Path(".agent-memory") / "config.json",
            Path.home() / ".config" / "agent-memory" / "config.json",
        ]
    for path in paths:
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            store = data.get("store")
            if isinstance(store, str) and store.strip():
                return Path(store).expanduser()
    return None


def resolve_store_path(store: str | Path | None = None) -> Path:
    """Resolve the store path with the same precedence as the CLI."""
    if store:
        return Path(store).expanduser()
    env = os.environ.get("AGENT_MEMORY_STORE", "").strip()
    if env:
        return Path(env).expanduser()
    workspace_store = workspaces_mod.current_store(workspaces_mod.config_path())
    if workspace_store is not None:
        return workspace_store
    config_store = _config_store()
    if config_store is not None:
        return config_store
    return DEFAULT_STORE


class Memory:
    """A handle on one agent-memory store.

    ``store`` is a path to the JSONL store file; leave it out to use
    the CLI resolution rules. ``session`` is the default session for
    notes saved through this handle. ``passphrase`` unlocks an
    encrypted store; when omitted, ``AGENT_MEMORY_PASSPHRASE`` is used.
    """

    def __init__(
        self,
        store: str | Path | None = None,
        *,
        session: str = "default",
        passphrase: str | None = None,
    ) -> None:
        self.store_path = resolve_store_path(store)
        self.session = session or "default"
        if passphrase is None:
            passphrase = os.environ.get(PASSPHRASE_ENV) or None
        self._passphrase = passphrase

    def _records(self) -> list:
        return store_mod.load_all(self.store_path, passphrase=self._passphrase)

    @staticmethod
    def _filter(records: list, session: str | None, tag: str | None) -> list:
        if session is not None:
            records = [r for r in records if r.get("session") == session]
        if tag is not None:
            wanted = tag.strip().lower()
            records = [r for r in records if wanted in r.get("tags", [])]
        return records

    def remember(
        self,
        text: str,
        *,
        tags: list | None = None,
        session: str | None = None,
        policy_key: str | None = None,
        scope: str | None = None,
        effective_from: str | None = None,
        valid_until: str | None = None,
        supersedes: str | None = None,
    ) -> dict:
        """Save one note and return the stored record.

        Raises ValueError on empty text. Decision fields
        (``policy_key`` and friends) work exactly as in the CLI, so
        :meth:`resolve` can answer point-in-time questions over notes
        saved here.
        """
        return store_mod.append(
            self.store_path,
            text,
            tags=tags,
            session=session or self.session,
            policy_key=policy_key,
            scope=scope,
            effective_from=effective_from,
            valid_until=valid_until,
            supersedes=supersedes,
            passphrase=self._passphrase,
        )

    def recall(
        self,
        query: str,
        *,
        limit: int = 5,
        session: str | None = None,
        tag: str | None = None,
        semantic: bool = False,
    ) -> list:
        """Return up to ``limit`` notes matching ``query``, best first.

        Same BM25 plus recency ranking as ``agent-memory recall``.
        """
        records = self._filter(self._records(), session, tag)
        return search_mod.recall(records, query, limit=limit, semantic=semantic)

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        session: str | None = None,
        tag: str | None = None,
    ) -> list:
        """Substring search over note text, same ranking as the CLI."""
        records = self._filter(self._records(), session, tag)
        return search_mod.search_text(records, query, limit=limit)

    def list(
        self,
        *,
        limit: int | None = None,
        session: str | None = None,
        tag: str | None = None,
    ) -> list:
        """Return notes in stored order, optionally filtered and limited."""
        records = self._filter(self._records(), session, tag)
        if limit is not None:
            records = records[-limit:] if limit > 0 else []
        return records

    def count(self, *, session: str | None = None, tag: str | None = None) -> int:
        """Count notes, optionally filtered by session or tag."""
        return len(self._filter(self._records(), session, tag))

    def resolve(
        self,
        policy_key: str,
        *,
        at: str | None = None,
        scope: str = "all",
        as_of: str | None = None,
    ) -> dict:
        """Resolve one decision at a point in time.

        Returns the same dict as ``agent-memory resolve``: status
        ``resolved``, ``ambiguous`` or ``insufficient_evidence``.
        """
        return resolve_mod.resolve(self._records(), policy_key, at=at, scope=scope, as_of=as_of)
