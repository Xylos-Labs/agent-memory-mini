# LangChain Memory Adapter Example

A zero-dependency, offline example wrapping `agent_memory.Memory` with LangChain's `load_memory_variables` / `save_context` memory interface.

- Saves conversation turns via `Memory.remember`
- Recalls relevant notes via `Memory.recall` (keyword or local `--semantic` TF-IDF)
- Requires **no API key**, **no network**, and adds **no core dependencies**

## Run

```bash
python examples/langchain/memory_adapter.py
```

## Plug into a real LangChain chain

```python
from agent_memory import Memory
from examples.langchain.memory_adapter import AgentMemoryAdapter

adapter = AgentMemoryAdapter(Memory(session="my-app"), tags=["chat"])
context = adapter.load_memory_variables({"input": "deploy gate"})
adapter.save_context(
    {"input": "How do deploys work?"},
    {"output": "Deploys go through the staging gate first."},
)
```
