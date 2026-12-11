"""File store: one JSON object per line (JSONL).

A record is a plain dict:
  {"id": "a1b2c3d4", "timestamp": "2026-11-29T11:30:00+00:00",
   "recorded_at": "2026-11-29T11:30:00+00:00",
   "session": "default", "text": "...", "tags": ["bug", "api"]}

`recorded_at` is always set to the moment the note was stored. A decision
note may also carry `policy_key`, `scope`, `effective_from`, `valid_until`,
and `supersedes` (see resolve.py).

No server, no database, no API key. The file is the memory.

Every write takes the exclusive store lock (see locking.py), so two
processes writing at once are serialised and no note is lost.

An encrypted store holds one envelope line instead of JSONL (see
crypto.py). The store functions take an optional `passphrase`: loading or
writing an encrypted store without one raises EncryptedStoreError, and a
wrong one raises crypto.DecryptionError. Writing never silently
downgrades an encrypted store to plain text: write_all without a
passphrase refuses an encrypted file, and a wrong passphrase fails
before anything is written, so the file is never corrupted by a bad
unlock attempt.
"""

import json
import re
import secrets
import shutil
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import crypto as crypto_mod
from . import locking as locking_mod


class EncryptedStoreError(ValueError):
    """The store is encrypted and no passphrase was provided."""


def is_encrypted(store_path: Path) -> bool:
    """True when the store file holds an encryption envelope."""
    if not store_path.exists():
        return False
    return crypto_mod.is_encrypted_text(store_path.read_text(encoding="utf-8"))


def _read_text(store_path: Path) -> str:
    if not store_path.exists():
        return ""
    return store_path.read_text(encoding="utf-8")


def _parse_jsonl(text: str) -> list:
    records = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        records.append(json.loads(line))
    return records


def _dump_jsonl(records: list) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return secrets.token_hex(4)


def normalize_tags(tags) -> list:
    """Lowercase, strip, dedupe and sort tags; drop empties and non-strings.

    This is the one place tag normalization lives: every write path and
    every read path goes through it, so a tag is stored once no matter
    how it was typed ("Bug", " bug ", "BUG" all become "bug").
    """
    return sorted({t.strip().lower() for t in (tags or []) if isinstance(t, str) and t.strip()})


def load_all(store_path: Path, passphrase: str | None = None) -> list:
    """Return all records in file order. Missing file means no records.

    An encrypted store needs its passphrase: without one this raises
    EncryptedStoreError, with a wrong one crypto.DecryptionError.
    A passphrase is ignored for a plain store.

    Tags on every record are normalized on the way out, so notes stored
    before normalization (mixed case, surrounding spaces, duplicates)
    come back in the same canonical form as new notes.
    """
    text = _read_text(store_path)
    if crypto_mod.is_encrypted_text(text):
        if passphrase is None:
            raise EncryptedStoreError("store is encrypted; a passphrase is required")
        text = crypto_mod.decrypt_text(text.strip().splitlines()[0], passphrase)
    records = _parse_jsonl(text)
    for record in records:
        if isinstance(record.get("tags"), list):
            record["tags"] = normalize_tags(record["tags"])
    return records


