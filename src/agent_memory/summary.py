"""Extractive summary: counts only, no LLM, no invented content.

Returns counts by tag, session, and UTC day, total notes, and the newest notes.
"""

from collections import Counter
from datetime import datetime, timedelta, timezone


def _record_timestamp(record: dict) -> datetime:
    return datetime.fromisoformat(str(record.get("timestamp", "")).replace("Z", "+00:00"))


def _utc_day(timestamp: datetime) -> str:
    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(timezone.utc)
    return timestamp.date().isoformat()


def recent_records(records: list, days: int) -> list:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days) if days else None
    recent = []
    for r in records:
        try:
            ts = _record_timestamp(r)
        except ValueError:
            continue
        if cutoff is None or ts >= cutoff:
            recent.append(r)
    return recent


def count_sessions(records: list) -> dict[str, int]:
    return dict(Counter(r.get("session", "default") for r in records).most_common())


def count_tags(records: list) -> dict[str, int]:
    """Count tags across records, ordered by frequency then tag name."""
    counts = Counter(t for r in records for t in r.get("tags", []))
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def summarise(records: list, days: int = 7) -> dict:
    recent = recent_records(records, days)
    tag_counts = Counter(t for r in recent for t in r.get("tags", []))
    return {
        "days": days,
        "total": len(records),
        "recent": len(recent),
        "by_tag": dict(tag_counts.most_common()),
        "by_session": count_sessions(recent),
        "latest": recent[-5:][::-1],
        "by_day": dict(Counter(_utc_day(_record_timestamp(r)) for r in recent)),
    }
