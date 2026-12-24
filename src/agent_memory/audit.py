"""Opt-in audit log for the HTTP server.

Off by default. Set ``AGENT_MEMORY_AUDIT_LOG`` to a file path and
every HTTP request appends one JSON line::

    {"time": "...", "method": "POST", "path": "/remember",
     "status": 201, "role": "write", "client": "127.0.0.1"}

The log records who did what and whether it worked. It never
records the bearer token, the query string or note text, so the log
itself is safe to keep and share for debugging. Writes are
best-effort: a log failure never breaks the request it describes.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

AUDIT_LOG_ENV = "AGENT_MEMORY_AUDIT_LOG"


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def record(
        self,
        method: str,
        path: str,
        status: int,
        role: str | None,
        client: str,
    ) -> None:
        entry = {
            "time": datetime.now(timezone.utc).isoformat(),
            "method": method,
            "path": path,
            "status": status,
            "role": role,
            "client": client,
        }
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry, sort_keys=True) + "\n")
        except OSError:
            pass  # auditing must never break the request itself