def _parse_timestamp(value) -> datetime | None:
    """Parse an ISO 8601 timestamp into an aware datetime, or None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


DUPLICATE_WINDOW_HOURS = 24


def find_recent_duplicate(records: list, text: str, hours: int = DUPLICATE_WINDOW_HOURS, now=None):
    """Return the most recent record with the same text, or None.

    The comparison is exact text, case-insensitive, after trimming, and
    only records saved (``recorded_at``, falling back to ``timestamp``)
    within the last *hours* hours count. Used by ``remember`` to warn
    about a copy-paste repeat without blocking it.
    """
    target = (text or "").strip().casefold()
    if not target:
        return None
    moment = now or datetime.now(timezone.utc)
    best = None
    best_when = None
    for record in records:
        if (record.get("text") or "").strip().casefold() != target:
            continue
        when = _parse_timestamp(record.get("recorded_at") or record.get("timestamp"))
        if when is None:
            continue
        age_seconds = (moment - when).total_seconds()
        if age_seconds < 0 or age_seconds > hours * 3600:
            continue
        if best_when is None or when > best_when:
            best, best_when = record, when
    return best


def initialize(store_path: Path, passphrase: str | None = None) -> None:
    """Create the store directory and empty file if they are missing.

    With a passphrase the new file is an encrypted empty store. An
    existing empty plain file is replaced with an encrypted empty one;
    a file that already holds notes is left alone.
    """
    store_path.parent.mkdir(parents=True, exist_ok=True)
    if not store_path.exists():
        if passphrase is None:
            store_path.touch(exist_ok=True)
        else:
            with locking_mod.acquire(store_path):
                _write_encrypted(store_path, [], passphrase)
        return
    if passphrase is not None and not is_encrypted(store_path) and store_path.stat().st_size == 0:
        with locking_mod.acquire(store_path):
            _write_encrypted(store_path, [], passphrase)


def append(
    store_path: Path,
    text: str,
    tags=None,
    session: str = "default",
    timestamp: str | None = None,
    policy_key: str | None = None,
    scope: str | None = None,
    effective_from: str | None = None,
    valid_until: str | None = None,
    supersedes: str | None = None,
    passphrase: str | None = None,
    extra: dict | None = None,
) -> dict:
    """Append one record and return it. Raises ValueError on empty text.

    `recorded_at` is always set to now: it is when the evidence was actually
    received, so `--date` (which only backdates `timestamp`) never changes
    it. Decision fields are stored only when supplied; `effective_from`
    defaults to `recorded_at` and `scope` defaults to "all" for a decision
    note. Tags are normalized (see normalize_tags): lowercased, stripped,
    deduplicated and sorted, with empty tags dropped.

    An encrypted store is rewritten whole (decrypt, append, re-encrypt)
    instead of appending one line, so the file never holds a mix of plain
    and encrypted data. A missing passphrase, or a wrong one, raises
    before anything is written.
    note. `extra` adds caller-supplied fields, e.g. `compacted_from`.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("note text must not be empty")
    recorded_at = _now_iso()
    record = {
        "id": _new_id(),
        "timestamp": timestamp or recorded_at,
        "recorded_at": recorded_at,
        "session": session or "default",
        "text": text,
        "tags": normalize_tags(tags),
    }
    if policy_key:
        record["policy_key"] = policy_key.strip()
        record["scope"] = (scope or "all").strip().lower()
        record["effective_from"] = effective_from or recorded_at
        if valid_until:
            record["valid_until"] = valid_until
        if supersedes:
            record["supersedes"] = supersedes
    if extra:
        record.update(extra)
    store_path.parent.mkdir(parents=True, exist_ok=True)
    with locking_mod.acquire(store_path):
        if is_encrypted(store_path):
            if passphrase is None:
                raise EncryptedStoreError("store is encrypted; a passphrase is required")
            records = load_all(store_path, passphrase=passphrase)
            records.append(record)
            _write_all(store_path, records, passphrase=passphrase)
            return record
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


def find(store_path: Path, record_id: str, passphrase: str | None = None) -> dict | None:
    """Read one record by id or unique id prefix without modifying the store."""
    records = load_all(store_path, passphrase=passphrase)
    index = _find_record_index(records, record_id)
    return records[index] if index is not None else None


def update(
    store_path: Path,
    record_id: str,
    text: str | None = None,
    tags: list | None = None,
    passphrase: str | None = None,
) -> dict | None:
    """Update a note by id or unique id prefix. Returns the updated record.

    Only the supplied fields change: `text` and/or `tags` are replaced,
    while the id, timestamp and every other field are kept. Returns None
    when no unique note matches. Raises ValueError on empty text.
    """
    if not (record_id or "").strip():
        return None
    if text is not None and not text.strip():
        raise ValueError("note text must not be empty")
    records = load_all(store_path, passphrase=passphrase)
    index = _find_record_index(records, record_id)
    if index is None:
        return None
    record = dict(records[index])
    if text is not None:
        record["text"] = text.strip()
    if tags is not None:
        record["tags"] = sorted({t.strip().lower() for t in tags if t.strip()})
    records[index] = record
    write_all(store_path, records, passphrase=passphrase)
    return record


