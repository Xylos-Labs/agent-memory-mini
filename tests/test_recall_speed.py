"""Recall speed work: exact-output parity for the optimised paths.

Every optimisation here must return identical rankings and scores to
the straightforward computation; these tests pin that, plus the
hybrid shortcut that skips TF-IDF when an embedding ranking exists.
"""

import json
import struct
import sys
import types
from array import array

import pytest

from agent_memory import embeddings as embeddings_mod
from agent_memory import index as index_mod
from agent_memory import search as search_mod
from tests.test_embeddings import FakeEmbedder, _records, _store


def test_hybrid_with_embeddings_skips_tfidf(tmp_path, monkeypatch):
    records = _records()
    store = _store(tmp_path, records)

    def forbidden(*args, **kwargs):
        raise AssertionError("TF-IDF scored even though embeddings ranked")

    monkeypatch.setattr(search_mod, "tfidf_scores", forbidden)
    monkeypatch.setattr(index_mod, "tfidf_scores", forbidden)
    hits = search_mod.recall(records, "car", hybrid=True, embedder=FakeEmbedder(), store_path=store)
    assert hits[0]["id"] == "a"
    # Same without the index sidecar.
    hits = search_mod.recall(records, "car", hybrid=True, embedder=FakeEmbedder())
    assert hits[0]["id"] == "a"


def test_hybrid_without_embedding_hits_still_uses_tfidf():
    records = _records()
    hits = search_mod.recall(records, "deployment checklist", hybrid=True)
    assert hits[0]["id"] == "b"


def test_bm25_prefix_frequency_counts_repeats():
    records = [
        {"id": "a", "text": "login login logout logs", "tags": ["logbook"]},
        {"id": "b", "text": "login page", "tags": []},
        {"id": "c", "text": "unrelated words here", "tags": []},
    ]
    scores = search_mod.bm25_scores(records, ["log"])
    # Brute-force frequency for the prefix term in record a is 5
    # (login x2, logout, logs, logbook tag); it must outscore b.
    assert scores[0] > scores[1] > 0
    assert scores[2] == 0.0
    assert search_mod._term_frequency("log", search_mod._record_tokens(records[0])) == 5


def test_link_neighbours_cached_on_index(tmp_path):
    records = _records()
    records[0]["links"] = ["b"]
    records[1]["links"] = ["missing", "b"]
    store = _store(tmp_path, records)
    index = index_mod.load_or_build(store, records)
    first = index_mod.link_neighbours(index, records)
    assert first == {0: {1}, 1: {0}}
    assert index_mod.link_neighbours(index, records) is first
    assert search_mod.link_neighbours(records) == first


def test_hybrid_link_propagation_unchanged_with_index(tmp_path):
    records = _records()
    records[0]["links"] = ["c"]
    store = _store(tmp_path, records)
    with_index = search_mod.recall(
        records, "vehicle tyres", hybrid=True, embedder=FakeEmbedder(), store_path=store
    )
    without = search_mod.recall(records, "vehicle tyres", hybrid=True, embedder=FakeEmbedder())
    assert [hit["id"] for hit in with_index] == [hit["id"] for hit in without]


def test_fuzzy_length_prune_keeps_typo_matches():
    records = [{"id": "a", "text": "deployment finished", "tags": []}]
    assert search_mod.recall(records, "deploymnet", fuzzy=True)[0]["id"] == "a"
    assert search_mod.recall(records, "xyz", fuzzy=True) == []


def test_default_embedder_copies_float32_bytes(monkeypatch):
    class Row:
        dtype = "float32"

        def __init__(self, values):
            self.values = values

        def tobytes(self):
            return struct.pack("<3f", *self.values)

    class FakeModel:
        def __init__(self, model_name):
            self.model_name = model_name

        def embed(self, texts):
            return [Row([1.0, 0.0, 0.5]) for _ in texts]

    fake = types.ModuleType("fastembed")
    fake.TextEmbedding = FakeModel
    monkeypatch.setitem(sys.modules, "fastembed", fake)
    embeddings_mod._model_cache.clear()
    try:
        embed = embeddings_mod._default_embedder()
        rows = embed(["hello"])
        assert rows == [array("f", [1.0, 0.0, 0.5])]
    finally:
        embeddings_mod._model_cache.clear()


