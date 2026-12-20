"""Semantic recall: TF-IDF cosine ranking, filters and empty cases."""

import json

from agent_memory import __main__ as main_mod
from agent_memory import search as search_mod


def _rec(text, tags=None, session="default", timestamp="2026-01-01T00:00:00+00:00"):
    return {
        "id": text[:12] or "empty",
        "timestamp": timestamp,
        "session": session,
        "text": text,
        "tags": tags or [],
    }


def _crafted():
    return [
        _rec("deploy deploy deploy deploy deploy deploy deploy deploy"),
        _rec("deployment failed after migrating the database schema"),
        _rec("weekly grocery list eggs milk bread"),
    ]


def test_semantic_covers_concepts_keyword_misses_word_forms():
    recs = _crafted()
    query = "deploying database migration failure"
    # Keyword prefix matching cannot fold deploying/migration/failure
    # onto deployment/migrating/failed, so it only finds one note.
    assert [r["text"] for r in search_mod.recall(recs, query)] == [recs[1]["text"]]
    # Semantic stemming folds the word forms and cosine similarity
    # ranks the note covering every concept above the one repeating a
    # single keyword.
    out = search_mod.recall(recs, query, semantic=True)
    assert [r["text"] for r in out] == [recs[1]["text"], recs[0]["text"]]


def test_semantic_default_recall_unchanged():
    recs = [_rec("login bug fixed"), _rec("login page style"), _rec("database migration")]
    assert [r["text"] for r in search_mod.recall(recs, "login bug")] == [
        "login bug fixed",
        "login page style",
    ]


def test_tfidf_scores_range_and_zero_vector():
    recs = [_rec("login bug"), _rec(""), _rec("grocery list")]
    scores = search_mod.tfidf_scores(recs, search_mod.tokens("login"))
    assert 0.0 < scores[0] <= 1.0
    assert scores[1] == 0.0
    assert scores[2] == 0.0


def test_semantic_empty_query_newest_first():
    recs = [_rec("first note"), _rec("second note")]
    out = search_mod.recall(recs, "", limit=2, semantic=True)
    assert [r["text"] for r in out] == ["second note", "first note"]


def test_semantic_empty_store_and_no_match():
    assert search_mod.recall([], "login", semantic=True) == []
    assert search_mod.recall([_rec("hello world")], "zzz", semantic=True) == []
    assert search_mod.tfidf_scores([], ["login"]) == []
    assert search_mod.tfidf_scores([_rec("login")], []) == [0.0]


def test_semantic_matches_tags_and_limit():
    recs = [
        _rec("something else entirely", tags=["deployment"]),
        _rec("deploying the service tonight"),
        _rec("deploying again tomorrow"),
    ]
    out = search_mod.recall(recs, "deployment", limit=2, semantic=True)
    assert len(out) == 2
    assert all("deploy" in r["text"] or "deployment" in r["tags"] for r in out)


def test_semantic_sort_recency():
    recs = [_rec("deploying database"), _rec("deploying service")]
    out = search_mod.recall(recs, "deploying", sort="recency", semantic=True)
    assert [r["text"] for r in out] == ["deploying service", "deploying database"]


def _write_store(tmp_path, recs):
    store = tmp_path / "memory.jsonl"
    store.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    return store


def test_cli_semantic_with_filters(tmp_path, capsys):
    recs = [
        _rec("deployment failed after migrating the database", tags=["ops"], session="work"),
        _rec("deploying the database migration", tags=["ops"], session="personal"),
        _rec("deploying the database migration", tags=["other"], session="work"),
    ]
    store = _write_store(tmp_path, recs)
    rc = main_mod.main(
        [
            "--store",
            str(store),
            "recall",
            "--semantic",
            "deploying database migration failure",
            "--session",
            "work",
            "--tag",
            "ops",
            "--limit",
            "5",
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert [r["text"] for r in out] == ["deployment failed after migrating the database"]


def test_cli_semantic_empty_store(tmp_path, capsys):
    store = tmp_path / "memory.jsonl"
    store.write_text("", encoding="utf-8")
    rc = main_mod.main(["--store", str(store), "recall", "--semantic", "login", "--json"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == []


def test_cli_semantic_mutually_exclusive_with_fuzzy(tmp_path, capsys):
    store = _write_store(tmp_path, [_rec("login bug")])
    try:
        main_mod.main(["--store", str(store), "recall", "--semantic", "--fuzzy", "login"])
        raise AssertionError("argparse should reject --semantic with --fuzzy")
    except SystemExit as exc:
        assert exc.code == 2
    capsys.readouterr()