def delete(store_path: Path, record_id: str, passphrase: str | None = None) -> bool:
    """Delete by id or unique id prefix. Returns True if one was removed."""
    if not (record_id or "").strip():
        return False
    with locking_mod.acquire(store_path):
        records = load_all(store_path, passphrase=passphrase)
        index = _find_record_index(records, record_id)
        if index is None:
            return False
        del records[index]
        _write_all(store_path, records, passphrase=passphrase)
    return True


def delete_by_session(store_path: Path, session: str, passphrase: str | None = None) -> int:
    """Delete every record in *session*. Returns how many were removed."""
    records = load_all(store_path, passphrase=passphrase)
    keep = [r for r in records if r.get("session") != session]
    deleted = len(records) - len(keep)
    if deleted:
        write_all(store_path, keep, passphrase=passphrase)
    return deleted


def delete_by_tag(store_path: Path, tag: str, passphrase: str | None = None) -> int:
    """Delete every record carrying *tag*. Returns how many were removed.

    Tags are stored lowercased and sorted by append, so matching is
    case-insensitive and ignores surrounding whitespace. A missing or
    empty store deletes nothing.
    """
    tag = (tag or "").strip().lower()
    if not tag:
        return 0
    records = load_all(store_path, passphrase=passphrase)
    keep = [r for r in records if tag not in [str(t).lower() for t in r.get("tags", [])]]
    deleted = len(records) - len(keep)
    if deleted:
        write_all(store_path, keep, passphrase=passphrase)
    return deleted


def _write_encrypted(store_path: Path, records: list, passphrase: str) -> None:
    """Write *records* as one encryption envelope line."""
    store_path.parent.mkdir(parents=True, exist_ok=True)
    envelope = crypto_mod.encrypt_text(_dump_jsonl(records), passphrase)
    store_path.write_text(envelope + "\n", encoding="utf-8")


def write_all(store_path: Path, records: list, passphrase: str | None = None) -> None:
    """Overwrite *store_path* with *records*, keeping its current form.

    An encrypted store stays encrypted and needs its passphrase; without
    one this raises EncryptedStoreError rather than silently downgrading
    the file to plain text. A plain store stays plain and a passphrase
    passed for it is ignored. Use encrypt_store to change the form.

    The write holds the exclusive store lock (see locking.py), so two
    processes rewriting the store at once cannot interleave.
    """
    store_path.parent.mkdir(parents=True, exist_ok=True)
    with locking_mod.acquire(store_path):
        _write_all(store_path, records, passphrase=passphrase)


def _write_all(store_path: Path, records: list, passphrase: str | None = None) -> None:
    """Write *records* to *store_path* without taking the lock.

    Callers must already hold the lock (see write_all, append, delete).
    """
    if is_encrypted(store_path):
        if passphrase is None:
            raise EncryptedStoreError("store is encrypted; a passphrase is required")
        _write_encrypted(store_path, records, passphrase)
        return
    with store_path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def encrypt_store(store_path: Path, passphrase: str) -> None:
    """Encrypt a plain store in place. Raises ValueError if already encrypted.

    A missing file becomes an encrypted empty store.
    """
    if is_encrypted(store_path):
        raise ValueError("store is already encrypted")
    with locking_mod.acquire(store_path):
        records = load_all(store_path)
        _write_encrypted(store_path, records, passphrase)


def decrypt_store(store_path: Path, passphrase: str) -> None:
    """Decrypt an encrypted store in place. Raises ValueError if not encrypted.

    The passphrase is verified by decrypting first; a wrong passphrase
    raises crypto.DecryptionError and the file is left untouched.
    """
    if not is_encrypted(store_path):
        raise ValueError("store is not encrypted")
    with locking_mod.acquire(store_path):
        records = load_all(store_path, passphrase=passphrase)
        store_path.parent.mkdir(parents=True, exist_ok=True)
        with store_path.open("w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")


