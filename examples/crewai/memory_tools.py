"""CrewAI-compatible tools backed by ``agent_memory.Memory``.

Exposes ``remember``, ``recall``, and ``search`` as CrewAI tools with clear
names and schemas, zero new core dependencies, and no paid API key required.
When ``crewai`` is installed, the tools subclass ``crewai.tools.BaseTool``
directly; otherwise a lightweight stdlib fallback provides the same interface
so the example and tests run completely offline.

Run directly:

    python examples/crewai/memory_tools.py
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from agent_memory import Memory

try:
    from crewai.tools import BaseTool as _CrewAIBaseTool
    from pydantic import BaseModel as _BaseModel
    from pydantic import ConfigDict, Field

    _HAS_CREWAI = True
except ImportError:
    _HAS_CREWAI = False

    class _BaseModel:  # type: ignore[no-redef]
        """Minimal offline schema base when pydantic/crewai is not installed."""

        @classmethod
        def field_names(cls) -> list[str]:
            return list(getattr(cls, "__annotations__", {}).keys())

    def Field(default: Any = ..., **kwargs: Any) -> Any:  # type: ignore[no-redef]
        return default

    class _CrewAIBaseTool:  # type: ignore[no-redef]
        """Minimal offline BaseTool shim matching CrewAI's tool interface."""

        name: str = ""
        description: str = ""
        args_schema: type[_BaseModel] | None = None

        def __init__(self, *, memory: Memory | None = None, **kwargs: Any) -> None:
            self.memory = memory if memory is not None else Memory()
            for key, value in kwargs.items():
                setattr(self, key, value)

        def run(self, *args: Any, **kwargs: Any) -> str:
            return self._run(*args, **kwargs)

        def _run(self, *args: Any, **kwargs: Any) -> str:
            raise NotImplementedError


class RememberMemoryInput(_BaseModel):
    """Input schema for ``RememberTool``."""

    text: str = Field(..., description="The fact, decision, or note to remember.")
    tags: list[str] | None = Field(
        default=None,
        description="Optional list of tags to categorize the memory.",
    )
    session: str | None = Field(
        default=None,
        description="Optional session name; defaults to the Memory instance session.",
    )


class RecallMemoryInput(_BaseModel):
    """Input schema for ``RecallTool``."""

    query: str = Field(..., description="Natural-language query to recall relevant memories.")
    limit: int = Field(default=5, description="Maximum number of memories to return.")
    session: str | None = Field(default=None, description="Optional session filter.")
    tag: str | None = Field(default=None, description="Optional tag filter.")
    semantic: bool = Field(
        default=False,
        description="Use local TF-IDF semantic ranking when True.",
    )
    hybrid: bool = Field(
        default=False,
        description="Fuse BM25 and semantic rankings when True.",
    )


class SearchMemoryInput(_BaseModel):
    """Input schema for ``SearchTool``."""

    query: str = Field(..., description="Exact substring to search for in note text.")
    limit: int = Field(default=10, description="Maximum number of matching notes to return.")
    session: str | None = Field(default=None, description="Optional session filter.")
    tag: str | None = Field(default=None, description="Optional tag filter.")


def _format_hits(hits: list[dict[str, Any]], *, empty_message: str) -> str:
    """Format recalled or searched memory records as readable text for an agent."""
    if not hits:
        return empty_message
    lines = []
    for hit in hits:
        note_id = hit.get("id", "unknown")
        session = hit.get("session", "default")
        tags = ", ".join(hit.get("tags", [])) or "none"
        text = hit.get("text", "")
        lines.append(f"- [{note_id}] (session={session}, tags={tags}) {text}")
    return "\n".join(lines)


class _MemoryToolBase(_CrewAIBaseTool):
    """Shared base attaching an ``agent_memory.Memory`` handle to a CrewAI tool."""

    if _HAS_CREWAI:
        model_config = ConfigDict(arbitrary_types_allowed=True)
        memory: Memory = Field(default_factory=Memory, exclude=True)


