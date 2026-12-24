# CrewAI Tool Wrapper Example

Expose agent-memory-mini to a CrewAI agent as three tools -
`agent_memory_remember`, `agent_memory_recall` and
`agent_memory_search` - built on the Python API (`agent_memory.Memory`).

- Clear tool names, descriptions and JSON input schemas
- Works with a local or mock model; **no paid API key** and no network
- Adds **no core dependency**: `crewai` is only used when you have it
  installed, otherwise the same tools run as plain offline objects with
  the same `name` / `description` / `args_schema` / `run` surface
- Notes land in the same store as the CLI and the MCP server

## Run the offline demo (mock agent, no LLM)

```bash
python examples/crewai/tools.py
```

## Plug into a real CrewAI agent

```bash
pip install crewai agent-memory-mini
```

```python
from crewai import Agent
from agent_memory import Memory
from examples.crewai.tools import make_tools

tools = make_tools(Memory(session="my-crew"), tags=["crewai"])
agent = Agent(
    role="Researcher",
    goal="Answer using saved notes before guessing",
    backstory="You keep durable facts in local agent memory.",
    tools=tools,
)
```

Each tool returns JSON text: `remember` returns the stored record,
`recall` and `search` return a list of matching notes, best first.
Invalid input (empty text or query, a non-positive `limit`) raises
`ValueError` instead of saving or returning nonsense.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