def backup(store_path: Path, now: datetime | None = None) -> Path:
    """Copy *store_path* to a UTC timestamped backup in the same directory."""
    if not store_path.is_file():
        raise FileNotFoundError(store_path)
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = moment.strftime("%Y-%m-%dT%H%M%S")
    dest = store_path.parent / f"backup-{stamp}.jsonl"
    shutil.copy2(store_path, dest)
    return dest


def list_backups(store_path: Path) -> list[Path]:
    """Find backup files beside the store, ordered by newest modification time."""
    resolved_store = store_path.resolve()
    backups = []
    for path in store_path.parent.glob("backup-*.jsonl"):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode) and path.resolve() != resolved_store:
            backups.append((path, info.st_mtime_ns))
    # Filename timestamps break mtime ties: backup() copies the store with
    # copy2, so two backups of an unchanged store share one mtime while the
    # later-created one carries the later timestamp in its name.
    backups.sort(key=lambda item: item[0].name, reverse=True)
    backups.sort(key=lambda item: -item[1])
    return [path for path, _ in backups]


def parse_older_than(value: str) -> int | None:
    """Parse a duration in whole days, written as digits followed by d."""
    match = re.fullmatch(r"([0-9]+)d", value)
    return int(match[1]) if match else None


def validate_store(store_path: Path) -> tuple[int, int, list[tuple[int, str]]]:
    """Validate each non-empty line in *store_path*.

    Returns ``(checked, valid, errors)`` where ``errors`` is a list of
    ``(line_number, reason)`` tuples (1-based). Missing store returns
    ``(0, 0, [])``.
    """
    if not store_path.exists():
        return 0, 0, []
    checked = 0
    valid = 0
    errors: list[tuple[int, str]] = []
    for lineno, raw_line in enumerate(store_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        checked += 1
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            errors.append((lineno, "not valid JSON"))
            continue
        if not isinstance(obj, dict):
            errors.append((lineno, "not a JSON object"))
            continue
        missing = []
        if not isinstance(obj.get("id"), str) or not obj["id"].strip():
            missing.append("missing id")
        if not isinstance(obj.get("text"), str) or not obj["text"].strip():
            missing.append("missing text")
        if missing:
            errors.append((lineno, ", ".join(missing)))
            continue
        valid += 1
    return checked, valid, errors


def fix_store(
    store_path: Path, now: datetime | None = None
) -> tuple[list[str], list[tuple[int, str]], Path | None]:
    """Fix the store problems `doctor --fix` can repair safely.

    Returns ``(fixes, remaining, backup_path)``: ``fixes`` is one
    human-readable message per repair, ``remaining`` is a list of
    ``(line_number, reason)`` for lines that cannot be fixed safely, and
    ``backup_path`` is the backup taken before rewriting (None when
    nothing was changed, so no backup is created either).

    Repaired: a missing trailing newline at end of file; duplicate note
    ids (the first keeps its id, the rest are re-assigned fresh ids that
    collide with no existing or newly assigned id); a ``timestamp`` or
    ``recorded_at`` that is present but does not parse, replaced with a
    fallback that preserves file order -- the previous valid timestamp
    plus one second (the midpoint when that would reach the next valid
    one), else the next valid timestamp minus one second, else ``now``
    plus one second per successive bad note. A record without a
    timestamp key at all is left alone.

    Unfixable lines (invalid JSON, not an object, missing id or text)
    are reported in ``remaining`` and preserved byte-for-byte, as are
    blank lines. A missing store needs no fix; an encrypted store
    raises EncryptedStoreError.
    """
    if not store_path.exists():
        return [], [], None
    if is_encrypted(store_path):
        raise EncryptedStoreError("store is encrypted; a passphrase is required")
    raw_lines = store_path.read_text(encoding="utf-8").splitlines(keepends=True)

    records: list[dict | None] = []
    remaining: list[tuple[int, str]] = []
    for lineno, raw_line in enumerate(raw_lines, start=1):
        if not raw_line.strip():
            records.append(None)
            continue
        try:
            obj = json.loads(raw_line)
        except json.JSONDecodeError:
            records.append(None)
            remaining.append((lineno, "not valid JSON"))
            continue
        if not isinstance(obj, dict):
            records.append(None)
            remaining.append((lineno, "not a JSON object"))
            continue
        missing = []
        if not isinstance(obj.get("id"), str) or not obj["id"].strip():
            missing.append("missing id")
        if not isinstance(obj.get("text"), str) or not obj["text"].strip():
            missing.append("missing text")
        if missing:
            records.append(None)
            remaining.append((lineno, ", ".join(missing)))
            continue
        records.append(obj)

    base_now = now or datetime.now(timezone.utc)
    fallback_count = 0
    # Effective timestamp per line, for file-order fallbacks: the
    # record's parseable timestamp (else recorded_at), updated as bad
    # timestamps are fixed so later notes order after them.
    effective: list[datetime | None] = []
    for record in records:
        if record is None:
            effective.append(None)
        else:
            effective.append(
                _parse_timestamp(record.get("timestamp"))
                or _parse_timestamp(record.get("recorded_at"))
            )

    def fallback_value(prev: datetime | None, nxt: datetime | None) -> datetime:
        nonlocal fallback_count
        if prev is not None:
            candidate = prev + timedelta(seconds=1)
            if nxt is not None and candidate >= nxt:
                candidate = prev + (nxt - prev) / 2
                if candidate <= prev:
                    candidate = nxt - timedelta(seconds=1)
            return candidate
        if nxt is not None:
            return nxt - timedelta(seconds=1)
        fallback_count += 1
        return base_now + timedelta(seconds=fallback_count)

    fixes: list[str] = []
    changed: set[int] = set()
    used_ids = {r["id"] for r in records if r is not None}
    kept_ids: set[str] = set()
    for index, record in enumerate(records):
        if record is None:
            continue
        lineno = index + 1
        if record["id"] in kept_ids:
            new_id = _new_id()
            while new_id in used_ids:
                new_id = _new_id()
            old_id = record["id"]
            record["id"] = new_id
            used_ids.add(new_id)
            kept_ids.add(new_id)
            fixes.append(
                f"duplicate id {old_id} on line {lineno} "
                f"(kept first occurrence, reassigned to {new_id})"
            )
            changed.add(index)
        else:
            kept_ids.add(record["id"])
        bad_fields = [
            field
            for field in ("timestamp", "recorded_at")
            if field in record and _parse_timestamp(record[field]) is None
        ]
        if bad_fields:
            # One fallback per bad note, anchored on the nearest valid
            # timestamps around it. A bad `recorded_at` orders after the
            # note's own valid `timestamp`; a bad `timestamp` orders
            # before the note's own valid `recorded_at`.
            prev_record = next((t for t in reversed(effective[:index]) if t is not None), None)
            next_record = next((t for t in effective[index + 1 :] if t is not None), None)
            if bad_fields == ["recorded_at"]:
                prev = _parse_timestamp(record.get("timestamp")) or prev_record
                nxt = next_record
            else:
                prev = prev_record
                nxt = _parse_timestamp(record.get("recorded_at")) or next_record
            fallback = fallback_value(prev, nxt)
            fallback_iso = fallback.isoformat()
            for field in bad_fields:
                record[field] = fallback_iso
                fixes.append(f"unparseable {field} on line {lineno} (replaced with {fallback_iso})")
            changed.add(index)
            effective[index] = _parse_timestamp(record.get("timestamp")) or _parse_timestamp(
                record.get("recorded_at")
            )

    newline_fix = False
    if raw_lines and not raw_lines[-1].endswith("\n") and records[-1] is not None:
        newline_fix = True
        fixes.append("missing trailing newline")

    if not fixes:
        return [], remaining, None
    with locking_mod.acquire(store_path):
        backup_path = backup(store_path, now=now)
        outputs = list(raw_lines)
        for index in changed:
            outputs[index] = json.dumps(records[index], ensure_ascii=False) + "\n"
        if newline_fix and len(raw_lines) - 1 not in changed:
            outputs[-1] = raw_lines[-1] + "\n"
        store_path.write_text("".join(outputs), encoding="utf-8")
    return fixes, remaining, backup_path
