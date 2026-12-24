"""Optional Postgres backend for large or shared stores.

JSONL stays the default and SQLite covers single-machine scale. When
several machines or processes must share one memory, set
``AGENT_MEMORY_POSTGRES_URL`` (for example
``postgresql://user:pass@host:5432/agent_memory``) and install the
extra: ``pip install "agent-memory-mini[postgres]"``. Every store
operation then reads and writes a ``notes`` table (one JSONB row per
note, insertion order kept by a serial column) instead of the file.

The driver is imported lazily, so the core install stays
dependency-free. A DB-API connection factory can be injected, which
is how the tests exercise this module without a server.
"""

import json
import os

POSTGRES_URL_ENV = "AGENT_MEMORY_POSTGRES_URL"


class PostgresUnavailable(RuntimeError):
    """The Postgres extra is not installed or no URL is configured."""


def postgres_url() -> str | None:
    """The configured Postgres URL, or None when the backend is off."""
    return os.environ.get(POSTGRES_URL_ENV) or None


def available() -> bool:
    """True when the psycopg driver can be imported."""
    try:
        import psycopg  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return False
    return True


def _default_connect(url: str):
    try:
        import psycopg  # type: ignore[import-not-found]
    except ImportError as exc:
        raise PostgresUnavailable(
            'Postgres backend needs the extra: pip install "agent-memory-mini[postgres]"'
        ) from exc
    return psycopg.connect(url)


class PostgresStore:
    """Note storage on Postgres, mirroring the file store operations."""

    def __init__(self, url: str | None = None, connect=None) -> None:
        self.url = url or postgres_url()
        if not self.url and connect is None:
            raise PostgresUnavailable(f"{POSTGRES_URL_ENV} is not set")
        url = self.url
        self._connect = connect or (lambda: _default_connect(url or ""))

    def _run(self, work):
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS notes "
                    "(seq BIGSERIAL PRIMARY KEY, id TEXT, data JSONB NOT NULL)"
                )
                cur.execute("CREATE INDEX IF NOT EXISTS notes_id ON notes(id)")
                result = work(cur)
            conn.commit()
            return result
        finally:
            conn.close()

    def load_all(self) -> list:
        """All records in insertion order."""

        def work(cur):
            cur.execute("SELECT data FROM notes ORDER BY seq")
            records = []
            for (data,) in cur.fetchall():
                records.append(json.loads(data) if isinstance(data, str) else data)
            return records

        return self._run(work)

    def append_record(self, record: dict) -> dict:
        """Insert one already-built record and return it."""

        def work(cur):
            cur.execute(
                "INSERT INTO notes (id, data) VALUES (%s, %s::jsonb)",
                (str(record.get("id", "")), json.dumps(record, ensure_ascii=False)),
            )
            return record

        return self._run(work)

    def append_many(self, records: list) -> int:
        """Insert many records in one transaction. Returns the count."""

        def work(cur):
            cur.executemany(
                "INSERT INTO notes (id, data) VALUES (%s, %s::jsonb)",
                [(str(r.get("id", "")), json.dumps(r, ensure_ascii=False)) for r in records],
            )
            return len(records)

        return self._run(work)

    def write_all(self, records: list) -> None:
        """Replace every note with *records*, in one transaction."""

        def work(cur):
            cur.execute("DELETE FROM notes")
            cur.executemany(
                "INSERT INTO notes (id, data) VALUES (%s, %s::jsonb)",
                [(str(r.get("id", "")), json.dumps(r, ensure_ascii=False)) for r in records],
            )

        self._run(work)

    def count(self) -> int:
        """How many notes are stored."""

        def work(cur):
            cur.execute("SELECT COUNT(*) FROM notes")
            return int(cur.fetchone()[0])

        return self._run(work)
