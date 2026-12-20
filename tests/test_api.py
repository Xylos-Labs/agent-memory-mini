"""Tests for the public Python API (agent_memory.Memory)."""

import pytest

from agent_memory import Memory


@pytest.fixture()
def memory(tmp_path):
    return Memory(tmp_path / "memory.jsonl")


def test_remember_recall_round_trip(memory):
    saved = memory.remember("Deploys go through the staging gate first", tags=["ops"])
    assert saved["text"].startswith("Deploys")
    hits = memory.recall("deploy staging gate")
    assert [h["id"] for h in hits] == [saved["id"]]


def test_tags_normalized_and_filterable(memory):
    memory.remember("Rotate the API keys quarterly", tags=["Security", " ops "])
    memory.remember("Lunch order goes in by eleven", tags=["team"])
    assert memory.count(tag="security") == 1
    assert memory.count(tag="ops") == 1
    assert [r["text"] for r in memory.list(tag="team")] == ["Lunch order goes in by eleven"]


def test_session_default_and_override(tmp_path):
    memory = Memory(tmp_path / "memory.jsonl", session="project-a")
    memory.remember("Default session note")
    memory.remember("Other session note", session="project-b")
    assert memory.count() == 2
    assert memory.count(session="project-a") == 1
    assert memory.count(session="project-b") == 1
    hits = memory.recall("session note", session="project-b")
    assert [h["text"] for h in hits] == ["Other session note"]


def test_empty_store(memory):
    assert memory.count() == 0
    assert memory.list() == []
    assert memory.recall("anything") == []
    assert memory.search("anything") == []
    assert memory.resolve("login.limit")["status"] == "insufficient_evidence"


def test_search_and_list_limit(memory):
    for i in range(5):
        memory.remember(f"note number {i} about caching")
    assert len(memory.search("caching")) == 5
    assert len(memory.list(limit=2)) == 2
    assert memory.list(limit=2)[-1]["text"].endswith("4 about caching")


def test_resolve_decision(memory):
    memory.remember(
        "Mobile login limit is 3",
        policy_key="login.limit",
        scope="mobile",
        effective_from="2026-12-12T00:00:00+00:00",
    )
    result = memory.resolve("login.limit", scope="mobile", at="2026-12-13T00:00:00+00:00")
    assert result["status"] == "resolved"
    assert "Mobile login limit is 3" in str(result)


def test_empty_text_raises(memory):
    with pytest.raises(ValueError):
        memory.remember("   ")


def test_env_store_resolution(tmp_path, monkeypatch):
    store = tmp_path / "env.jsonl"
    monkeypatch.setenv("AGENT_MEMORY_STORE", str(store))
    memory = Memory()
    assert memory.store_path == store
    memory.remember("Saved through the env store")
    assert store.exists()
