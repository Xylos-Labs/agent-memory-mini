"""Postgres backend: fake DB-API tests plus store routing.

A live-server test runs only when AGENT_MEMORY_POSTGRES_URL points
at a real database; CI has no server, so the fake covers the SQL
shapes and the routing, and the live check is done manually.
"""

import json
import os

import pytest

from agent_memory import postgres as pg_mod
from agent_memory import store as store_mod


class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        sql = " ".join(sql.split())
        if sql.startswith(("CREATE TABLE", "CREATE INDEX")):
            return
        if sql.startswith("INSERT INTO notes"):
            self.db.append((params[0], params[1]))
        elif sql.startswith("DELETE FROM notes"):
            self.db.clear()
        elif sql.startswith("SELECT data"):
            self.rows = [(data,) for _id, data in self.db]
        elif sql.startswith("SELECT COUNT"):
            self.rows = [(len(self.db),)]
        else:  # pragma: no cover - guards against new SQL shapes
            raise AssertionError(sql)

    def executemany(self, sql, seq):
        for params in seq:
            self.execute(sql, params)

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


class FakeConnection:
    def __init__(self, db):
        self.db = db
        self.committed = False
        self.closed = False

    def cursor(self):
        return FakeCursor(self.db)

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


@pytest.fixture()
def fake_pg(monkeypatch):
    db = []
    monkeypatch.setenv(pg_mod.POSTGRES_URL_ENV, "postgresql://fake/db")
    monkeypatch.setattr(pg_mod, "_default_connect", lambda url: FakeConnection(db))
    return db


def test_postgres_store_roundtrip(fake_pg):
    store = pg_mod.PostgresStore()
    store.append_record({"id": "a1", "text": "one", "tags": []})
    store.append_many([{"id": "b2", "text": "two"}, {"id": "c3", "text": "three"}])
    assert store.count() == 3
    assert [r["text"] for r in store.load_all()] == ["one", "two", "three"]
    store.write_all([{"id": "d4", "text": "only"}])
    assert [r["id"] for r in store.load_all()] == ["d4"]


def test_store_routes_to_postgres_when_configured(fake_pg, tmp_path):
    path = tmp_path / "memory.jsonl"
    first = store_mod.append(path, "shared note", tags=["Team"])
    store_mod.append(path, "replacement", supersedes=first["id"])
    records = store_mod.load_all(path)
    assert [r["text"] for r in records] == ["shared note", "replacement"]
    assert records[0]["tags"] == ["team"]
    assert records[0]["superseded_by"] == records[1]["id"]
    assert not path.exists()
    checked, valid, errors, _warnings = store_mod.doctor_report(path)
    assert (checked, valid, errors) == (2, 2, [])
    with pytest.raises(ValueError, match="pg_dump"):
        store_mod.backup(path)
    with pytest.raises(ValueError, match="cannot be encrypted"):
        store_mod.append(path, "x", passphrase="secret")


def test_sqlite_path_wins_over_postgres_env(fake_pg, tmp_path):
    path = tmp_path / "local.db"
    store_mod.append(path, "local only")
    assert [r["text"] for r in store_mod.load_all(path)] == ["local only"]
    assert fake_pg == []


def test_no_url_no_backend(monkeypatch):
    monkeypatch.delenv(pg_mod.POSTGRES_URL_ENV, raising=False)
    assert pg_mod.postgres_url() is None
    with pytest.raises(pg_mod.PostgresUnavailable):
        pg_mod.PostgresStore()


@pytest.mark.skipif(
    not os.environ.get("AGENT_MEMORY_POSTGRES_LIVE_URL"),
    reason="set AGENT_MEMORY_POSTGRES_LIVE_URL for the live server test",
)
def test_live_postgres_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setenv(pg_mod.POSTGRES_URL_ENV, os.environ["AGENT_MEMORY_POSTGRES_LIVE_URL"])
    path = tmp_path / "memory.jsonl"
    store_mod.write_all(path, [])
    store_mod.append(path, "live note", tags=["Live"])
    records = store_mod.load_all(path)
    assert records[-1]["text"] == "live note"
    assert json.loads(json.dumps(records[-1]))["tags"] == ["live"]
