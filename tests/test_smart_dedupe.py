import json
import os
import subprocess
import sys

from agent_memory import store as store_mod
from agent_memory.api import Memory
from agent_memory.conflict import normalized_text, plan_smart_update


def test_normalized_text():
    assert normalized_text("Deploy: on FRIDAYS!") == "deploy on fridays"


def test_plan_exact_duplicate_same_session_only():
    records = [{"id": "a1", "text": "Deploy on Fridays", "session": "ops", "tags": []}]
    plan = plan_smart_update(records, "deploy on fridays!", session="ops")
    assert plan["duplicate"]["id"] == "a1"
    plan = plan_smart_update(records, "deploy on fridays!", session="other")
    assert plan["duplicate"] is None


def test_store_dedupe_returns_existing(tmp_path):
    store = tmp_path / "memory.jsonl"
    first = store_mod.append(store, "Deploy on Fridays", session="ops")
    again = store_mod.append(store, "deploy on fridays!", session="ops", dedupe=True)
    assert again["id"] == first["id"]
    assert again["_deduplicated"] is True
    assert len(store_mod.load_all(store)) == 1
    other = store_mod.append(store, "Deploy on Fridays", session="other", dedupe=True)
    assert other["id"] != first["id"]


def test_store_supersede_similar(tmp_path):
    store = tmp_path / "memory.jsonl"
    old = store_mod.append(store, "the deploy gate is staging first then production", session="ops")
    new = store_mod.append(
        store,
        "the deploy gate is staging first then production always",
        session="ops",
        supersede_similar=True,
    )
    assert new["supersedes"] == old["id"]
    records = store_mod.load_all(store)
    stamped = [r for r in records if r["id"] == old["id"]][0]
    assert stamped["superseded_by"] == new["id"]


def test_supersede_similar_ignores_unrelated(tmp_path):
    store = tmp_path / "memory.jsonl"
    store_mod.append(store, "deploy gate is staging", session="ops")
    new = store_mod.append(
        store, "lunch menu changes weekly", session="ops", supersede_similar=True
    )
    assert "supersedes" not in new


def test_append_many_dedupe_within_batch(tmp_path):
    store = tmp_path / "memory.jsonl"
    results = store_mod.append_many(
        store,
        [
            {"text": "same fact here", "dedupe": True},
            {"text": "Same fact here!", "dedupe": True},
            {"text": "different fact", "dedupe": True},
        ],
    )
    assert results[1]["_deduplicated"] is True
    assert len(store_mod.load_all(store)) == 2


def test_api_dedupe_and_supersede(tmp_path):
    memory = Memory(store=tmp_path / "memory.jsonl", session="ops")
    first = memory.remember("the api rate limit is five per minute")
    again = memory.remember("The API rate limit is five per minute.", dedupe=True)
    assert again["id"] == first["id"]
    updated = memory.remember(
        "the api rate limit is five per minute per user", supersede_similar=True
    )
    assert updated["supersedes"] == first["id"]
    hits = memory.recall("rate limit")
    assert hits[0]["id"] == updated["id"]
    assert first["id"] not in [hit["id"] for hit in hits]


def test_cli_dedupe_flag(tmp_path):
    store = tmp_path / "memory.jsonl"
    env = dict(os.environ)

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    first = run("remember", "Deploy on Fridays")
    assert first.returncode == 0
    again = run("remember", "deploy on fridays", "--dedupe")
    assert again.returncode == 0
    assert json.loads(again.stdout)["_deduplicated"] is True
    assert len(store.read_text(encoding="utf-8").strip().splitlines()) == 1
