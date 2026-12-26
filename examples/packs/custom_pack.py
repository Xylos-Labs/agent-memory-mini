"""Define a custom sector pack with the Pack SDK and use it offline.

Run: python examples/packs/custom_pack.py [store-path]

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
"""

from __future__ import annotations

import sys
from pathlib import Path

from agent_memory import Memory, SectorPack, apply_pack
from agent_memory.packs import (
    ConnectorSpec,
    PackPolicy,
    PackTemplate,
    RecordSchema,
)


def build_pack() -> SectorPack:
    """A small research-group pack, defined entirely as data."""
    return SectorPack(
        name="research-lab",
        sector="university",
        version="0.1.0",
        description="Example research lab pack: experiments and decisions.",
        tags=("research",),
        templates=(
            PackTemplate(
                name="experiment",
                description="One experiment and its outcome.",
                body="Experiment: {text}\nResult:\nNext step:",
                tags=("experiment",),
            ),
        ),
        schemas=(
            RecordSchema(
                name="experiment",
                description="One experiment tied to a project.",
                required_fields=("project", "status"),
                optional_fields=("owner",),
                tags=("experiment",),
                template="experiment",
                policy="standard",
            ),
        ),
        policies=(
            PackPolicy(
                name="standard",
                description="Keep decisions auditable; never store credentials.",
                retention_days=730,
                require_human_decision=True,
            ),
        ),
        connectors=(
            ConnectorSpec(
                name="file-import",
                kind="file",
                direction="in",
                description="The lab imports notes from files it controls.",
            ),
        ),
        hard_limits=("Example pack only; adapt policies before real use.",),
    )


def demo(store: str | Path) -> dict:
    memory = Memory(store=store)
    handle = apply_pack(memory, build_pack())
    handle.remember(
        "experiment",
        "Hybrid recall beat BM25 on the lab benchmark",
        fields={"project": "memory", "status": "done", "owner": "lab"},
    )
    hits = handle.recall("hybrid recall benchmark", schema_name="experiment")
    return {"count": handle.count(), "hits": [hit["text"] for hit in hits]}


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else ".agent-memory/pack-demo.jsonl"
    result = demo(target)
    print(f"Saved {result['count']} pack record(s) to {target}")
    for hit in result["hits"]:
        print(hit)
