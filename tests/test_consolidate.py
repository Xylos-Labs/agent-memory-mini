"""Tests for `consolidate`: decision fields, plain notes, deletion, errors."""

import json
import subprocess
import sys

from agent_memory import consolidate as consolidate_mod


def _note(note_id, text, day, session="work", tags=None, **decision):
    record = {
        "id": note_id,
        "timestamp": f"{day}T10:00:00+00:00",
        "recorded_at": f"{day}T10:00:00+00:00",
        "session": session,
        "text": text,
        "tags": tags or [],
    }
    record.update(decision)
    return record


def _decision(note_id, text, day, effective, scope="mobile", **extra):
    return _note(
        note_id,
        text,
        day,
        policy_key="login.rate_limit",
        scope=scope,
        effective_from=f"{effective}T00:00:00+00:00",
        **extra,
    )


def _seed(tmp_path, notes):
    store = tmp_path / "memory.jsonl"
    store.write_text("".join(json.dumps(n) + "\n" for n in notes), encoding="utf-8")
    return store


def _load(store):
    return [json.loads(line) for line in store.read_text(encoding="utf-8").splitlines() if line]


def _run(tmp_path, *args):
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(tmp_path / "memory.jsonl"), *args],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )


def test_plan_groups_decisions_by_policy_and_scope():
    notes = [
        _decision("aaaa0001", "5 per minute", "2026-12-01", "2026-12-01"),
        _decision("aaaa0002", "3 per minute", "2026-12-02", "2026-12-12"),
        _decision("aaaa0003", "10 per minute", "2026-12-02", "2026-12-02", scope="web"),
        _note("aaaa0004", "plain thought", "2026-12-02"),
        _note("aaaa0005", "other session", "2026-12-02", session="home"),
    ]
    plans = consolidate_mod.plan_consolidation(notes, "work")
    assert [(p["policy_key"], p["scope"]) for p in plans] == [
        ("login.rate_limit", "mobile"),
        ("login.rate_limit", "web"),
        (None, None),
    ]
    assert plans[0]["source_ids"] == ["aaaa0001", "aaaa0002"]
    assert plans[0]["effective_from"] == "2026-12-12T00:00:00+00:00"
    assert plans[0]["supersedes"] == "aaaa0002"
    assert plans[2]["source_ids"] == ["aaaa0004"]


def test_consolidate_with_decision_fields_resolve_answers(tmp_path):
    notes = [
        _decision("aaaa0001", "5 per minute", "2026-12-01", "2026-12-01", tags=["auth"]),
        _decision(
            "aaaa0002",
            "3 per minute",
            "2026-12-02",
            "2026-12-12",
            tags=["limits"],
            valid_until="2027-01-01T00:00:00+00:00",
        ),
        _note("aaaa0003", "plain thought", "2026-12-02", tags=["misc"]),
        _note("aaaa0004", "other session", "2026-12-02", session="home"),
    ]
    store = _seed(tmp_path, notes)

    result = _run(tmp_path, "consolidate", "--session", "work")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["session"] == "work"
    assert report["deleted_originals"] is False
    assert report["deleted_count"] == 0
    assert report["source_ids"] == ["aaaa0001", "aaaa0002", "aaaa0003"]
    assert len(report["consolidated_ids"]) == 2
    for consolidated_id in report["consolidated_ids"]:
        assert consolidated_id in result.stdout

    records = _load(store)
    # Originals (and the other session) are kept by default.
    assert {r["id"] for r in records} >= {"aaaa0001", "aaaa0002", "aaaa0003", "aaaa0004"}
    by_id = {r["id"]: r for r in records}
    decision = by_id[report["notes"][0]["id"]]
    assert decision["policy_key"] == "login.rate_limit"
    assert decision["scope"] == "mobile"
    assert decision["effective_from"] == "2026-12-12T00:00:00+00:00"
    assert decision["valid_until"] == "2027-01-01T00:00:00+00:00"
    assert decision["supersedes"] == "aaaa0002"
    assert decision["session"] == "work"
    assert decision["consolidated_from"] == ["aaaa0001", "aaaa0002"]
    assert decision["tags"] == ["auth", "consolidated", "limits"]
    assert "5 per minute" in decision["text"] and "3 per minute" in decision["text"]

    plain = by_id[report["notes"][1]["id"]]
    assert "policy_key" not in plain and "scope" not in plain
    assert "effective_from" not in plain
    assert plain["consolidated_from"] == ["aaaa0003"]

    # Resolve answers with the consolidated decision from its effective date.
    resolved = _run(
        tmp_path, "resolve", "login.rate_limit", "--at", "2026-12-12", "--scope", "mobile"
    )
    assert resolved.returncode == 0, resolved.stderr
    answer = json.loads(resolved.stdout)
    assert answer["status"] == "resolved"
    assert answer["source_id"] == decision["id"]
    assert "3 per minute" in answer["value"]

    # Before that date the kept original still answers.
    earlier = _run(
        tmp_path, "resolve", "login.rate_limit", "--at", "2026-12-11", "--scope", "mobile"
    )
    answer = json.loads(earlier.stdout)
    assert answer["status"] == "resolved"
    assert answer["source_id"] == "aaaa0001"
    assert answer["value"] == "5 per minute"


