"""Append-only recall history logging and querying."""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import locking as locking_mod

HISTORY_FILENAME = "recall-history.jsonl"


def history_path_for(store_path: Path) -> Path:
    """Return the recall history file path alongside the effective store."""
    return store_path.parent / HISTORY_FILENAME


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def log_recall(
    store_path: Path,
    query: str,
    filters: dict[str, Any],
    returned_note_ids: list[str],
    *,
    timestamp: str | None = None,
    warn_on_error: bool = True,
) -> None:
    """Append one recall history entry. Never raises on I/O or serialization errors."""
    try:
        hist_path = history_path_for(store_path)
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": timestamp or _utc_now().isoformat(timespec="seconds"),
            "query": query,
            "filters": filters,
            "returned_note_ids": list(returned_note_ids),
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with locking_mod.acquire(hist_path), hist_path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception as exc:  # noqa: BLE001 — history logging must never fail recall
        if warn_on_error:
            print(f"warning: failed to write recall history: {exc}", file=sys.stderr)


def load_history(
    store_path: Path,
    *,
    limit: int | None = 20,
    days: int | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Load recall history entries, newest first. Returns (entries, skipped_count)."""
    hist_path = history_path_for(store_path)
    if not hist_path.exists():
        return [], 0

    ref_now = now.astimezone(timezone.utc) if now else _utc_now()
    cutoff = ref_now - timedelta(days=days) if days is not None else None

    entries: list[tuple[datetime, dict[str, Any]]] = []
    skipped = 0
    text = hist_path.read_text(encoding="utf-8")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("query"), str):
            skipped += 1
            continue
        ts = _parse_timestamp(obj.get("timestamp"))
        if ts is None:
            skipped += 1
            continue
        if cutoff is not None and not (cutoff <= ts <= ref_now):
            continue
        entries.append((ts, obj))

    entries.sort(key=lambda item: item[0], reverse=True)
    result = [item[1] for item in entries]
    if limit is not None:
        result = result[:limit]
    return result, skipped


def _format_filters(filters: Any) -> str:
    if not isinstance(filters, dict) or not filters:
        return "none"
    parts = []
    for key, val in filters.items():
        if val is None or val is False or val == [] or val == "":
            continue
        if val is True:
            parts.append(key)
        elif isinstance(val, list):
            parts.append(f"{key}={','.join(str(v) for v in val)}")
        else:
            parts.append(f"{key}={val}")
    return ", ".join(parts) if parts else "none"


def format_history(entries: list[dict[str, Any]]) -> str:
    """Format recall history entries for human-readable CLI output."""
    if not entries:
        return "No recall history found."
    noun = "entry" if len(entries) == 1 else "entries"
    blocks = [f"Recall history ({len(entries)} {noun})"]
    for entry in entries:
        ts = _parse_timestamp(entry.get("timestamp"))
        ts_str = ts.strftime("%Y-%m-%d %H:%M:%S UTC") if ts else str(entry.get("timestamp", ""))
        query = json.dumps(entry.get("query", ""), ensure_ascii=False)
        filters_str = _format_filters(entry.get("filters"))
        ids = entry.get("returned_note_ids")
        ids_str = ", ".join(str(i) for i in ids) if isinstance(ids, list) and ids else "none"
        blocks.append(
            f"{ts_str}\nrecall {query}\nFilters: {filters_str}\nReturned notes: {ids_str}"
        )
    return "\n\n".join(blocks)
