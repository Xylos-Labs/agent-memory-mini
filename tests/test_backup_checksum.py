import json

import pytest

from agent_memory import store as store_mod


def make_store(tmp_path):
    store = tmp_path / "memory.jsonl"
    store.write_text(
        json.dumps({"id": "a1", "text": "first note", "timestamp": "2026-12-23T00:00:00Z"}) + "\n",
        encoding="utf-8",
    )
    return store


def test_backup_writes_checksum_and_verifies(tmp_path):
    store = make_store(tmp_path)
    dest = store_mod.backup(store)
    sidecar = store_mod.checksum_path(dest)
    assert sidecar.is_file()
    assert dest.name in sidecar.read_text()
    assert store_mod.verify_backup(dest) == 1


def test_tampered_but_valid_json_backup_fails_verify(tmp_path):
    store = make_store(tmp_path)
    dest = store_mod.backup(store)
    # Change the note text; every line stays valid JSON, so only the
    # checksum can catch this.
    dest.write_text(dest.read_text().replace("first note", "edited note"))
    with pytest.raises(ValueError, match="checksum"):
        store_mod.verify_backup(dest)


def test_backup_without_sidecar_still_verifies(tmp_path):
    store = make_store(tmp_path)
    dest = store_mod.backup_to(store, tmp_path / "snap.jsonl")
    store_mod.checksum_path(dest).unlink()
    assert store_mod.verify_backup(dest) == 1


def test_backup_to_writes_checksum(tmp_path):
    store = make_store(tmp_path)
    dest = store_mod.backup_to(store, tmp_path / "snap.jsonl")
    assert store_mod.checksum_path(dest).is_file()
    assert store_mod.verify_backup(dest) == 1