def test_consolidate_without_decision_fields(tmp_path):
    notes = [
        _note("aaaa0001", "use sqlite for the prototype", "2026-12-01", tags=["db"]),
        _note("aaaa0002", "add an index on session", "2026-12-02", tags=["db", "perf"]),
    ]
    store = _seed(tmp_path, notes)

    result = _run(tmp_path, "consolidate", "--session", "work")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert len(report["consolidated_ids"]) == 1

    records = _load(store)
    assert {r["id"] for r in records} >= {"aaaa0001", "aaaa0002"}
    consolidated = next(r for r in records if r["id"] == report["consolidated_ids"][0])
    assert "policy_key" not in consolidated
    assert "scope" not in consolidated
    assert "effective_from" not in consolidated
    assert consolidated["consolidated_from"] == ["aaaa0001", "aaaa0002"]
    assert consolidated["tags"] == ["consolidated", "db", "perf"]
    assert "use sqlite for the prototype" in consolidated["text"]
    assert "add an index on session" in consolidated["text"]

    # No decision was invented, so resolve has nothing to answer with.
    resolved = _run(tmp_path, "resolve", "login.rate_limit", "--scope", "mobile")
    assert json.loads(resolved.stdout)["status"] == "insufficient_evidence"


def test_consolidate_delete_originals(tmp_path):
    notes = [
        _decision("aaaa0001", "5 per minute", "2026-12-01", "2026-12-01"),
        _decision("aaaa0002", "3 per minute", "2026-12-02", "2026-12-12"),
        _note("aaaa0003", "other session", "2026-12-02", session="home"),
    ]
    store = _seed(tmp_path, notes)

    result = _run(tmp_path, "consolidate", "--session", "work", "--delete-originals")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["deleted_originals"] is True
    assert report["deleted_count"] == 2

    records = _load(store)
    assert {r["id"] for r in records} == {report["consolidated_ids"][0], "aaaa0003"}

    resolved = _run(
        tmp_path, "resolve", "login.rate_limit", "--at", "2026-12-12", "--scope", "mobile"
    )
    answer = json.loads(resolved.stdout)
    assert answer["status"] == "resolved"
    assert answer["source_id"] == report["consolidated_ids"][0]


def test_consolidate_missing_session_exits_nonzero(tmp_path):
    store = _seed(tmp_path, [_note("aaaa0001", "work note", "2026-12-01")])
    before = store.read_bytes()

    result = _run(tmp_path, "consolidate", "--session", "nope")
    assert result.returncode == 2
    assert "no notes in session 'nope'" in result.stderr
    assert store.read_bytes() == before


def test_consolidate_empty_store_exits_nonzero(tmp_path):
    store = tmp_path / "memory.jsonl"
    store.touch()

    result = _run(tmp_path, "consolidate", "--session", "work")
    assert result.returncode == 2
    assert "missing or empty session" in result.stderr
    assert _load(store) == []


def test_consolidate_missing_store_file_exits_nonzero(tmp_path):
    result = _run(tmp_path, "consolidate", "--session", "work")
    assert result.returncode == 2
    assert "no notes in session 'work'" in result.stderr
    assert not (tmp_path / "memory.jsonl").exists()


