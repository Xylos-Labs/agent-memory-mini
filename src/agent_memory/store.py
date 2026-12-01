"""File store: one JSON object per line (JSONL).

A record is a plain dict:
  {"id": "a1b2c3d4", "timestamp": "2026-11-29T11:30:00+00:00",
   "session": "default", "text": "...", "tags": ["bug", "api"]}

No server, no database, no API key. The file is the memory.
"""

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return secrets.token_hex(4)


def load_all(store_path: Path) -> list:
    """Return all records in file order. Missing file means no records."""
    if not store_path.exists():
        return []
    records = []
    for line in store_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        records.append(json.loads(line))
    return records


def initialize(store_path: Path) -> None:
    """Create the store directory and empty file if they are missing."""
    store_path.parent.mkdir(parents=True, exist_ok=True)
    store_path.touch(exist_ok=True)


def append(store_path: Path, text: str, tags=None, session: str = "default",
           timestamp: str | None = None) -> dict:
    """Append one record and return it. Raises ValueError on empty text."""
    text = (text or "").strip()
    if not text:
        raise ValueError("note text must not be empty")
    record = {
        "id": _new_id(),
        "timestamp": timestamp or _now_iso(),
        "session": session or "default",
        "text": text,
        "tags": sorted({t.strip().lower() for t in (tags or []) if t.strip()}),
    }
    store_path.parent.mkdir(parents=True, exist_ok=True)
    with store_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _find_record_index(records: list, record_id: str) -> int | None:
    prefix = (record_id or "").strip().lower()
    if not prefix:
        return None
    match = None
    for i, record in enumerate(records):
        if str(record.get("id", "")).lower().startswith(prefix):
            if match is not None:
                return None
            match = i
    return match


def find(store_path: Path, record_id: str) -> dict | None:
    """Read one record by id or unique id prefix without modifying the store."""
    records = load_all(store_path)
    index = _find_record_index(records, record_id)
    return records[index] if index is not None else None


def delete(store_path: Path, record_id: str) -> bool:
    """Delete by id or unique id prefix. Returns True if one was removed."""
    if not (record_id or "").strip():
        return False
    records = load_all(store_path)
    index = _find_record_index(records, record_id)
    if index is None:
        return False
    del records[index]
    write_all(store_path, records)
    return True


def write_all(store_path: Path, records: list) -> None:
    """Overwrite *store_path* with *records*."""
    store_path.parent.mkdir(parents=True, exist_ok=True)
    with store_path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
