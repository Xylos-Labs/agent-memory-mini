# CrewAI Memory Tools Example

A zero-dependency, offline example exposing `agent_memory.Memory` (`remember`, `recall`, and `search`) as CrewAI-compatible tools.

- `remember_memory` (`RememberTool`) saves durable notes via `Memory.remember`
- `recall_memory` (`RecallTool`) retrieves ranked notes via `Memory.recall` (BM25 + recency, or local `semantic` / `hybrid`)
- `search_memory` (`SearchTool`) performs substring matching via `Memory.search`
- Requires **no paid API key**, **no network**, and adds **no core dependencies**

## Run

```bash
python examples/crewai/memory_tools.py
```

## Plug into a real CrewAI Agent (local or Ollama model)

When `crewai` is installed, the tools subclass `crewai.tools.BaseTool` automatically and can be passed directly to `Agent(tools=...)`:

```python
from crewai import Agent, LLM
from agent_memory import Memory
from examples.crewai.memory_tools import build_memory_tools

memory = Memory(session="my-crew")
tools = build_memory_tools(memory)

agent = Agent(
    role="Engineering Assistant",
    goal="Remember project decisions and recall them when needed.",
    backstory="Maintains persistent local project memory.",
    tools=tools,
    llm=LLM(model="ollama/llama3.2", base_url="http://localhost:11434"),
)
```
