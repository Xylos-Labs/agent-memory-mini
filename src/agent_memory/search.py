"""Keyword and exact phrase recall: simple, explainable, no embeddings.

Score = number of query tokens found in text + tags, plus a recency bonus.
The bonus starts at 2 points for a note from today and halves every 30 days
(1 at 30 days, 0.5 at 60 days, 0.25 at 90 days), so a recent note can outrank
an older note with one more keyword hit, while keyword matches still decide
between notes of a similar age. Ties break by file order (newest stored
first). Empty query returns newest first.
"""

import re
from datetime import datetime, timezone

_TOKEN = re.compile(r"[a-z0-9]+")

RECENCY_HALF_LIFE_DAYS = 30
RECENCY_MAX_BONUS = 2.0


def tokens(text: str) -> list:
    return _TOKEN.findall((text or "").lower())


def _record_time(record: dict) -> datetime | None:
    """Note time from `timestamp`, falling back to `recorded_at`.

    Naive timestamps are read as UTC. Returns None when neither field parses.
    """
    for field in ("timestamp", "recorded_at"):
        raw = record.get(field)
        if not raw:
            continue
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None


def recency_bonus(record: dict, now: datetime | None = None) -> float:
    """Recency bonus for one record: up to 2 points, halving every 30 days.

    A note dated in the future counts as new. A record without a usable
    timestamp gets no bonus, so it ranks on keyword hits alone.
    """
    noted_at = _record_time(record)
    if noted_at is None:
        return 0.0
    now = now or datetime.now(timezone.utc)
    age_days = max(0.0, (now - noted_at).total_seconds() / 86400)
    return RECENCY_MAX_BONUS * 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)


def keyword_score(record: dict, query_tokens: list) -> int:
    """Number of query tokens found in the record text or tags."""
    haystack = " ".join([record.get("text", ""), " ".join(record.get("tags", []))])
    hay = set(tokens(haystack))
    return sum(1 for t in query_tokens if t in hay)


def score_record(record: dict, query_tokens: list, now: datetime | None = None) -> float:
    return keyword_score(record, query_tokens) + recency_bonus(record, now)


def recall(
    records: list,
    query: str,
    limit: int = 5,
    sort: str = "score",
    exact: bool = False,
    now: datetime | None = None,
) -> list:
    """Return up to `limit` records.

    sort="score": best score first, newest stored first on ties (default).
    sort="recency": newest stored first, ignoring score.
    exact=True: match a case-insensitive phrase in text only. Exact matches
    are not recency-weighted: all matches have equal scores, so both sort
    modes return newest first.
    """
    query_tokens = tokens(query)
    phrase = query.casefold() if exact else ""
    now = now or datetime.now(timezone.utc)
    scored = []
    for i, r in enumerate(records):
        if exact:
            if phrase not in r.get("text", "").casefold():
                continue
            score: float | int = 1
        elif query_tokens:
            # A record only matches on keyword hits; the recency bonus
            # ranks matches, it never turns a non-match into one.
            if keyword_score(r, query_tokens) == 0:
                continue
            score = score_record(r, query_tokens, now)
        else:
            score = 0
        scored.append((score, i, r))
    if sort == "recency":
        scored.sort(key=lambda s: s[1], reverse=True)
    else:
        scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [r for _, _, r in scored[:limit]]