class RememberTool(_MemoryToolBase):
    """CrewAI tool that saves a note via ``Memory.remember``."""

    name: str = "remember_memory"
    description: str = (
        "Save a durable fact, decision, or note to local agent memory. "
        "Args: text (str), optional tags (list[str]), optional session (str)."
    )
    args_schema: type[_BaseModel] = RememberMemoryInput

    def _run(
        self,
        text: str,
        tags: list[str] | None = None,
        session: str | None = None,
    ) -> str:
        record = self.memory.remember(text, tags=tags, session=session)
        tags_str = ", ".join(record.get("tags", [])) or "none"
        return (
            f"Remembered [{record['id']}] "
            f"(session={record['session']}, tags={tags_str}): {record['text']}"
        )


class RecallTool(_MemoryToolBase):
    """CrewAI tool that retrieves ranked notes via ``Memory.recall``."""

    name: str = "recall_memory"
    description: str = (
        "Recall relevant notes from local agent memory ranked by BM25 + recency "
        "(or local TF-IDF semantic/hybrid). Args: query (str), optional limit (int), "
        "session (str), tag (str), semantic (bool), hybrid (bool)."
    )
    args_schema: type[_BaseModel] = RecallMemoryInput

    def _run(
        self,
        query: str,
        limit: int = 5,
        session: str | None = None,
        tag: str | None = None,
        semantic: bool = False,
        hybrid: bool = False,
    ) -> str:
        if not query or not query.strip():
            return "Please provide a non-empty query."
        hits = self.memory.recall(
            query,
            limit=limit,
            session=session,
            tag=tag,
            semantic=semantic,
            hybrid=hybrid,
        )
        return _format_hits(hits, empty_message="No matching memories found.")


class SearchTool(_MemoryToolBase):
    """CrewAI tool that performs substring search via ``Memory.search``."""

    name: str = "search_memory"
    description: str = (
        "Search local agent memory for notes containing an exact substring. "
        "Args: query (str), optional limit (int), session (str), tag (str)."
    )
    args_schema: type[_BaseModel] = SearchMemoryInput

    def _run(
        self,
        query: str,
        limit: int = 10,
        session: str | None = None,
        tag: str | None = None,
    ) -> str:
        if not query or not query.strip():
            return "Please provide a non-empty query."
        hits = self.memory.search(query, limit=limit, session=session, tag=tag)
        return _format_hits(hits, empty_message="No matching memories found.")


def build_memory_tools(memory: Memory | None = None) -> list[_MemoryToolBase]:
    """Return ``[RememberTool, RecallTool, SearchTool]`` sharing one ``Memory`` handle."""
    shared = memory if memory is not None else Memory()
    return [
        RememberTool(memory=shared),
        RecallTool(memory=shared),
        SearchTool(memory=shared),
    ]


class MockCrewAgent:
    """Offline mock agent demonstrating the CrewAI memory tools without any API key."""

    def __init__(self, role: str, tools: list[_MemoryToolBase]) -> None:
        self.role = role
        self.tools = tools

    def _tool(self, name: str) -> _MemoryToolBase:
        for tool in self.tools:
            if tool.name == name:
                return tool
        raise KeyError(f"Unknown tool: {name}")

    def run_task(self, action: str, **kwargs: Any) -> str:
        return self._tool(action).run(**kwargs)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        memory = Memory(store=Path(tmp) / "memory.jsonl", session="crew-demo")
        tools = build_memory_tools(memory)
        agent = MockCrewAgent(role="Release Coordinator", tools=tools)

        print(
            "1.",
            agent.run_task(
                "remember_memory",
                text="Deploys go through the staging gate before production.",
                tags=["ops", "deploy"],
            ),
        )
        print(
            "2.",
            agent.run_task(
                "remember_memory",
                text="Use SQLite for local prototypes instead of Postgres.",
                tags=["db", "decision"],
            ),
        )
        print("3. Recall:\n" + agent.run_task("recall_memory", query="staging gate"))
        print("4. Search:\n" + agent.run_task("search_memory", query="SQLite"))


if __name__ == "__main__":
    main()
