"""Recall cache and durable write queue."""

import pytest

from agent_memory import Memory
from agent_memory.cache import RecallCache
from agent_memory.queue import WriteQueue


def test_cache_lru_ttl_and_stats():
    now = [100.0]
    cache = RecallCache(maxsize=2, ttl_seconds=10, clock=lambda: now[0])
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1
    cache.put("c", 3)
    assert cache.get("b") is None
    assert len(cache) == 2
    now[0] += 11
    assert cache.get("a") is None
    stats = cache.stats()
    assert stats["hits"] == 1
    assert stats["misses"] == 2
    cache.clear()
    assert len(cache) == 0
    with pytest.raises(ValueError):
        RecallCache(maxsize=0)


def test_memory_recall_cache_hits_and_invalidates(tmp_path):
    memory = Memory(tmp_path / "memory.jsonl", cache=True)
    memory.remember("the deploy gate needs staging approval", tags=["ops"])
    first = memory.recall("deploy gate")
    second = memory.recall("deploy gate")
    assert [r["id"] for r in first] == [r["id"] for r in second]
    assert memory.cache_stats()["hits"] == 1
    memory.remember("deploy gate checklist updated", tags=["ops"])
    third = memory.recall("deploy gate")
    assert len(third) == 2
    plain = Memory(tmp_path / "other.jsonl")
    assert plain.cache_stats() is None


def test_write_queue_batches_and_survives_restart(tmp_path):
    path = tmp_path / "memory.jsonl"
    queue = WriteQueue(path)
    assert queue.enqueue("first queued", tags=["bulk"]) == 1
    assert queue.enqueue("second queued") == 2
    with pytest.raises(ValueError):
        queue.enqueue("   ")
    # A fresh queue object (a restart) still sees the spool.
    restarted = WriteQueue(path)
    assert restarted.pending() == 2
    records = restarted.flush()
    assert [r["text"] for r in records] == ["first queued", "second queued"]
    assert restarted.pending() == 0
    assert restarted.flush() == []
    memory = Memory(path)
    assert memory.count() == 2
    assert memory.remember_queued("third queued") == 1
    assert [r["text"] for r in memory.flush_queue()] == ["third queued"]
    assert memory.count() == 3


def test_write_queue_worker_flushes(tmp_path):
    path = tmp_path / "memory.jsonl"
    queue = WriteQueue(path)
    queue.enqueue("worker note")
    queue.start_worker(interval_seconds=60)
    records = queue.stop_worker()
    assert [r["text"] for r in records] == ["worker note"]
    assert Memory(path).count() == 1
