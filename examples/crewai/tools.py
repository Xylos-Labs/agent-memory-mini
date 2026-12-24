"""CrewAI tools backed by ``agent_memory.Memory`` (issue #275).

Exposes remember, recall and search as CrewAI tools built on the Python
API. No core dependency is added: when ``crewai`` is installed the tools
are real ``crewai.tools.BaseTool`` instances, and when it is not they are
plain objects with the same ``name``, ``description``, ``args_schema``
and ``run`` surface, so the example and its tests run offline with no
paid API key and no network.

Run directly for a mock-agent demo (no LLM involved):

    python examples/crewai/tools.py
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from agent_memory import Memory

REMEMBER_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "The note text to save."},
        "tags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional tags, e.g. ['ops', 'deploy'].",
        },
        "session": {"type": "string", "description": "Optional session name."},
    },
    "required": ["text"],
}

RECALL_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Keyword query to recall notes for."},
        "limit": {"type": "integer", "description": "Max notes to return (default 5)."},
    },
    "required": ["query"],
}

SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Words to search for in note text."},
        "limit": {"type": "integer", "description": "Max notes to return (default 10)."},
    },
    "required": ["query"],
}


def _check_limit(limit: Any, default: int) -> int:
    if limit is None:
        return default
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    return limit


class MemoryTools:
    """The three operations, independent of any agent framework."""

    def __init__(self, memory: Memory | None = None, *, tags: list[str] | None = None) -> None:
        self.memory = memory or Memory()
        self.tags = list(tags) if tags else ["crewai"]

    def remember(self, text: str, tags: list[str] | None = None, session: str | None = None) -> str:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("remember requires non-empty text")
        record = self.memory.remember(
            text.strip(), tags=list(tags) if tags else list(self.tags), session=session
        )
        return json.dumps(record, ensure_ascii=False)

    def recall(self, query: str, limit: int | None = None) -> str:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("recall requires a non-empty query")
        hits = self.memory.recall(query, limit=_check_limit(limit, 5))
        return json.dumps(hits, ensure_ascii=False)

    def search(self, query: str, limit: int | None = None) -> str:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("search requires a non-empty query")
        hits = self.memory.search(query, limit=_check_limit(limit, 10))
        return json.dumps(hits, ensure_ascii=False)


class PlainTool:
    """Offline stand-in with the CrewAI tool surface (name/description/run)."""

    def __init__(self, name: str, description: str, args_schema: dict, func) -> None:
        self.name = name
        self.description = description
        self.args_schema = args_schema
        self._func = func

    def run(self, **kwargs: Any) -> str:
        return self._func(**kwargs)

    __call__ = run


def make_tools(memory: Memory | None = None, *, tags: list[str] | None = None) -> list:
    """Return [remember, recall, search] tools for a CrewAI agent.

    Real ``BaseTool`` instances when crewai is installed, plain offline
    tools with the same surface when it is not. Either way the tools
    read and write the same store as the CLI and the MCP server.
    """
    ops = MemoryTools(memory, tags=tags)
    specs = [
        (
            "agent_memory_remember",
            "Save a note to local agent memory. Use for facts worth recalling later.",
            REMEMBER_SCHEMA,
            ops.remember,
        ),
        (
            "agent_memory_recall",
            "Recall saved notes matching a keyword query, best match first.",
            RECALL_SCHEMA,
            ops.recall,
        ),
        (
            "agent_memory_search",
            "Search saved note text for words, best match first.",
            SEARCH_SCHEMA,
            ops.search,
        ),
    ]
    try:
        from crewai.tools import BaseTool
    except ImportError:
        return [PlainTool(name, desc, schema, func) for name, desc, schema, func in specs]

    tools = []
    for name, desc, schema, func in specs:

        class _Tool(BaseTool):
            def _run(self, **kwargs: Any) -> str:
                return func(**kwargs)

        tool = _Tool(name=name, description=desc)
        tool.args_schema = schema  # documented input shape for the agent
        tools.append(tool)
    return tools


class MockAgent:
    """A no-LLM stand-in showing the tool loop a CrewAI agent would run."""

    def __init__(self, tools: list) -> None:
        self.tools = {tool.name: tool for tool in tools}

    def run(self, task: str) -> str:
        if task.startswith("remember:"):
            saved = json.loads(
                self.tools["agent_memory_remember"].run(text=task.split(":", 1)[1].strip())
            )
            return f"Saved note {saved['id']}."
        hits = json.loads(self.tools["agent_memory_recall"].run(query=task))
        if not hits:
            return "No matching notes."
        return " ".join(hit["text"] for hit in hits)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        memory = Memory(store=Path(tmp) / "memory.jsonl", session="crewai-demo")
        agent = MockAgent(make_tools(memory))
        print(agent.run("remember: Deploys go through the staging gate first."))
        print(agent.run("deploy gate"))


if __name__ == "__main__":
    main()
