"""Hybrid retrieval quality: name boost, link propagation, fusion choice.

Created by Umesh Tharuka Malaviarachchi at Xylos Labs.
"""

from agent_memory import embeddings as embeddings_mod
from agent_memory import search as search_mod


def _record(note_id, text, links=None):
    record = {
        "id": note_id,
        "text": text,
        "tags": [],
        "timestamp": "2026-12-20T00:00:00+00:00",
    }
    if links:
        record["links"] = links
    return record


def test_entity_terms_skip_question_words():
    assert search_mod.entity_terms("What did Alice say in Berlin?") == {"alice", "berlin"}
    assert search_mod.entity_terms("when is the deploy") == set()


def test_hybrid_name_boost_ranks_named_note_first(monkeypatch):
    monkeypatch.setattr(embeddings_mod, "available", lambda: False)
    records = [
        _record("a", "the move to the new office happens in spring"),
        _record("b", "Alice said the move happens in spring"),
    ]
    hits = search_mod.recall(records, "What did Alice say about the move?", hybrid=True)
    assert hits[0]["id"] == "b"


def test_hybrid_link_propagation_surfaces_neighbour(monkeypatch):
    monkeypatch.setattr(embeddings_mod, "available", lambda: False)
    records = [
        _record("a", "deployment checklist for production release"),
        _record("b", "remember to water the plants on friday", links=["a"]),
        _record("c", "grocery list milk eggs bread butter cheese"),
    ]
    hits = search_mod.recall(records, "deployment checklist", hybrid=True)
    ids = [hit["id"] for hit in hits]
    assert ids[0] == "a"
    # The linked neighbour has no keyword match but surfaces beside it.
    assert "b" in ids
    assert "c" not in ids


def test_hybrid_without_links_unchanged_for_unmatched(monkeypatch):
    monkeypatch.setattr(embeddings_mod, "available", lambda: False)
    records = [
        _record("a", "deployment checklist for production release"),
        _record("c", "grocery list milk eggs bread butter cheese"),
    ]
    hits = search_mod.recall(records, "deployment checklist", hybrid=True)
    assert [hit["id"] for hit in hits] == ["a"]


class _RecordingEmbedder:
    model_name = "fake-test-model"

    def __init__(self):
        self.calls = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        return [[1.0, 0.0] for _ in texts]


def test_bge_query_instruction_only_for_default_embedder(monkeypatch):
    fake = _RecordingEmbedder()
    monkeypatch.setattr(embeddings_mod, "available", lambda: True)
    monkeypatch.setattr(embeddings_mod, "_default_embedder", lambda: fake)
    monkeypatch.setenv(embeddings_mod.MODEL_ENV, "BAAI/bge-small-en-v1.5")
    embeddings_mod.embedding_scores([_record("a", "hello world")], "car")
    assert fake.calls[0] == ["Represent this sentence for searching relevant passages: car"]
    # Documents are embedded plain, without the instruction.
    assert fake.calls[1] == ["hello world"]

    injected = _RecordingEmbedder()
    embeddings_mod.embedding_scores([_record("a", "hello world")], "car", embedder=injected)
    assert injected.calls[0] == ["car"]