def test_scores_numpy_sequential_and_gathered_match():
    numpy = pytest.importorskip("numpy")
    cache = {"dim": 2, "vectors": array("f", [1.0, 0.0, 0.0, 1.0, -1.0, 0.0])}
    query = array("f", [1.0, 0.0])
    sequential = embeddings_mod._scores_numpy(cache, [0, 1, 2], query, sequential=True)
    gathered = embeddings_mod._scores_numpy(cache, [2, 0], query, sequential=False)
    assert sequential == [1.0, 0.0, 0.0]
    assert gathered == [0.0, 1.0]
    assert numpy is not None


def test_recall_rankings_stable_across_modes(tmp_path):
    records = [
        {
            "id": str(i),
            "text": text,
            "tags": ["ops"] if i % 2 else [],
            "timestamp": "2026-12-20T00:00:00+00:00",
            "links": [str(i - 1)] if i else [],
        }
        for i, text in enumerate(
            [
                "Alice moved to Berlin for the new job",
                "Bob said Alice likes Berlin in winter",
                "deployment gate blocks the release",
                "login tokens expire after a day",
                "the vehicle needs new tyres",
            ]
        )
    ]
    store = tmp_path / "memory.jsonl"
    store.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    for kwargs in ({}, {"semantic": True}, {"hybrid": True}):
        plain = search_mod.recall(records, "Alice Berlin", limit=3, **kwargs)
        indexed = search_mod.recall(records, "Alice Berlin", limit=3, store_path=store, **kwargs)
        assert [hit["id"] for hit in plain] == [hit["id"] for hit in indexed]


def test_index_cached_helpers_match_uncached(tmp_path):
    records = _records()
    records[0]["supersedes"] = ["c"]
    store = _store(tmp_path, records)
    index = index_mod.load_or_build(store, records)
    assert index_mod.superseded_ids(index, records) == {"c"}
    assert index_mod.superseded_ids(index, records) is index["superseded_ids"]
    epochs = index_mod.record_epochs(index, records)
    assert epochs == [search_mod._record_epoch(r) for r in records]
    assert index_mod.record_epochs(index, records) is epochs
    counts = index_mod.exact_count_map(index, ["vehicle", "deployment", "missing"])
    listed = index_mod.exact_counts(index, len(records), ["vehicle", "deployment", "missing"])
    assert counts == {i: c for i, c in enumerate(listed) if c}
    # Superseded exclusion still applies through the indexed path.
    hits = search_mod.recall(records, "authentication", store_path=store)
    assert hits == []


def test_bm25_long_notes_use_counter_path():
    long_text = " ".join(["login logout logs deploy staging gate"] * 12)
    records = [
        {"id": "a", "text": long_text, "tags": []},
        {"id": "b", "text": "login page for the staging gate deploy", "tags": []},
    ]
    scores = search_mod.bm25_scores(records, ["log", "deploy", "staging", "gate"])
    assert scores[0] > scores[1] > 0


def test_log1p_tf_table_and_fallback():
    import math

    assert index_mod._log1p_tf(1) == 1.0
    assert index_mod._log1p_tf(100) == 1.0 + math.log(100)


def test_bm25_term_cache_bounded(tmp_path):
    records = _records()
    store = _store(tmp_path, records)
    index = index_mod.load_or_build(store, records)
    for n in range(300):
        index_mod.bm25_scores(index, len(records), [f"term{n}"])
    assert len(index["bm25_term_cache"]) <= 256
    # Cached frequencies still score identically to the full scan.
    assert index_mod.bm25_scores(index, len(records), ["deploy"]) == search_mod.bm25_scores(
        records, ["deploy"]
    )
