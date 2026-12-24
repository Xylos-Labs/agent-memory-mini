"""Durable write queue for high-volume remember calls.

Agents that save many notes per second should not pay a store
rewrite (or a lock wait) per note. ``WriteQueue`` spools remember
payloads to a JSONL file beside the store, then ``flush()`` writes
the whole batch in one store operation. The spool survives a crash:
payloads are removed only after the batch lands, so a restart can
flush what was queued. An optional background worker flushes on an
interval. Opt-in only; direct ``remember`` is unchanged.
"""

import json
import threading
from pathlib import Path

from . import store as store_mod


class WriteQueue:
    """Spool remember payloads and flush them to a store in batches."""

    def __init__(self, store_path: Path, passphrase: str | None = None) -> None:
        self.store_path = Path(store_path)
        self.spool_path = self.store_path.with_name(self.store_path.name + ".queue.jsonl")
        self._passphrase = passphrase
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()

    def enqueue(self, text: str, **fields) -> int:
        """Queue one note. Returns the number now waiting."""
        text = (text or "").strip()
        if not text:
            raise ValueError("note text must not be empty")
        payload = {"text": text, **fields}
        with self._lock:
            self.spool_path.parent.mkdir(parents=True, exist_ok=True)
            with self.spool_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
            return self._pending_locked()

    def pending(self) -> int:
        """How many payloads are waiting in the spool."""
        with self._lock:
            return self._pending_locked()

    def _pending_locked(self) -> int:
        if not self.spool_path.exists():
            return 0
        return sum(
            1 for line in self.spool_path.read_text(encoding="utf-8").splitlines() if line.strip()
        )

    def flush(self) -> list:
        """Write every queued note to the store. Returns the records.

        The spool is cleared only after the batch is stored, so a
        failure mid-flush leaves the payloads queued for a retry.
        """
        with self._lock:
            if not self.spool_path.exists():
                return []
            payloads = [
                json.loads(line)
                for line in self.spool_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if not payloads:
                return []
            records = store_mod.append_many(self.store_path, payloads, passphrase=self._passphrase)
            self.spool_path.unlink(missing_ok=True)
            return records

    def start_worker(self, interval_seconds: float = 5.0) -> None:
        """Flush in a background thread every *interval_seconds*."""
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop.clear()

        def run() -> None:
            while not self._stop.wait(interval_seconds):
                self.flush()

        self._worker = threading.Thread(target=run, daemon=True, name="agent-memory-queue")
        self._worker.start()

    def stop_worker(self, flush: bool = True) -> list:
        """Stop the background worker, flushing what is left by default."""
        self._stop.set()
        if self._worker is not None:
            self._worker.join(timeout=10)
            self._worker = None
        return self.flush() if flush else []
