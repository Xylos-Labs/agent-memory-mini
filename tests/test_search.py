import re
from datetime import datetime, timedelta, timezone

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


def _rec_at(text, when, tags=None):
    rec = _rec(text, tags)
    rec["timestamp"] = when.isoformat()
    return rec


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


def test_recall_recency_ranks_newer_first_on_equal_keyword_score():
    now = datetime.now(timezone.utc)
    recs = [
        _rec_at("old login note", now - timedelta(days=90)),
        _rec_at("new login note", now),
    ]
    out = search_mod.recall(recs, "login", now=now)
    assert [r["text"] for r in out] == ["new login note", "old login note"]


def test_recall_recency_bonus_halves_every_30_days():
    now = datetime.now(timezone.utc)
    assert search_mod.score_record(_rec_at("login note", now), ["login"], now) == 3.0
    assert (
        search_mod.score_record(_rec_at("login note", now - timedelta(days=30)), ["login"], now)
        == 2.0
    )
    assert (
        search_mod.score_record(_rec_at("login note", now - timedelta(days=90)), ["login"], now)
        == 1.25
    )


def test_recall_recency_outranks_older_note_with_more_keyword_hits():
    now = datetime.now(timezone.utc)
    recs = [
        _rec_at("login bug fixed long ago", now - timedelta(days=90)),
        _rec_at("login page style", now),
    ]
    out = search_mod.recall(recs, "login bug", now=now)
    assert [r["text"] for r in out] == ["login page style", "login bug fixed long ago"]


def test_recall_recency_bonus_never_creates_a_match():
    now = datetime.now(timezone.utc)
    recs = [_rec_at("unrelated note", now)]
    assert search_mod.recall(recs, "login", now=now) == []


def test_recall_recency_sort_ignores_score_and_bonus():
    now = datetime.now(timezone.utc)
    recs = [
        _rec_at("login page style", now),
        _rec_at("login bug fixed long ago", now - timedelta(days=90)),
    ]
    out = search_mod.recall(recs, "login bug", sort="recency", now=now)
    assert [r["text"] for r in out] == [
        "login bug fixed long ago",
        "login page style",
    ]


def test_recall_record_without_timestamp_ranks_on_keywords_only():
    now = datetime.now(timezone.utc)
    undated = {"id": "x", "session": "default", "text": "login page", "tags": []}
    assert search_mod.score_record(undated, ["login"], now) == 1.0
    assert search_mod.recall([undated], "login", now=now) == [undated]


def test_recall_recency_falls_back_to_recorded_at():
    now = datetime.now(timezone.utc)
    rec = _rec_at("login page", now)
    rec["timestamp"] = "not-a-date"
    rec["recorded_at"] = now.isoformat()
    assert search_mod.score_record(rec, ["login"], now) == 3.0


def test_recall_recency_treats_naive_timestamp_as_utc():
    now = datetime(2026, 11, 29, tzinfo=timezone.utc)
    rec = _rec_at("login page", now)
    rec["timestamp"] = "2026-11-29T00:00:00"
    assert search_mod.score_record(rec, ["login"], now) == 3.0


@pytest.mark.parametrize(
    "a, b, distance",
    [
        ("logni", "login", 1),
        ("login", "logout", 3),
        ("kitten", "sitting", 3),
        ("bug", "bog", 1),
        ("same", "same", 0),
        ("", "abc", 3),
    ],
)
def test_edit_distance_counts_transposition_as_one(a, b, distance):
    assert search_mod.edit_distance(a, b) == distance


def test_recall_fuzzy_matches_transposed_typo():
    recs = [_rec("login bug fixed"), _rec("database migration")]
    assert search_mod.recall(recs, "logni bug", fuzzy=True) == [recs[0]]


def test_recall_fuzzy_matches_substituted_typo():
    recs = [_rec("login bug fixed"), _rec("database migration")]
    assert search_mod.recall(recs, "bog", fuzzy=True) == [recs[0]]


def test_recall_fuzzy_matches_tags():
    recs = [_rec("something else", tags=["auth"])]
    assert search_mod.recall(recs, "auht", fuzzy=True) == recs


