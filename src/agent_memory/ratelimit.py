"""Opt-in per-client rate limiting for the HTTP server.

Off by default, so existing setups are unchanged. Set
``AGENT_MEMORY_RATE_LIMIT`` to a positive integer (requests per
minute per client) to turn it on, for example::

    AGENT_MEMORY_RATE_LIMIT=120 agent-memory serve

Clients are keyed by IP address plus a hash of the presented token,
so one noisy token cannot starve another from the same machine, and
the raw token is never stored. Over-limit requests get HTTP 429
with a ``Retry-After`` header. /health is never limited, so
container healthchecks keep working.
"""

from __future__ import annotations

import hashlib
import threading
import time

RATE_LIMIT_ENV = "AGENT_MEMORY_RATE_LIMIT"


def parse_rate_limit(spec: str | None) -> int | None:
    """Parse AGENT_MEMORY_RATE_LIMIT; None means limiting is off."""
    if spec is None or not str(spec).strip():
        return None
    try:
        value = int(str(spec).strip())
    except ValueError:
        raise ValueError(f"{RATE_LIMIT_ENV} must be a positive integer, got {spec!r}") from None
    if value < 1:
        raise ValueError(f"{RATE_LIMIT_ENV} must be a positive integer, got {spec!r}")
    return value


class RateLimiter:
    """Fixed-window counter: at most `limit` requests per `window` seconds."""

    def __init__(self, limit: int, window: float = 60.0, clock=time.monotonic):
        if limit < 1:
            raise ValueError("rate limit must be a positive integer")
        self.limit = limit
        self.window = window
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, tuple[float, int]] = {}

    @staticmethod
    def client_key(address: str, authorization: str) -> str:
        digest = hashlib.sha256(authorization.encode("utf-8")).hexdigest()[:16]
        return f"{address}:{digest}"

    def allow(self, key: str) -> int | None:
        """Record a request; return None when allowed, else seconds to wait."""
        now = self._clock()
        with self._lock:
            started, count = self._hits.get(key, (now, 0))
            if now - started >= self.window:
                started, count = now, 0
            if count >= self.limit:
                return max(1, int(self.window - (now - started)) + 1)
            self._hits[key] = (started, count + 1)
            # Opportunistic cleanup so idle clients do not pile up.
            if len(self._hits) > 1024:
                self._hits = {k: v for k, v in self._hits.items() if now - v[0] < self.window}
            return None