def test_consolidate_requires_session_flag(tmp_path):
    _seed(tmp_path, [_note("aaaa0001", "work note", "2026-12-01")])
    result = _run(tmp_path, "consolidate")
    assert result.returncode == 2
    assert "--session" in result.stderr


def test_consolidate_blank_session_exits_nonzero(tmp_path):
    store = _seed(tmp_path, [_note("aaaa0001", "work note", "2026-12-01")])
    before = store.read_bytes()
    result = _run(tmp_path, "consolidate", "--session", "  ")
    assert result.returncode == 2
    assert "non-empty --session" in result.stderr
    assert store.read_bytes() == before


def test_consolidate_rerun_reuses_note_then_can_delete_originals(tmp_path):
    notes = [_decision("aaaa0001", "3 per minute", "2026-12-02", "2026-12-12")]
    store = _seed(tmp_path, notes)

    first = _run(tmp_path, "consolidate", "--session", "work")
    assert first.returncode == 0, first.stderr
    first_report = json.loads(first.stdout)
    assert first_report["notes"][0]["reused"] is False

    second = _run(tmp_path, "consolidate", "--session", "work")
    assert second.returncode == 0, second.stderr
    second_report = json.loads(second.stdout)
    assert second_report["consolidated_ids"] == first_report["consolidated_ids"]
    assert second_report["notes"][0]["reused"] is True
    assert len(_load(store)) == 2

    third = _run(tmp_path, "consolidate", "--session", "work", "--delete-originals")
    assert third.returncode == 0, third.stderr
    assert json.loads(third.stdout)["deleted_count"] == 1
    assert [r["id"] for r in _load(store)] == first_report["consolidated_ids"]

    # Nothing is left to consolidate once only the consolidated note remains.
    fourth = _run(tmp_path, "consolidate", "--session", "work")
    assert fourth.returncode == 2
    assert "only consolidated notes" in fourth.stderr


def test_consolidate_dry_run_previews_without_changing_store(tmp_path):
    notes = [
        _decision("aaaa0001", "5 per minute", "2026-12-01", "2026-12-01"),
        _decision("aaaa0002", "3 per minute", "2026-12-02", "2026-12-12"),
        _note("aaaa0003", "plain thought", "2026-12-02"),
    ]
    store = _seed(tmp_path, notes)
    before = store.read_bytes()

    result = _run(tmp_path, "consolidate", "--session", "work", "--dry-run")

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["dry_run"] is True
    assert report["source_ids"] == ["aaaa0001", "aaaa0002", "aaaa0003"]
    assert report["consolidated_ids"] == []
    assert report["would_create_count"] == 2
    assert report["deleted_originals"] is False
    assert report["deleted_count"] == 0
    assert all(note["would_create"] for note in report["notes"])
    assert store.read_bytes() == before


def test_consolidate_dry_run_previews_reuse_and_original_deletion(tmp_path):
    notes = [
        _decision("aaaa0001", "5 per minute", "2026-12-01", "2026-12-01"),
        _decision("aaaa0002", "3 per minute", "2026-12-02", "2026-12-12"),
    ]
    store = _seed(tmp_path, notes)
    first = _run(tmp_path, "consolidate", "--session", "work")
    assert first.returncode == 0, first.stderr
    before = store.read_bytes()
    first_report = json.loads(first.stdout)

    result = _run(
        tmp_path, "consolidate", "--session", "work", "--dry-run", "--delete-originals"
    )

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["dry_run"] is True
    assert report["consolidated_ids"] == first_report["consolidated_ids"]
    assert report["would_create_count"] == 0
    assert all(note["reused"] and not note["would_create"] for note in report["notes"])
    assert report["would_delete_originals"] is True
    assert report["would_delete_count"] == 2
    assert report["would_delete_ids"] == ["aaaa0001", "aaaa0002"]
    assert report["deleted_originals"] is False
    assert store.read_bytes() == before


def test_consolidate_dry_run_rejects_a_value(tmp_path):
    result = _run(tmp_path, "consolidate", "--session", "work", "--dry-run=maybe")
    assert result.returncode == 2
    assert "argument --dry-run: ignored explicit argument" in result.stderr