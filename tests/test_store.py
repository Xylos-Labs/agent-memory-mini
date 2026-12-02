import pytest

from agent_memory import store as store_mod


def test_append_and_load(tmp_path):
    p = tmp_path / "memory.jsonl"
    r = store_mod.append(p, "fixed login bug", tags=["Bug", " auth "], session="s1")
    assert r["text"] == "fixed login bug"
    assert r["tags"] == ["auth", "bug"]
    assert r["session"] == "s1"
    assert len(r["id"]) == 8
    assert store_mod.load_all(p) == [r]


def test_append_empty_raises(tmp_path):
    with pytest.raises(ValueError):
        store_mod.append(tmp_path / "m.jsonl", "   ")


def test_load_missing_file_is_empty(tmp_path):
    assert store_mod.load_all(tmp_path / "nope.jsonl") == []


def test_delete_by_prefix(tmp_path):
    p = tmp_path / "m.jsonl"
    r1 = store_mod.append(p, "one")
    store_mod.append(p, "two")
    assert store_mod.delete(p, r1["id"][:4]) is True
    assert [r["text"] for r in store_mod.load_all(p)] == ["two"]
    assert store_mod.delete(p, "deadbeef") is False


def test_append_records_recorded_at_and_decision_fields(tmp_path):
    p = tmp_path / "m.jsonl"
    r = store_mod.append(
        p,
        "login limit 5 per minute",
        policy_key="login.rate_limit",
        scope="mobile",
        effective_from="2026-12-01T00:00:00+00:00",
        valid_until="2026-12-31T00:00:00+00:00",
    )
    assert r["recorded_at"]
    assert r["timestamp"] == r["recorded_at"]
    assert r["policy_key"] == "login.rate_limit"
    assert r["scope"] == "mobile"
    assert r["effective_from"] == "2026-12-01T00:00:00+00:00"
    assert r["valid_until"] == "2026-12-31T00:00:00+00:00"
    assert "supersedes" not in r


def test_append_decision_defaults_scope_and_effective_from(tmp_path):
    p = tmp_path / "m.jsonl"
    r = store_mod.append(p, "login limit 5 per minute", policy_key="login.rate_limit")
    assert r["scope"] == "all"
    assert r["effective_from"] == r["recorded_at"]


def test_append_plain_note_has_no_decision_fields(tmp_path):
    p = tmp_path / "m.jsonl"
    r = store_mod.append(p, "fixed login bug")
    assert r["recorded_at"]
    assert "policy_key" not in r
    assert "scope" not in r
    assert "effective_from" not in r
