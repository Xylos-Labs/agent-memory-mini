import pytest

from agent_memory import search as search_mod


def _rec(text, tags=None):
    return {
        "id": "x",
        "timestamp": "2026-11-29T00:00:00+00:00",
        "session": "default",
        "text": text,
        "tags": tags or [],
    }


def test_recall_ranks_best_match_first():
    recs = [_rec("login bug fixed"), _rec("login page style"), _rec("database migration")]
    out = search_mod.recall(recs, "login bug")
    assert [r["text"] for r in out] == ["login bug fixed", "login page style"]


def test_recall_matches_tags():
    recs = [_rec("something else", tags=["auth"])]
    assert search_mod.recall(recs, "auth") == recs


def test_recall_no_match_is_empty():
    assert search_mod.recall([_rec("hello")], "zzz") == []


def test_recall_empty_query_is_newest_first():
    recs = [_rec("first"), _rec("second")]
    assert [r["text"] for r in search_mod.recall(recs, "", limit=2)] == ["second", "first"]


def test_recall_sort_recency_newest_first_ignoring_score():
    recs = [_rec("login bug fixed"), _rec("login page style")]
    out = search_mod.recall(recs, "login bug", sort="recency")
    assert [r["text"] for r in out] == ["login page style", "login bug fixed"]


def test_recall_sort_score_is_default():
    recs = [_rec("login bug fixed"), _rec("login page style")]
    out = search_mod.recall(recs, "login bug", sort="score")
    assert [r["text"] for r in out] == ["login bug fixed", "login page style"]
    assert [r["text"] for r in search_mod.recall(recs, "login bug")] == [
        "login bug fixed",
        "login page style",
    ]


@pytest.mark.parametrize("query", ["login bug", "LOGIN BUG"])
def test_recall_exact_matches_phrase_in_text_only(query):
    match = _rec("fixed the Login Bug today")
    recs = [
        match,
        _rec("bug in the login flow"),
        _rec("login page"),
        _rec("unrelated", tags=["login bug"]),
    ]
    assert search_mod.recall(recs, query, exact=True) == [match]


@pytest.mark.parametrize(
    "query, matching, other",
    [
        ("C++", "use C++ here", "use C here"),
        ("!!!", "done!!!", "done!"),
        ("CAFÉ", "meet at the café", "meet at the cafe"),
        ("STRASSE", "die Straße", "die Gasse"),
        ("login  bug", "fixed login  bug", "fixed login bug"),
    ],
)
def test_recall_exact_preserves_punctuation_whitespace_and_unicode(query, matching, other):
    match = _rec(matching)
    assert search_mod.recall([match, _rec(other)], query, exact=True) == [match]


@pytest.mark.parametrize("sort", ["score", "recency"])
def test_recall_exact_orders_matches_newest_first_and_limits(sort):
    recs = [
        _rec("login bug first"),
        _rec("login bug second"),
        _rec("login bug third"),
        _rec("bug in login"),
    ]
    assert search_mod.recall(recs, "login bug", limit=2, sort=sort, exact=True) == [
        recs[2],
        recs[1],
    ]


def test_recall_exact_empty_query_lists_newest():
    recs = [_rec("first"), _rec("second")]
    assert search_mod.recall(recs, "", exact=True) == recs[::-1]


def test_recall_exact_no_match_is_empty():
    assert search_mod.recall([_rec("hello")], "zzz", exact=True) == []
