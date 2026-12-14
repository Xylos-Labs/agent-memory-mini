"""Tests for `retention`: dry-run, archive, delete, decision-note guard."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from agent_memory import retention as retention_mod
from agent_memory import store as store_mod

NOW = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)


def _note(note_id, text, when, **extra):
    stamp = when.isoformat() if isinstance(when, datetime) else when
    record = {
        "id": note_id,
        "timestamp": stamp,
        "recorded_at": stamp,
        "session": "default",
        "text": text,
        "tags": [],
    }
    record.update(extra)
    return record


def _seed(tmp_path, notes):
    store = tmp_path / "memory.jsonl"
    store.write_text("".join(json.dumps(n) + "\n" for n in notes), encoding="utf-8")
    return store


def _load(store):
    return [json.loads(line) for line in store.read_text(encoding="utf-8").splitlines() if line]


def _run(tmp_path, *args, env=None):
    store = tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        cwd=".",
        check=False,
        env={**os.environ, **(env or {})},
    )


def _mixed_notes():
    """Two expired notes, one fresh, one old decision still in force."""
    now = datetime.now(timezone.utc)
    return [
        _note("aaaa0001", "old one", now - timedelta(days=200)),
        _note(
            "aaaa0002",
            "old decision, validity ended",
            now - timedelta(days=200),
            policy_key="login.rate_limit",
            scope="all",
            valid_until=(now - timedelta(days=1)).isoformat(),
        ),
        _note("aaaa0003", "fresh one", now - timedelta(days=10)),
        _note(
            "aaaa0004",
            "old decision, still in force",
            now - timedelta(days=200),
            policy_key="login.rate_limit",
            scope="all",
            valid_until=(now + timedelta(days=30)).isoformat(),
        ),
    ]


def test_expired_records_strictly_older_than_cutoff():
    notes = [
        _note("aaaa0001", "just expired", NOW - timedelta(days=180, seconds=1)),
        _note("aaaa0002", "exactly at cutoff", NOW - timedelta(days=180)),
        _note("aaaa0003", "fresh", NOW - timedelta(days=179)),
        _note("aaaa0004", "from the future", NOW + timedelta(days=1)),
    ]
    expired = retention_mod.expired_records(notes, 180, now=NOW)
    assert [r["id"] for r in expired] == ["aaaa0001"]


def test_expired_records_never_expires_future_valid_until():
    old = NOW - timedelta(days=200)
    notes = [
        _note("aaaa0001", "in force", old, policy_key="k", valid_until="2027-01-01"),
        _note("aaaa0002", "validity ended", old, policy_key="k", valid_until="2026-12-01"),
        _note(
            "aaaa0003",
            "ends exactly now",
            old,
            policy_key="k",
            valid_until=NOW.isoformat(),
        ),
        _note("aaaa0004", "no validity end", old, policy_key="k"),
    ]
    expired = retention_mod.expired_records(notes, 180, now=NOW)
    assert [r["id"] for r in expired] == ["aaaa0002", "aaaa0003", "aaaa0004"]


def test_expired_records_keeps_unparseable_dates():
    old = (NOW - timedelta(days=200)).isoformat()
    notes = [
        _note("aaaa0001", "bad timestamp", "not-a-date"),
        {"id": "aaaa0002", "session": "default", "text": "no timestamp", "tags": []},
        _note("aaaa0003", "bad valid_until", old, policy_key="k", valid_until="banana"),
        _note("aaaa0004", "zulu timestamp", "2026-01-01T10:00:00Z"),
    ]
    expired = retention_mod.expired_records(notes, 180, now=NOW)
    assert [r["id"] for r in expired] == ["aaaa0004"]


def test_retention_dry_run_changes_nothing(tmp_path):
    store = _seed(tmp_path, _mixed_notes())
    before = store.read_bytes()

    result = _run(tmp_path, "retention", "--older-than", "180d", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2 notes older than 180 days would be archived."
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_retention_dry_run_delete_previews_deletion(tmp_path):
    store = _seed(tmp_path, _mixed_notes())
    before = store.read_bytes()

    result = _run(tmp_path, "retention", "--older-than", "180d", "--delete", "--dry-run", "--yes")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2 notes older than 180 days would be deleted."
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_retention_archive_moves_old_notes_to_archive(tmp_path):
    store = _seed(tmp_path, _mixed_notes())

    result = _run(tmp_path, "retention", "--older-than", "180d", "--archive")
    assert result.returncode == 0, result.stderr
    archive = tmp_path / "memory.archive.jsonl"
    assert result.stdout.strip() == f"Archived 2 notes older than 180 days to {archive}."
    # Fresh note and the still-valid decision stay; expired ones move out.
    assert [r["id"] for r in _load(store)] == ["aaaa0003", "aaaa0004"]
    archived = _load(archive)
    assert [r["id"] for r in archived] == ["aaaa0001", "aaaa0002"]
    assert archived[0]["text"] == "old one"


def test_retention_archive_dedupes_notes_already_archived(tmp_path):
    notes = _mixed_notes()
    store = _seed(tmp_path, notes)
    archive = tmp_path / "memory.archive.jsonl"
    archive.write_text(json.dumps(notes[0]) + "\n", encoding="utf-8")

    result = _run(tmp_path, "retention", "--older-than", "180d", "--archive")
    assert result.returncode == 0, result.stderr
    assert [r["id"] for r in _load(store)] == ["aaaa0003", "aaaa0004"]
    assert [r["id"] for r in _load(archive)] == ["aaaa0001", "aaaa0002"]


def test_retention_archive_with_nothing_old_creates_no_archive(tmp_path):
    now = datetime.now(timezone.utc)
    store = _seed(tmp_path, [_note("aaaa0001", "fresh", now - timedelta(days=10))])
    before = store.read_bytes()

    result = _run(tmp_path, "retention", "--older-than", "180d", "--archive")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "No notes older than 180 days."
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_retention_delete_without_yes_changes_nothing(tmp_path):
    store = _seed(tmp_path, _mixed_notes())
    before = store.read_bytes()

    result = _run(tmp_path, "retention", "--older-than", "180d", "--delete")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == (
        "Would delete 2 notes older than 180 days. Re-run with --yes to delete."
    )
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_retention_delete_with_yes_removes_old_notes(tmp_path):
    store = _seed(tmp_path, _mixed_notes())

    result = _run(tmp_path, "retention", "--older-than", "180d", "--delete", "--yes")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Deleted 2 notes older than 180 days."
    assert [r["id"] for r in _load(store)] == ["aaaa0003", "aaaa0004"]
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_retention_singular_and_one_day_wording(tmp_path):
    now = datetime.now(timezone.utc)
    _seed(tmp_path, [_note("aaaa0001", "old", now - timedelta(days=2))])

    result = _run(tmp_path, "retention", "--older-than", "1d", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1 note older than 1 day would be archived."


def test_retention_rejects_bad_older_than(tmp_path):
    _seed(tmp_path, _mixed_notes())
    for value in ("180", "1.5d", "0d", "banana"):
        result = _run(tmp_path, "retention", "--older-than", value, "--dry-run")
        assert result.returncode == 2, value
        assert "--older-than must be" in result.stderr
    result = _run(tmp_path, "retention", "--older-than=-5d", "--dry-run")
    assert result.returncode == 2
    assert "--older-than must be" in result.stderr


def test_retention_requires_an_action(tmp_path):
    store = _seed(tmp_path, _mixed_notes())
    before = store.read_bytes()

    result = _run(tmp_path, "retention", "--older-than", "180d")
    assert result.returncode == 2
    assert "retention needs --archive, --delete or --dry-run" in result.stderr
    assert store.read_bytes() == before


def test_retention_archive_and_delete_are_mutually_exclusive(tmp_path):
    _seed(tmp_path, _mixed_notes())
    result = _run(tmp_path, "retention", "--older-than", "180d", "--archive", "--delete")
    assert result.returncode == 2


def test_retention_missing_older_than(tmp_path):
    _seed(tmp_path, _mixed_notes())
    result = _run(tmp_path, "retention", "--archive")
    assert result.returncode == 2


def test_retention_empty_store(tmp_path):
    (tmp_path / "memory.jsonl").touch()
    result = _run(tmp_path, "retention", "--older-than", "180d", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0 notes older than 180 days would be archived."


def test_retention_encrypted_store_delete_works_archive_refused(tmp_path):
    store = _seed(tmp_path, _mixed_notes())
    store_mod.encrypt_store(store, "correct horse")
    env = {"AGENT_MEMORY_PASSPHRASE": "correct horse"}

    # The archive file is plain JSONL, so archiving must not leak notes.
    result = _run(tmp_path, "retention", "--older-than", "180d", "--archive", env=env)
    assert result.returncode == 2
    assert "cannot archive an encrypted store" in result.stderr
    assert not (tmp_path / "memory.archive.jsonl").exists()
    assert len(store_mod.load_all(store, passphrase="correct horse")) == 4

    result = _run(tmp_path, "retention", "--older-than", "180d", "--delete", "--yes", env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Deleted 2 notes older than 180 days."
    records = store_mod.load_all(store, passphrase="correct horse")
    assert [r["id"] for r in records] == ["aaaa0003", "aaaa0004"]
    assert store_mod.is_encrypted(store)
