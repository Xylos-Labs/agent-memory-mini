"""Extractive summary: counts only, no LLM, no invented content.

Returns counts by tag and by session, total notes, and the newest notes.
"""

from collections import Counter
from datetime import datetime, timedelta, timezone


def recent_records(records: list, days: int) -> list:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days) if days else None
    recent = []
    for r in records:
        try:
            ts = datetime.fromisoformat(str(r.get("timestamp", "")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if cutoff is None or ts >= cutoff:
            recent.append(r)
    return recent


def count_sessions(records: list) -> dict[str, int]:
    return dict(Counter(r.get("session", "default") for r in records).most_common())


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
    }
