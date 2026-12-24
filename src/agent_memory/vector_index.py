"""Approximate vector index for very large embedding stores.

Exact cosine over every note is fine up to tens of thousands of
notes. Past that, this index buckets unit vectors by the sign
pattern of a few fixed random projections (locality-sensitive
hashing): a query only scores the notes in its own bucket and the
buckets one bit away, then reranks those candidates by exact
cosine. Results are approximate by design, so it is opt-in
(``AGENT_MEMORY_VECTOR_INDEX=1``) and the exact scan stays the
default. Pure standard library, deterministic for a given seed.
"""

import json
import math
import os
import random
from pathlib import Path

VECTOR_INDEX_ENV = "AGENT_MEMORY_VECTOR_INDEX"


def enabled() -> bool:
    """True when the approximate vector index is switched on."""
    return os.environ.get(VECTOR_INDEX_ENV, "").strip().lower() in {"1", "true", "yes"}


def _unit(vector) -> list:
    values = [float(v) for v in vector]
    norm = math.sqrt(sum(v * v for v in values))
    if norm == 0:
        return values
    return [v / norm for v in values]


class VectorIndex:
    """LSH buckets over unit vectors with exact cosine reranking."""

    def __init__(self, dim: int, bits: int = 12, seed: int = 42) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        if not 1 <= bits <= 24:
            raise ValueError("bits must be between 1 and 24")
        self.dim = dim
        self.bits = bits
        self.seed = seed
        rng = random.Random(seed)
        self._planes = [[rng.gauss(0, 1) for _ in range(dim)] for _ in range(bits)]
        self._vectors: dict = {}
        self._buckets: dict = {}

    def _bucket(self, unit: list) -> int:
        key = 0
        for i, plane in enumerate(self._planes):
            if sum(p * v for p, v in zip(plane, unit)) >= 0:
                key |= 1 << i
        return key

    def add(self, note_id: str, vector) -> None:
        """Add or replace one note vector."""
        unit = _unit(vector)
        if len(unit) != self.dim:
            raise ValueError(f"expected dim {self.dim}, got {len(unit)}")
        self.remove(note_id)
        self._vectors[note_id] = unit
        self._buckets.setdefault(self._bucket(unit), set()).add(note_id)

    def remove(self, note_id: str) -> bool:
        """Drop one note. Returns True when it was present."""
        unit = self._vectors.pop(note_id, None)
        if unit is None:
            return False
        bucket = self._buckets.get(self._bucket(unit))
        if bucket is not None:
            bucket.discard(note_id)
        return True

    def __len__(self) -> int:
        return len(self._vectors)

    def search(self, query, k: int = 10, probe: int = 1) -> list:
        """Top-k ``(note_id, cosine)`` pairs, best first.

        ``probe`` is how many bucket bits may differ: 0 checks only
        the query bucket, 1 also checks every one-bit neighbour
        (the default, a good recall and speed balance). When the
        probed buckets hold fewer than k notes the whole index is
        scored, so small stores still get exact answers.
        """
        if k <= 0 or not self._vectors:
            return []
        unit = _unit(query)
        if len(unit) != self.dim:
            raise ValueError(f"expected dim {self.dim}, got {len(unit)}")
        centre = self._bucket(unit)
        keys = {centre}
        frontier = {centre}
        for _ in range(max(0, probe)):
            frontier = {key ^ (1 << i) for key in frontier for i in range(self.bits)} - keys
            keys |= frontier
        candidates: set = set()
        for key in keys:
            candidates |= self._buckets.get(key, set())
        if len(candidates) < k:
            candidates = set(self._vectors)
        scored = [
            (note_id, sum(q * v for q, v in zip(unit, self._vectors[note_id])))
            for note_id in candidates
        ]
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored[:k]

    def save(self, path: Path) -> None:
        """Persist the index as JSON (vectors plus build parameters)."""
        payload = {
            "dim": self.dim,
            "bits": self.bits,
            "seed": self.seed,
            "vectors": self._vectors,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "VectorIndex":
        """Load an index saved with :meth:`save`."""
        payload = json.loads(path.read_text(encoding="utf-8"))
        index = cls(payload["dim"], bits=payload["bits"], seed=payload["seed"])
        for note_id, vector in payload["vectors"].items():
            index.add(note_id, vector)
        return index
