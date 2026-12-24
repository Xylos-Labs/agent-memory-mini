"""Offline tests for the CrewAI memory tools example."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from agent_memory import Memory

EXAMPLE_PATH = (
    Path(__file__).resolve().parent.parent / "examples" / "crewai" / "memory_tools.py"
)


def _load_example_module():
    spec = importlib.util.spec_from_file_location("crewai_memory_tools", EXAMPLE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tool_names_descriptions_and_schemas(tmp_path: Path) -> None:
    mod = _load_example_module()
    memory = Memory(store=tmp_path / "memory.jsonl", session="crew-test")
    tools = mod.build_memory_tools(memory)

    assert [tool.name for tool in tools] == [
        "remember_memory",
        "recall_memory",
        "search_memory",
    ]
    for tool in tools:
        assert tool.description
        assert tool.args_schema is not None

    assert set(mod.RememberMemoryInput.__annotations__) == {"text", "tags", "session"}
    assert set(mod.RecallMemoryInput.__annotations__) == {
        "query",
        "limit",
        "session",
        "tag",
        "semantic",
        "hybrid",
    }
    assert set(mod.SearchMemoryInput.__annotations__) == {
        "query",
        "limit",
        "session",
        "tag",
    }


def test_remember_recall_and_search_tools_offline(tmp_path: Path) -> None:
    mod = _load_example_module()
    store = tmp_path / "memory.jsonl"
    memory = Memory(store=store, session="ops")
    remember_tool, recall_tool, search_tool = mod.build_memory_tools(memory)

    saved = remember_tool.run(
        text="Deploys go through the staging gate first.",
        tags=["deploy", "ops"],
    )
    assert "Remembered" in saved
    assert "staging gate" in saved

    remember_tool.run(
        text="Use SQLite for local prototypes.",
        tags=["db"],
        session="arch",
    )

    recalled = recall_tool.run(query="staging gate", session="ops")
    assert "staging gate" in recalled
    assert "SQLite" not in recalled

    recalled_semantic = recall_tool.run(query="prototype database", semantic=True)
    assert "SQLite" in recalled_semantic

    searched = search_tool.run(query="SQLite", tag="db")
    assert "SQLite" in searched
    assert "staging gate" not in searched


def test_empty_inputs_and_no_matches(tmp_path: Path) -> None:
    mod = _load_example_module()
    memory = Memory(store=tmp_path / "memory.jsonl", session="empty")
    remember_tool, recall_tool, search_tool = mod.build_memory_tools(memory)

    with pytest.raises(ValueError):
        remember_tool.run(text="   ")

    assert recall_tool.run(query="   ") == "Please provide a non-empty query."
    assert search_tool.run(query="") == "Please provide a non-empty query."
    assert recall_tool.run(query="nonexistent") == "No matching memories found."
    assert search_tool.run(query="nonexistent") == "No matching memories found."


def test_mock_crew_agent_and_main(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load_example_module()
    memory = Memory(store=tmp_path / "memory.jsonl", session="crew")
    agent = mod.MockCrewAgent(role="Coordinator", tools=mod.build_memory_tools(memory))

    out = agent.run_task(
        "remember_memory",
        text="Release freeze starts every Friday at 17:00 UTC.",
        tags=["release"],
    )
    assert "Release freeze" in out
    assert "Release freeze" in agent.run_task("recall_memory", query="Friday freeze")
    assert "17:00 UTC" in agent.run_task("search_memory", query="17:00 UTC")

    mod.main()
    captured = capsys.readouterr().out
    assert "staging gate" in captured
    assert "SQLite" in captured
