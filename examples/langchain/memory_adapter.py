"""LangChain-compatible memory adapter backed by ``agent_memory.Memory``.

Implements ``load_memory_variables`` and ``save_context`` with no runtime
dependency on ``langchain`` and no API key required. Drop the adapter into
any chain expecting LangChain's classic ``BaseMemory`` interface.

Run directly:

    python examples/langchain/memory_adapter.py
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from agent_memory import Memory


class AgentMemoryAdapter:
    """Wrap ``agent_memory.Memory`` with LangChain-style memory methods.

    Args:
        memory: Optional existing ``Memory`` instance. When omitted, a new
            handle is created with standard CLI store resolution.
        input_key: Key in ``inputs`` holding the user prompt.
        output_key: Key in ``outputs`` holding the assistant response.
        memory_key: Key returned by :meth:`load_memory_variables`.
        limit: Maximum number of recalled notes included in context.
        tags: Optional tags attached to every saved conversation turn.
        semantic: Use local TF-IDF semantic recall when ``True``.
    """

    def __init__(
        self,
        memory: Memory | None = None,
        *,
        input_key: str = "input",
        output_key: str = "output",
        memory_key: str = "history",
        limit: int = 5,
        tags: list[str] | None = None,
        semantic: bool = False,
    ) -> None:
        self.memory = memory or Memory()
        self.input_key = input_key
        self.output_key = output_key
        self.memory_key = memory_key
        self.limit = limit
        self.tags = list(tags) if tags else ["langchain"]
        self.semantic = semantic

    @property
    def memory_variables(self) -> list[str]:
        """Keys supplied by :meth:`load_memory_variables`."""
        return [self.memory_key]

    def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, str]:
        """Recall relevant notes for the current input as a formatted string."""
        query = str(inputs.get(self.input_key, "")).strip()
        if not query:
            return {self.memory_key: ""}
        hits = self.memory.recall(
            query,
            limit=self.limit,
            session=self.memory.session,
            semantic=self.semantic,
        )
        lines = [hit["text"] for hit in hits if hit.get("text")]
        return {self.memory_key: "\n".join(lines)}

    def save_context(self, inputs: dict[str, Any], outputs: dict[str, Any]) -> None:
        """Persist a single conversation turn using ``Memory.remember``."""
        user_text = str(inputs.get(self.input_key, "")).strip()
        assistant_text = str(outputs.get(self.output_key, "")).strip()
        if not user_text and not assistant_text:
            return
        turn = f"User: {user_text}\nAssistant: {assistant_text}".strip()
        self.memory.remember(turn, tags=self.tags)


class FakeChain:
    """Minimal offline chain demonstrating the memory adapter loop."""

    def __init__(self, adapter: AgentMemoryAdapter) -> None:
        self.adapter = adapter

    def run(self, user_input: str) -> str:
        context = self.adapter.load_memory_variables({"input": user_input})
        recalled = context[self.adapter.memory_key]
        if recalled:
            response = f"Based on prior notes:\n{recalled}"
        else:
            response = "Noted — I will remember that for next time."
        self.adapter.save_context({"input": user_input}, {"output": response})
        return response


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store_path = Path(tmp) / "memory.jsonl"
        adapter = AgentMemoryAdapter(
            Memory(store=store_path, session="demo"),
            tags=["langchain", "demo"],
        )
        chain = FakeChain(adapter)

        print("Turn 1:", chain.run("Deploys go through the staging gate first."))
        print("Turn 2:", chain.run("What happens before a deploy?"))


if __name__ == "__main__":
    main()