def test_recall_fuzzy_is_case_insensitive():
    recs = [_rec("login bug fixed")]
    assert search_mod.recall(recs, "LOGNI BUG", fuzzy=True) == recs


def test_recall_fuzzy_ranks_best_match_first():
    recs = [_rec("login page style"), _rec("login bug fixed")]
    out = search_mod.recall(recs, "logni bug", fuzzy=True)
    assert [r["text"] for r in out] == ["login bug fixed", "login page style"]


def test_recall_fuzzy_no_match_is_empty():
    assert search_mod.recall([_rec("hello")], "zzz", fuzzy=True) == []


def test_recall_fuzzy_short_tokens_need_exact_match():
    # One edit in two letters is a different word, not a typo.
    assert search_mod.recall([_rec("go to the shop")], "og", fuzzy=True) == []


def test_recall_fuzzy_empty_query_lists_newest():
    recs = [_rec("first"), _rec("second")]
    assert search_mod.recall(recs, "", fuzzy=True) == recs[::-1]


def test_recall_fuzzy_sort_recency_newest_first_ignoring_score():
    recs = [_rec("login page style"), _rec("login bug fixed")]
    out = search_mod.recall(recs, "logni bug", sort="recency", fuzzy=True)
    assert [r["text"] for r in out] == ["login bug fixed", "login page style"]


def test_recall_regex_matches_pattern_in_text():
    recs = [_rec("fixed bug #42 in login"), _rec("login page style")]
    assert search_mod.recall(recs, "bug #[0-9]+", regex=True) == [recs[0]]


def test_recall_regex_is_case_insensitive():
    recs = [_rec("fixed Bug #42 in login")]
    assert search_mod.recall(recs, "BUG #[0-9]+", regex=True) == recs


def test_recall_regex_does_not_search_tags():
    recs = [_rec("nothing here", tags=["bug #42"])]
    assert search_mod.recall(recs, "bug #[0-9]+", regex=True) == []


def test_recall_regex_no_match_is_empty():
    assert search_mod.recall([_rec("hello")], "bug #[0-9]+", regex=True) == []


@pytest.mark.parametrize("sort", ["score", "recency"])
def test_recall_regex_orders_matches_newest_first_and_limits(sort):
    recs = [
        _rec("fixed bug #1 first"),
        _rec("fixed bug #2 second"),
        _rec("fixed bug #3 third"),
        _rec("bug without number"),
    ]
    assert search_mod.recall(recs, "bug #[0-9]+", limit=2, sort=sort, regex=True) == [
        recs[2],
        recs[1],
    ]


def test_recall_regex_invalid_pattern_raises():
    with pytest.raises(re.error):
        search_mod.recall([_rec("hello")], "bug [", regex=True)


def test_recall_prefix_matches_words_starting_with_query():
    recs = [
        _rec("login page style"),
        _rec("logout flow"),
        _rec("check the logs"),
        _rec("database migration"),
    ]
    out = search_mod.recall(recs, "log", limit=10)
    assert [r["text"] for r in out] == [
        "check the logs",
        "logout flow",
        "login page style",
    ]


def test_recall_short_query_does_not_prefix_match():
    recs = [_rec("login page style"), _rec("logout flow"), _rec("check the logs")]
    assert search_mod.recall(recs, "lo") == []


def test_recall_exact_match_ranks_above_prefix_match():
    recs = [_rec("login page"), _rec("log entry")]
    out = search_mod.recall(recs, "log")
    assert [r["text"] for r in out] == ["log entry", "login page"]


def test_recall_prefix_matches_tags():
    recs = [_rec("something else", tags=["logging"])]
    assert search_mod.recall(recs, "log") == recs


def test_recall_three_char_token_matches_exact_and_prefix():
    recs = [_rec("bug in the code"), _rec("bugs in the code"), _rec("unrelated")]
    out = search_mod.recall(recs, "bug", limit=10)
    assert [r["text"] for r in out] == ["bug in the code", "bugs in the code"]


def test_recall_short_token_still_matches_exactly():
    assert search_mod.recall([_rec("go to the shop")], "go") == [_rec("go to the shop")]
