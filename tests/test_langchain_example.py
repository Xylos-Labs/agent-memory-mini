"""Offline tests for the LangChain memory adapter example."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from agent_memory import Memory

EXAMPLE_PATH = (
    Path(__file__).resolve().parent.parent / "examples" / "langchain" / "memory_adapter.py"
)


def _load_example_module():
    spec = importlib.util.spec_from_file_location("langchain_memory_adapter", EXAMPLE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_adapter_save_and_recall_with_fake_chain(tmp_path: Path) -> None:
    mod = _load_example_module()
    store = tmp_path / "memory.jsonl"
    memory = Memory(store=store, session="chat-1")
    adapter = mod.AgentMemoryAdapter(memory, tags=["langchain", "ops"])
    chain = mod.FakeChain(adapter)

    assert adapter.memory_variables == ["history"]
    assert adapter.load_memory_variables({"input": ""}) == {"history": ""}

    first = chain.run("Deploys go through the staging gate first.")
    assert "Noted" in first

    second = chain.run("deploy gate")
    assert "staging gate" in second

    # Saved turns are visible through the regular Memory API.
    hits = memory.recall("staging gate", session="chat-1")
    assert len(hits) >= 1
    assert "langchain" in hits[0]["tags"]


def test_adapter_isolates_sessions(tmp_path: Path) -> None:
    mod = _load_example_module()
    store = tmp_path / "memory.jsonl"
    adapter_a = mod.AgentMemoryAdapter(Memory(store=store, session="session-a"))
    adapter_b = mod.AgentMemoryAdapter(Memory(store=store, session="session-b"))

    adapter_a.save_context(
        {"input": "Preferred database"},
        {"output": "Use SQLite for local prototypes."},
    )

    assert "SQLite" in adapter_a.load_memory_variables({"input": "database"})["history"]
    assert adapter_b.load_memory_variables({"input": "database"})["history"] == ""
