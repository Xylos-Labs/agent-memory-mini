"""Approximate vector index: recall against exact cosine, opt-in wiring."""

import math
import random

import pytest

from agent_memory import embeddings as emb_mod
from agent_memory import vector_index as vi_mod


def _clustered(rng, centres, per_centre, dim):
    vectors = {}
    for c, centre in enumerate(centres):
        for i in range(per_centre):
            vectors[f"c{c}-{i}"] = [v + rng.gauss(0, 0.08) for v in centre]
    return vectors


def test_index_finds_the_right_cluster():
    rng = random.Random(7)
    dim = 32
    centres = [[rng.gauss(0, 1) for _ in range(dim)] for _ in range(8)]
    vectors = _clustered(rng, centres, 60, dim)
    index = vi_mod.VectorIndex(dim)
    for note_id, vector in vectors.items():
        index.add(note_id, vector)
    assert len(index) == 480
    query = [v + rng.gauss(0, 0.05) for v in centres[3]]
    top = index.search(query, k=10)
    assert len(top) == 10
    assert all(note_id.startswith("c3-") for note_id, _score in top)
    assert top[0][1] > 0.9

    # Recall against the exact top 10.
    def unit(v):
        norm = math.sqrt(sum(x * x for x in v))
        return [x / norm for x in v]

    q = unit(query)
    exact = sorted(
        ((nid, sum(a * b for a, b in zip(q, unit(v)))) for nid, v in vectors.items()),
        key=lambda pair: -pair[1],
    )[:10]
    overlap = len({nid for nid, _ in top} & {nid for nid, _ in exact})
    assert overlap >= 8


def test_index_replace_remove_and_persist(tmp_path):
    index = vi_mod.VectorIndex(4, bits=6)
    index.add("a", [1, 0, 0, 0])
    index.add("b", [0, 1, 0, 0])
    index.add("a", [0, 0, 1, 0])
    assert len(index) == 2
    assert index.search([0, 0, 1, 0], k=1)[0][0] == "a"
    assert index.remove("b") is True
    assert index.remove("b") is False
    path = tmp_path / "index.json"
    index.save(path)
    loaded = vi_mod.VectorIndex.load(path)
    assert len(loaded) == 1
    assert loaded.search([0, 0, 1, 0], k=1)[0][0] == "a"
    with pytest.raises(ValueError):
        index.add("x", [1, 2])
    with pytest.raises(ValueError):
        vi_mod.VectorIndex(0)


def test_embedding_scores_use_index_only_when_enabled(monkeypatch, tmp_path):
    rng = random.Random(11)
    dim = 16
    records = []
    table = {}
    for i in range(80):
        text = f"note {i}"
        vector = [rng.gauss(0, 1) for _ in range(dim)]
        if i < 5:
            vector = [3.0] + [rng.gauss(0, 0.05) for _ in range(dim - 1)]
        table[text] = vector
        records.append({"id": f"id{i:03d}", "text": text, "tags": []})
    table["query"] = [3.0] + [0.0] * (dim - 1)

    def embedder(texts):
        return [table[t] for t in texts]

    store_path = tmp_path / "memory.jsonl"
    exact = emb_mod.embedding_scores(records, "query", embedder=embedder, store_path=store_path)
    assert max(range(80), key=lambda i: exact[i]) < 5
    monkeypatch.setenv(vi_mod.VECTOR_INDEX_ENV, "1")
    approx = emb_mod.embedding_scores(records, "query", embedder=embedder, store_path=store_path)
    best = sorted(range(80), key=lambda i: -approx[i])[:5]
    assert all(i < 5 for i in best)
    assert sum(1 for score in approx if score == 0.0) >= 1
