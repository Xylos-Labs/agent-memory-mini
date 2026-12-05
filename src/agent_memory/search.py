"""Keyword, fuzzy, regex and exact phrase recall: simple, explainable, no embeddings.

Score = number of query tokens found in text + tags, plus a recency bonus.
The bonus starts at 2 points for a note from today and halves every 30 days
(1 at 30 days, 0.5 at 60 days, 0.25 at 90 days), so a recent note can outrank
an older note with one more keyword hit, while keyword matches still decide
between notes of a similar age. Ties break by file order (newest stored
first). Empty query returns newest first.
Score = number of query tokens found in text + tags.
Ties break by recency (newest first). Empty query returns newest first.

Fuzzy mode tolerates small typos: a query token matches a note token when
their edit distance is small (insert, delete, substitute or an adjacent
transposition each cost 1). Regex mode searches the query as a regular
expression over note text only, ignoring case.

Keyword mode also matches by prefix: a query token of at least 3 characters
matches a note token it starts, so `log` matches `login`, `logout` and
`logs`, while a shorter token such as `lo` must match exactly. An exact
match still ranks above a prefix match at an equal score.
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


def _prefix_matches(token: str, haystack: set) -> bool:
    """True when `token` matches a haystack token exactly or as its prefix.

    Tokens shorter than 3 characters must match exactly: a two-letter
    prefix matches too many words to be useful.
    """
    if token in haystack:
        return True
    if len(token) < 3:
        return False
    return any(word.startswith(token) for word in haystack)


def keyword_score(record: dict, query_tokens: list) -> int:
    """Number of query tokens found in the record text or tags.

    A query token counts when it matches a record token exactly or as a
    prefix of it (at least 3 characters); each token scores 1 either way.
    """
    haystack = " ".join([record.get("text", ""), " ".join(record.get("tags", []))])
    hay = set(tokens(haystack))
    return sum(1 for t in query_tokens if _prefix_matches(t, hay))


def exact_token_count(record: dict, query_tokens: list) -> int:
    """Number of query tokens that appear exactly in the record text or tags."""
    haystack = " ".join([record.get("text", ""), " ".join(record.get("tags", []))])
    hay = set(tokens(haystack))
    return sum(1 for t in query_tokens if t in hay)


def score_record(record: dict, query_tokens: list, now: datetime | None = None) -> float:
    return keyword_score(record, query_tokens) + recency_bonus(record, now)


def edit_distance(a: str, b: str) -> int:
    """Optimal string alignment distance between two strings.

    Insert, delete, substitute and an adjacent transposition each cost 1,
    so a swapped pair of letters (the most common typo) costs 1, not 2.
    """
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev_prev = None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            best = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and prev_prev is not None and ca == b[j - 2] and a[i - 2] == cb:
                best = min(best, prev_prev[j - 2] + 1)
            cur.append(best)
        prev_prev, prev = prev, cur
    return prev[-1]


def _fuzzy_matches(token: str, haystack: set) -> bool:
    """True when `token` matches a haystack token exactly or with a small typo.

    Tokens shorter than 3 characters must match exactly: one edit in two
    letters is not a typo, it is a different word. Longer tokens allow one
    edit, or two edits once the token is at least 6 characters long.
    """
    if token in haystack:
        return True
    if len(token) < 3:
        return False
    allowance = 2 if len(token) >= 6 else 1
    return any(edit_distance(token, word) <= allowance for word in haystack)


def fuzzy_score_record(record: dict, query_tokens: list) -> int:
    haystack = " ".join([record.get("text", ""), " ".join(record.get("tags", []))])
    hay = set(tokens(haystack))
    return sum(1 for t in query_tokens if _fuzzy_matches(t, hay))


def compile_regex(query: str) -> "re.Pattern":
    """Compile a recall pattern, searching note text ignoring case.

    Raises re.error for an invalid pattern; callers turn that into a
    user-facing error.
    """
    return re.compile(query, re.IGNORECASE)


def recall(
    records: list,
    query: str,
    limit: int = 5,
    sort: str = "score",
    exact: bool = False,
    fuzzy: bool = False,
    regex: bool = False,
    now: datetime | None = None,
) -> list:
    """Return up to `limit` records.

    sort="score": best score first, newest first on ties (default).
    sort="recency": newest first, ignoring score.
    Keyword scores add a recency bonus: 2 points for a note from today,
    halving every 30 days. A keyword token of at least 3 characters also
    matches a note token it starts, with an exact match ranking above a
    prefix match at an equal score; shorter tokens must match exactly.
    exact=True: match a case-insensitive phrase in text only. All matches have
    equal scores, so both sort modes return newest first.
    fuzzy=True: match query tokens tolerantly, so a small typo still matches.
    Each query token scores 1 when it fuzzy-matches a token in text or tags.
    regex=True: treat the query as a regular expression over note text only,
    ignoring case. All matches have equal scores, so both sort modes return
    newest first. Raises re.error for an invalid pattern.
    """
    query_tokens = tokens(query)
    phrase = query.casefold() if exact else ""
    pattern = compile_regex(query) if regex else None
    now = now or datetime.now(timezone.utc)
    scored = []
    for i, r in enumerate(records):
        score: float = 0.0
        exact_count = 0
        if exact:
            score = int(phrase in r.get("text", "").casefold())
        elif regex:
            score = int(pattern is not None and pattern.search(r.get("text", "")) is not None)
        elif fuzzy:
            score = fuzzy_score_record(r, query_tokens) if query_tokens else 0
        elif query_tokens:
            # A record only matches on keyword hits; the recency bonus
            # ranks matches, it never turns a non-match into one.
            if keyword_score(r, query_tokens) == 0:
                continue
            score = score_record(r, query_tokens, now)
            exact_count = exact_token_count(r, query_tokens)
        else:
            score = 0
        scored.append((score, exact_count, i, r))
    # Keep only matches when there is a query; empty query lists newest.
    if query_tokens or exact or regex:
        scored = [s for s in scored if s[0] > 0]
    if sort == "recency":
        scored.sort(key=lambda s: s[2], reverse=True)
    else:
        # Exact matches rank above prefix matches at an equal score; the
        # recency bonus still orders within each group.
        scored.sort(key=lambda s: (s[0], s[1], s[2]), reverse=True)
    return [r for _, _, _, r in scored[:limit]]
