from agent_memory import store as store_mod
from agent_memory.api import Memory


def test_sqlite_roundtrip_and_default_jsonl(tmp_path):
    db = tmp_path / "memory.db"
    mem = Memory(store=db)
    mem.remember("car tyres need replacing", tags=["Car"])
    mem.remember("login uses oauth", tags=["auth"])
    assert [r["text"] for r in store_mod.load_all(db)] == [
        "car tyres need replacing",
        "login uses oauth",
    ]
    assert mem.recall("tyres")
    assert store_mod.is_sqlite(db)
    jsonl = tmp_path / "memory.jsonl"
    Memory(store=jsonl).remember("plain note")
    assert jsonl.read_text().strip().startswith("{")


def test_sqlite_update_delete_doctor(tmp_path):
    db = tmp_path / "memory.sqlite3"
    mem = Memory(store=db)
    rec = mem.remember("old fact")
    mem.remember("new fact", supersedes=rec["id"])
    records = store_mod.load_all(db)
    assert records[0]["superseded_by"] == records[1]["id"]
    checked, valid, errors, _warnings = store_mod.doctor_report(db)
    assert (checked, valid, errors) == (2, 2, [])
    assert store_mod.delete(db, records[1]["id"])
    assert len(store_mod.load_all(db)) == 1
