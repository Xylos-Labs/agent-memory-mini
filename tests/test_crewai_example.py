"""Offline tests for the CrewAI tool wrapper example (#275). No network."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from agent_memory import Memory

EXAMPLE_PATH = Path(__file__).resolve().parent.parent / "examples" / "crewai" / "tools.py"


def _load():
    spec = importlib.util.spec_from_file_location("crewai_tools_example", EXAMPLE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tool_names_and_schemas_are_clear(tmp_path):
    mod = _load()
    tools = mod.make_tools(Memory(store=tmp_path / "memory.jsonl"))
    assert [t.name for t in tools] == [
        "agent_memory_remember",
        "agent_memory_recall",
        "agent_memory_search",
    ]
    for tool in tools:
        assert tool.description
        assert tool.args_schema["type"] == "object"
        assert tool.args_schema["required"]
    assert tools[0].args_schema["required"] == ["text"]
    assert tools[1].args_schema["required"] == ["query"]


def test_remember_recall_search_round_trip(tmp_path):
    mod = _load()
    memory = Memory(store=tmp_path / "memory.jsonl", session="crew")
    remember, recall, search = mod.make_tools(memory)
    saved = json.loads(remember.run(text="Deploys go through the staging gate first"))
    assert saved["tags"] == ["crewai"]
    json.loads(remember.run(text="Login bug fixed in auth", tags=["bug"]))
    hits = json.loads(recall.run(query="deploy gate"))
    assert hits and "staging gate" in hits[0]["text"]
    found = json.loads(search.run(query="login bug", limit=1))
    assert len(found) == 1 and "Login bug" in found[0]["text"]
    # Visible through the regular Python API too.
    assert memory.count() == 2


def test_mock_agent_loop_needs_no_model(tmp_path):
    mod = _load()
    agent = mod.MockAgent(mod.make_tools(Memory(store=tmp_path / "memory.jsonl")))
    assert agent.run("remember: Preferred database is SQLite.").startswith("Saved note")
    assert "SQLite" in agent.run("preferred database")
    assert agent.run("nothing matches this zzz") == "No matching notes."


def test_invalid_input_raises_and_saves_nothing(tmp_path):
    mod = _load()
    memory = Memory(store=tmp_path / "memory.jsonl")
    remember, recall, search = mod.make_tools(memory)
    with pytest.raises(ValueError):
        remember.run(text="  ")
    with pytest.raises(ValueError):
        recall.run(query="")
    with pytest.raises(ValueError):
        search.run(query="x", limit=0)
    with pytest.raises(ValueError):
        recall.run(query="x", limit="5")
    assert memory.count() == 0
