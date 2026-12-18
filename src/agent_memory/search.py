"""Keyword, fuzzy, regex and exact phrase recall: simple, explainable, no embeddings.

Keyword recall ranks by BM25 over the notes being searched (text + tags):
term frequency saturates instead of counting without limit, rare query
terms weigh more than common ones (inverse document frequency), and long
notes are normalised down so the best note wins instead of the longest one.
The recency bonus from #117 stays on top of the BM25 score: it starts at
2 points for a note from today and halves every 30 days (1 at 30 days,
0.5 at 60 days, 0.25 at 90 days), so a recent note can still outrank an
older note, while BM25 decides between notes of a similar age. Ties break
by file order (newest stored first). Empty query returns newest first.
``--sort relevance`` is an alias for the default score order;
``--sort recency`` ignores the score entirely.

Fuzzy mode tolerates small typos: a query token matches a note token when
their edit distance is small (insert, delete, substitute or an adjacent
transposition each cost 1). Regex mode searches the query as a regular
expression over note text only, ignoring case.

Keyword mode also matches by prefix: a query token of at least 3 characters
matches a note token it starts, so `log` matches `login`, `logout` and
`logs`, while a shorter token such as `lo` must match exactly. An exact
match still ranks above a prefix match at an equal score.

The `search` command is a plain text search over note text only (tags do
not count as matches): see `search_text` for its ranking.
"""

import math
import re
from datetime import datetime, timezone

_TOKEN = re.compile(r"[a-z0-9]+")

RECENCY_HALF_LIFE_DAYS = 30
RECENCY_MAX_BONUS = 2.0

# Standard BM25 parameters: k1 controls how fast repeated terms saturate,
# b controls how strongly long notes are normalised down.
BM25_K1 = 1.5
BM25_B = 0.75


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


def _record_tokens(record: dict) -> list:
    """Tokens of one note: its text plus its tags, as keyword recall sees it."""
    haystack = " ".join([record.get("text") or "", " ".join(record.get("tags") or [])])
    return tokens(haystack)


def _term_frequency(token: str, doc_tokens: list) -> int:
    """Occurrences of a query token in a note, counting prefix matches.

    A query token of at least 3 characters also counts note tokens it
    starts, exactly as keyword matching has always behaved; shorter
    tokens must match exactly.
    """
    if len(token) < 3:
        return doc_tokens.count(token)
    return sum(1 for word in doc_tokens if word.startswith(token))


def bm25_scores(records: list, query_tokens: list) -> list:
    """BM25 score of every record for the query, aligned with `records`.

    Statistics (document frequency and average note length) come from
    `records` itself, so callers that filter first rank within the
    filtered set. Repeated query tokens count once. The inverse document
    frequency uses the positive form ln(1 + (N - df + 0.5) / (df + 0.5)),
    so a term present in every note still scores a little instead of
    zero or a negative value. No recency bonus is included here.
    """
    terms = list(dict.fromkeys(query_tokens))
    if not records or not terms:
        return [0.0] * len(records)
    docs = [_record_tokens(r) for r in records]
    avg_len = sum(len(d) for d in docs) / len(docs)
    if avg_len == 0:
        return [0.0] * len(records)
    frequencies = [[_term_frequency(t, d) for t in terms] for d in docs]
    idf = []
    for j in range(len(terms)):
        df = sum(1 for row in frequencies if row[j] > 0)
        idf.append(math.log(1 + (len(records) - df + 0.5) / (df + 0.5)))
    scores = []
    for doc, row in zip(docs, frequencies):
        length_norm = 1 - BM25_B + BM25_B * len(doc) / avg_len
        score = 0.0
        for tf, weight in zip(row, idf):
            if tf:
                score += weight * tf * (BM25_K1 + 1) / (tf + BM25_K1 * length_norm)
        scores.append(score)
    return scores


def score_record(
    record: dict,
    query_tokens: list,
    now: datetime | None = None,
    corpus: list | None = None,
) -> float:
    """BM25 score plus recency bonus for one record.

    BM25 needs corpus statistics, so pass the notes being searched as
    `corpus`; without it the record alone is the corpus, which keeps the
    score usable but makes every matched term equally rare.
    """
    records = corpus if corpus is not None else [record]
    try:
        index = records.index(record)
    except ValueError:
        index = None
    bm25 = bm25_scores(records, query_tokens)[index] if index is not None else 0.0
    return bm25 + recency_bonus(record, now)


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

    sort="score" (alias "relevance"): best BM25 score plus recency bonus
    first, newest first on ties (default).
    sort="recency": newest first, ignoring score.
    Keyword ranking is BM25 over `records` (term frequency, inverse
    document frequency and length normalisation), with a recency bonus on
    top: 2 points for a note from today, halving every 30 days. A keyword
    token of at least 3 characters also matches a note token it starts,
    with an exact match ranking above a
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
    # BM25 statistics cover every record handed in, matched or not; the
    # other modes keep their equal-score behaviour and skip it.
    bm25 = (
        bm25_scores(records, query_tokens)
        if query_tokens and not (exact or regex or fuzzy)
        else [0.0] * len(records)
    )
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
            # A record only matches on keyword hits (BM25 above zero);
            # the recency bonus ranks matches, it never turns a
            # non-match into one.
            if bm25[i] == 0:
                continue
            score = bm25[i] + recency_bonus(r, now)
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


def search_text(records: list, query: str, limit: int = 10) -> list:
    """Return up to `limit` records whose text matches *query*, best first.

    Matching is a case-insensitive substring search over note text only;
    tags never make a note match (use the CLI `--tag` filter for that).
    The query is split into words, so `log` finds `login` and a note only
    needs one query word to appear. Ranking, best first:

    1. more distinct query words found in the text;
    2. the whole query appearing as a phrase (whitespace normalised);
    3. more total occurrences of the query words;
    4. newest stored first, so ties break the same way as `recall`.

    A blank query matches nothing and returns an empty list; the CLI
    rejects a blank query before calling this.
    """
    terms = list(dict.fromkeys(query.casefold().split()))
    if not terms:
        return []
    phrase = " ".join(query.casefold().split())
    scored = []
    for i, record in enumerate(records):
        text = (record.get("text") or "").casefold()
        counts = [text.count(term) for term in terms]
        distinct = sum(1 for count in counts if count)
        if not distinct:
            continue
        phrase_hit = int(phrase in " ".join(text.split()))
        scored.append(((distinct, phrase_hit, sum(counts), i), record))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [record for _score, record in scored[:limit]]
