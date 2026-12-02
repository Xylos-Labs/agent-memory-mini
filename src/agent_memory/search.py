"""Keyword and exact phrase recall: simple, explainable, no embeddings.

Score = number of query tokens found in text + tags.
Ties break by recency (newest first). Empty query returns newest first.
"""

import re

_TOKEN = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list:
    return _TOKEN.findall((text or "").lower())


def score_record(record: dict, query_tokens: list) -> int:
    haystack = " ".join([record.get("text", ""), " ".join(record.get("tags", []))])
    hay = set(tokens(haystack))
    return sum(1 for t in query_tokens if t in hay)


def recall(records: list, query: str, limit: int = 5, sort: str = "score",
           exact: bool = False) -> list:
    """Return up to `limit` records.

    sort="score": best score first, newest first on ties (default).
    sort="recency": newest first, ignoring score.
    exact=True: match a case-insensitive phrase in text only. All matches have
    equal scores, so both sort modes return newest first.
    """
    query_tokens = tokens(query)
    phrase = query.casefold() if exact else ""
    scored = []
    for i, r in enumerate(records):
        if exact:
            score = int(phrase in r.get("text", "").casefold())
        else:
            score = score_record(r, query_tokens) if query_tokens else 0
        scored.append((score, i, r))
    # Keep only matches when there is a query; empty query lists newest.
    if query_tokens or exact:
        scored = [s for s in scored if s[0] > 0]
    if sort == "recency":
        scored.sort(key=lambda s: s[1], reverse=True)
    else:
        scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [r for _, _, r in scored[:limit]]
