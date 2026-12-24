"""In-process recall cache: LRU with a time-to-live.

Repeated identical recall queries (an agent asking the same thing
every turn) skip the ranking work. The cache is opt-in
(``Memory(cache=True)``), bounded, thread-safe, and keyed by the
store fingerprint plus the full query shape, so a changed store or
a different filter never serves a stale answer. Pure standard
library.
"""

import threading
import time
from collections import OrderedDict


class RecallCache:
    """Bounded least-recently-used cache with per-entry expiry."""

    def __init__(self, maxsize: int = 256, ttl_seconds: float = 300.0, clock=None) -> None:
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.maxsize = maxsize
        self.ttl_seconds = ttl_seconds
        self._clock = clock or time.monotonic
        self._entries: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key):
        """The cached value for *key*, or None on miss or expiry."""
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.misses += 1
                return None
            value, stored_at = entry
            if now - stored_at >= self.ttl_seconds:
                del self._entries[key]
                self.misses += 1
                return None
            self._entries.move_to_end(key)
            self.hits += 1
            return value

    def put(self, key, value) -> None:
        """Store *value* under *key*, evicting the oldest entries."""
        with self._lock:
            self._entries[key] = (value, self._clock())
            self._entries.move_to_end(key)
            while len(self._entries) > self.maxsize:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        """Drop every entry (hit and miss counters are kept)."""
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def stats(self) -> dict:
        """Hit, miss, size and capacity counters."""
        with self._lock:
            return {
                "hits": self.hits,
                "misses": self.misses,
                "size": len(self._entries),
                "maxsize": self.maxsize,
                "ttl_seconds": self.ttl_seconds,
            }
