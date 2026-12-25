import json
from datetime import datetime, timezone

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


def test_append_normalizes_duplicate_and_empty_tags(tmp_path):
    p = tmp_path / "memory.jsonl"
    r = store_mod.append(p, "fixed login bug", tags=["Bug", "bug", " AUTH ", "", "  "])
    assert r["tags"] == ["auth", "bug"]


def test_normalize_tags():
    assert store_mod.normalize_tags(["Bug", " bug ", "BUG", "", "  ", "auth"]) == [
        "auth",
        "bug",
    ]
    assert store_mod.normalize_tags(None) == []
    assert store_mod.normalize_tags([]) == []


def test_load_all_normalizes_legacy_tags(tmp_path):
    p = tmp_path / "memory.jsonl"
    legacy = {
        "id": "a1b2c3d4",
        "timestamp": "2026-11-29T11:30:00+00:00",
        "recorded_at": "2026-11-29T11:30:00+00:00",
        "session": "default",
        "text": "old login bug",
        "tags": ["Bug", " bug ", "AUTH", "", "auth"],
    }
    p.write_text(json.dumps(legacy) + "\n", encoding="utf-8")
    assert store_mod.load_all(p)[0]["tags"] == ["auth", "bug"]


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


def test_delete_by_session(tmp_path):
    p = tmp_path / "m.jsonl"
    store_mod.append(p, "one", session="old")
    store_mod.append(p, "two", session="old")
    store_mod.append(p, "three", session="current")
    assert store_mod.delete_by_session(p, "old") == 2
    assert [r["text"] for r in store_mod.load_all(p)] == ["three"]
    assert store_mod.delete_by_session(p, "old") == 0
    assert [r["text"] for r in store_mod.load_all(p)] == ["three"]


def test_update_by_prefix(tmp_path):
    p = tmp_path / "m.jsonl"
    r1 = store_mod.append(p, "one", tags=["old"])
    store_mod.append(p, "two")
    updated = store_mod.update(p, r1["id"][:4], text="  one edited  ", tags=["New", " auth "])
    assert updated is not None
    assert updated["id"] == r1["id"]
    assert updated["timestamp"] == r1["timestamp"]
    assert updated["text"] == "one edited"
    assert updated["tags"] == ["auth", "new"]
    assert [r["text"] for r in store_mod.load_all(p)] == ["one edited", "two"]


def test_update_text_only_keeps_tags(tmp_path):
    p = tmp_path / "m.jsonl"
    r1 = store_mod.append(p, "one", tags=["bug"])
    updated = store_mod.update(p, r1["id"], text="one changed")
    assert updated is not None
    assert updated["tags"] == ["bug"]
    assert updated["timestamp"] == r1["timestamp"]


def test_update_unknown_id_returns_none(tmp_path):
    p = tmp_path / "m.jsonl"
    store_mod.append(p, "one")
    assert store_mod.update(p, "deadbeef", text="nope") is None


def test_update_empty_text_raises(tmp_path):
    p = tmp_path / "m.jsonl"
    r1 = store_mod.append(p, "one")
    with pytest.raises(ValueError):
        store_mod.update(p, r1["id"], text="   ")
    assert store_mod.load_all(p) == [r1]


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


# --- Encryption -----------------------------------------------------------

PASS = "correct horse battery staple"


@pytest.fixture
def fast_kdf(monkeypatch):
    monkeypatch.setattr("agent_memory.crypto.PBKDF2_ITERATIONS", 1000)


def test_encrypted_append_and_load(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    assert store_mod.is_encrypted(p)
    assert store_mod.load_all(p, passphrase=PASS) == []
    r1 = store_mod.append(p, "fixed login bug", tags=["bug"], passphrase=PASS)
    r2 = store_mod.append(p, "second note", passphrase=PASS)
    assert store_mod.load_all(p, passphrase=PASS) == [r1, r2]
    raw = p.read_text(encoding="utf-8")
    assert "fixed login bug" not in raw
    assert "second note" not in raw
    assert "agent-memory-encrypted-v1" in raw


def test_load_encrypted_without_passphrase_raises(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    store_mod.append(p, "fixed login bug", passphrase=PASS)
    with pytest.raises(store_mod.EncryptedStoreError):
        store_mod.load_all(p)


def test_load_encrypted_wrong_passphrase_leaves_file_unchanged(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    store_mod.append(p, "fixed login bug", passphrase=PASS)
    before = p.read_bytes()
    with pytest.raises(store_mod.crypto_mod.DecryptionError):
        store_mod.load_all(p, passphrase="wrong passphrase")
    assert p.read_bytes() == before


def test_append_to_encrypted_without_passphrase_raises(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    with pytest.raises(store_mod.EncryptedStoreError):
        store_mod.append(p, "fixed login bug")


def test_write_all_without_passphrase_refuses_encrypted_store(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    store_mod.append(p, "fixed login bug", passphrase=PASS)
    before = p.read_bytes()
    with pytest.raises(store_mod.EncryptedStoreError):
        store_mod.write_all(p, [])
    assert p.read_bytes() == before


def test_find_and_delete_on_encrypted_store(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    r1 = store_mod.append(p, "one", passphrase=PASS)
    store_mod.append(p, "two", passphrase=PASS)
    assert store_mod.find(p, r1["id"], passphrase=PASS) == r1
    with pytest.raises(store_mod.EncryptedStoreError):
        store_mod.find(p, r1["id"])
    assert store_mod.delete(p, r1["id"], passphrase=PASS) is True
    assert store_mod.is_encrypted(p)
    assert [r["text"] for r in store_mod.load_all(p, passphrase=PASS)] == ["two"]


def test_encrypt_and_decrypt_store_round_trip(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "fixed login bug")
    store_mod.append(p, "second note")
    store_mod.encrypt_store(p, PASS)
    assert store_mod.is_encrypted(p)
    assert "fixed login bug" not in p.read_text(encoding="utf-8")
    assert [r["text"] for r in store_mod.load_all(p, passphrase=PASS)] == [
        "fixed login bug",
        "second note",
    ]
    store_mod.decrypt_store(p, PASS)
    assert not store_mod.is_encrypted(p)
    assert [r["text"] for r in store_mod.load_all(p)] == ["fixed login bug", "second note"]


def test_encrypt_store_twice_and_decrypt_plain_raise(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "fixed login bug")
    with pytest.raises(ValueError, match="not encrypted"):
        store_mod.decrypt_store(p, PASS)
    store_mod.encrypt_store(p, PASS)
    with pytest.raises(ValueError, match="already encrypted"):
        store_mod.encrypt_store(p, PASS)


def test_decrypt_store_wrong_passphrase_leaves_file_unchanged(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "fixed login bug")
    store_mod.encrypt_store(p, PASS)
    before = p.read_bytes()
    with pytest.raises(store_mod.crypto_mod.DecryptionError):
        store_mod.decrypt_store(p, "wrong passphrase")
    assert p.read_bytes() == before
    assert store_mod.is_encrypted(p)


def test_change_passphrase_rotates_and_preserves_records(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "fixed login bug", tags=["bug"])
    store_mod.append(p, "second note")
    store_mod.encrypt_store(p, PASS)
    before = p.read_bytes()
    store_mod.change_passphrase(p, PASS, "a brand new passphrase")
    assert store_mod.is_encrypted(p)
    assert p.read_bytes() != before
    assert "fixed login bug" not in p.read_text(encoding="utf-8")
    assert [r["text"] for r in store_mod.load_all(p, passphrase="a brand new passphrase")] == [
        "fixed login bug",
        "second note",
    ]
    with pytest.raises(store_mod.crypto_mod.DecryptionError):
        store_mod.load_all(p, passphrase=PASS)


def test_change_passphrase_wrong_current_leaves_file_unchanged(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "fixed login bug")
    store_mod.encrypt_store(p, PASS)
    before = p.read_bytes()
    with pytest.raises(store_mod.crypto_mod.DecryptionError):
        store_mod.change_passphrase(p, "wrong passphrase", "a brand new passphrase")
    assert p.read_bytes() == before
    assert [r["text"] for r in store_mod.load_all(p, passphrase=PASS)] == ["fixed login bug"]


def test_change_passphrase_plain_store_and_empty_new_raise(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "fixed login bug")
    before = p.read_bytes()
    with pytest.raises(ValueError, match="not encrypted"):
        store_mod.change_passphrase(p, PASS, "a brand new passphrase")
    assert p.read_bytes() == before
    store_mod.encrypt_store(p, PASS)
    before = p.read_bytes()
    with pytest.raises(ValueError, match="must not be empty"):
        store_mod.change_passphrase(p, PASS, "")
    assert p.read_bytes() == before


def test_encrypt_missing_file_creates_encrypted_empty_store(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.encrypt_store(p, PASS)
    assert store_mod.is_encrypted(p)
    assert store_mod.load_all(p, passphrase=PASS) == []


def test_initialize_plain_file_is_unchanged(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "fixed login bug")
    store_mod.initialize(p, passphrase=PASS)
    assert not store_mod.is_encrypted(p)
    assert [r["text"] for r in store_mod.load_all(p)] == ["fixed login bug"]


def test_initialize_empty_file_with_passphrase_encrypts_it(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    p.touch()
    store_mod.initialize(p, passphrase=PASS)
    assert store_mod.is_encrypted(p)
    assert store_mod.load_all(p, passphrase=PASS) == []


def test_backup_copies_store_with_utc_timestamp(tmp_path):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "keep this note", tags=["backup"])
    fixed_now = datetime(2026, 11, 29, 11, 30, 0, tzinfo=timezone.utc)
    dest = store_mod.backup(p, now=fixed_now)
    assert dest == tmp_path / "backup-2026-11-29T113000.jsonl"
    assert dest.read_bytes() == p.read_bytes()


def test_backup_missing_store_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        store_mod.backup(tmp_path / "missing.jsonl")


def test_validate_store_reports_valid_and_bad_lines(tmp_path):
    p = tmp_path / "m.jsonl"
    assert store_mod.validate_store(p) == (0, 0, [])

    p.write_text(
        '{"id": "a1b2c3d4", "text": "good note"}\n'
        "\n"
        "{bad json\n"
        "[1, 2, 3]\n"
        '{"id": "e5f6a7b8"}\n'
        '{"text": "no id"}\n'
        "{}\n",
        encoding="utf-8",
    )
    checked, valid, errors = store_mod.validate_store(p)
    assert checked == 6
    assert valid == 1
    assert errors == [
        (3, "not valid JSON"),
        (4, "not a JSON object"),
        (5, "missing text"),
        (6, "missing id"),
        (7, "missing id, missing text"),
    ]


def test_doctor_report_tracks_ids_for_checks_across_lines(tmp_path):
    p = tmp_path / "memory.jsonl"
    p.write_text(
        '{"id":"first","text":"same note"}\n\n'
        '{"id":"second","text":"same note"}\n'
        '{"id":"incomplete"}\n{"text":"no id"}\n',
        encoding="utf-8",
    )
    note_ids = {}
    store_mod.doctor_report(p, note_ids=note_ids)
    assert note_ids == {1: "first", 3: "second", 4: "incomplete"}


def test_doctor_report_warns_on_future_dated_and_empty_notes(tmp_path):
    # Explicit `now`, so the fixtures never go stale as time passes.
    now = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    p = tmp_path / "m.jsonl"
    records = [
        # Clean: past dates, real text.
        {
            "id": "aaaa0001",
            "text": "clean note",
            "timestamp": "2026-11-29T11:30:00+00:00",
            "recorded_at": "2026-11-29T11:30:00+00:00",
        },
        # Exactly now is not future-dated.
        {
            "id": "aaaa0002",
            "text": "boundary note",
            "timestamp": "2026-12-01T00:00:00+00:00",
            "recorded_at": "2026-12-01T00:00:00+00:00",
        },
        # A bad --date: only `timestamp` is in the future.
        {
            "id": "aaaa0003",
            "text": "future note",
            "timestamp": "2026-12-05T09:00:00+00:00",
            "recorded_at": "2026-11-30T09:00:00+00:00",
        },
        # Clock skew: both fields future and equal, so one warning.
        {
            "id": "aaaa0004",
            "text": "skewed note",
            "timestamp": "2026-12-06T09:00:00+00:00",
            "recorded_at": "2026-12-06T09:00:00+00:00",
        },
        # Both fields future but different: one warning per field.
        {
            "id": "aaaa0005",
            "text": "twice future note",
            "timestamp": "2026-12-07T09:00:00+00:00",
            "recorded_at": "2026-12-08T09:00:00+00:00",
        },
        # A naive future timestamp is read as UTC.
        {"id": "aaaa0006", "text": "naive note", "timestamp": "2026-12-09T09:00:00"},
        {"id": "aaaa0007", "text": ""},
        {"id": "aaaa0008", "text": "   "},
        # Future-dated and empty: both warnings.
        {"id": "aaaa0009", "text": " ", "timestamp": "2026-12-10T09:00:00+00:00"},
        # Missing text is still an error, not a warning.
        {"id": "aaaa0010"},
    ]
    p.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    checked, valid, errors, warnings = store_mod.doctor_report(p, now=now)

    assert checked == 10
    assert valid == 9
    assert errors == [(10, "missing text")]
    assert warnings == [
        (3, "note aaaa0003 is future-dated (timestamp 2026-12-05T09:00:00+00:00)"),
        (4, "note aaaa0004 is future-dated (timestamp 2026-12-06T09:00:00+00:00)"),
        (5, "note aaaa0005 is future-dated (timestamp 2026-12-07T09:00:00+00:00)"),
        (5, "note aaaa0005 is future-dated (recorded_at 2026-12-08T09:00:00+00:00)"),
        (6, "note aaaa0006 is future-dated (timestamp 2026-12-09T09:00:00)"),
        (7, "note aaaa0007 has empty text"),
        (8, "note aaaa0008 has empty text"),
        (9, "note aaaa0009 is future-dated (timestamp 2026-12-10T09:00:00+00:00)"),
        (9, "note aaaa0009 has empty text"),
    ]
    # validate_store keeps its old shape; warned notes count as valid.
    assert store_mod.validate_store(p) == (10, 9, [(10, "missing text")])


def test_doctor_report_clean_and_missing_store_have_no_warnings(tmp_path):
    now = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    p = tmp_path / "m.jsonl"
    assert store_mod.doctor_report(p, now=now) == (0, 0, [], [])

    p.write_text(
        '{"id": "a1b2c3d4", "text": "good note", "timestamp": "2026-11-29T11:30:00+00:00"}\n',
        encoding="utf-8",
    )
    assert store_mod.doctor_report(p, now=now) == (1, 1, [], [])


def test_backup_never_overwrites_an_existing_backup(tmp_path):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "keep this note")
    fixed_now = datetime(2026, 11, 29, 11, 30, 0, tzinfo=timezone.utc)
    first = store_mod.backup(p, now=fixed_now)
    first_content = first.read_bytes()
    store_mod.append(p, "another note")

    second = store_mod.backup(p, now=fixed_now)

    assert second == tmp_path / "backup-2026-11-29T113000-1.jsonl"
    assert first.read_bytes() == first_content
    assert second.read_bytes() == p.read_bytes()


def test_restore_backup_replaces_store_and_backs_up_current_first(tmp_path):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "old note")
    backup = store_mod.backup(p)
    backup_content = backup.read_bytes()
    store_mod.append(p, "newer note")
    current_content = p.read_bytes()
    fixed_now = datetime(2026, 12, 5, 12, 45, 0, tzinfo=timezone.utc)

    count, safety = store_mod.restore_backup(p, backup, now=fixed_now)

    assert count == 1
    assert safety == tmp_path / "backup-2026-12-05T124500.jsonl"
    assert safety.read_bytes() == current_content
    assert p.read_bytes() == backup_content
    assert [r["text"] for r in store_mod.load_all(p)] == ["old note"]


def test_restore_backup_to_missing_store_creates_it_without_safety_backup(tmp_path):
    source = tmp_path / "source.jsonl"
    store_mod.append(source, "old note")
    backup = store_mod.backup(source)
    target = tmp_path / "other" / "memory.jsonl"

    count, safety = store_mod.restore_backup(target, backup)

    assert count == 1
    assert safety is None
    assert target.read_bytes() == backup.read_bytes()
    assert list(target.parent.glob("backup-*.jsonl")) == []


def test_restore_backup_refuses_corrupt_file_and_changes_nothing(tmp_path):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "keep this note")
    current_content = p.read_bytes()
    corrupt = tmp_path / "backup-corrupt.jsonl"
    corrupt.write_text('{"id": "a1b2c3d4", "text": "good"}\nnot json\n', encoding="utf-8")

    with pytest.raises(ValueError, match="backup file is corrupt.*line 2: not valid JSON"):
        store_mod.restore_backup(p, corrupt)

    assert p.read_bytes() == current_content
    assert list(tmp_path.glob("backup-*.jsonl")) == [corrupt]


def test_restore_backup_with_empty_text_note_is_not_corrupt(tmp_path):
    # An empty-text note is a doctor warning, not corruption, so a
    # backup holding one still restores instead of being stranded.
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "keep this note")
    backup = tmp_path / "backup-empty.jsonl"
    backup.write_text('{"id": "a1b2c3d4", "text": ""}\n', encoding="utf-8")

    count, safety = store_mod.restore_backup(p, backup)

    assert count == 1
    assert safety is not None
    assert [r["text"] for r in store_mod.load_all(p)] == [""]


def test_restore_backup_missing_file_raises(tmp_path):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "keep this note")
    current_content = p.read_bytes()

    with pytest.raises(FileNotFoundError):
        store_mod.restore_backup(p, tmp_path / "missing.jsonl")

    assert p.read_bytes() == current_content


def test_restore_encrypted_backup_needs_its_passphrase(tmp_path, fast_kdf):
    from agent_memory import crypto as crypto_mod

    source = tmp_path / "source.jsonl"
    store_mod.initialize(source, passphrase=PASS)
    store_mod.append(source, "secret old note", passphrase=PASS)
    backup = store_mod.backup(source)
    target = tmp_path / "memory.jsonl"
    store_mod.append(target, "plain current note")
    current_content = target.read_bytes()

    with pytest.raises(store_mod.EncryptedStoreError):
        store_mod.restore_backup(target, backup)
    with pytest.raises(crypto_mod.DecryptionError):
        store_mod.restore_backup(target, backup, passphrase="wrong passphrase")
    assert target.read_bytes() == current_content

    count, safety = store_mod.restore_backup(target, backup, passphrase=PASS)

    assert count == 1
    assert safety is not None
    assert safety.read_bytes() == current_content
    assert store_mod.is_encrypted(target)
    assert [r["text"] for r in store_mod.load_all(target, passphrase=PASS)] == ["secret old note"]


def test_restore_plain_backup_onto_encrypted_store_is_refused(tmp_path, fast_kdf):
    source = tmp_path / "source.jsonl"
    store_mod.append(source, "plain old note")
    backup = store_mod.backup(source)
    target = tmp_path / "memory.jsonl"
    store_mod.initialize(target, passphrase=PASS)
    store_mod.append(target, "secret current note", passphrase=PASS)
    current_content = target.read_bytes()

    with pytest.raises(ValueError, match="refusing to replace it with plain text"):
        store_mod.restore_backup(target, backup, passphrase=PASS)

    assert target.read_bytes() == current_content


def test_restore_retries_replace_when_destination_is_momentarily_locked(tmp_path, monkeypatch):
    # On Windows, os.replace onto a file another process momentarily
    # holds open (indexer/antivirus) raises PermissionError; the
    # restore must retry briefly instead of failing.
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "old note")
    backup = store_mod.backup(p)
    backup_content = backup.read_bytes()
    store_mod.append(p, "newer note")

    real_replace = store_mod.os.replace
    attempts = []

    def flaky_replace(src, dst):
        attempts.append((src, dst))
        if len(attempts) < 3:
            raise PermissionError("destination is in use")
        return real_replace(src, dst)

    monkeypatch.setattr(store_mod.os, "replace", flaky_replace)

    count, safety = store_mod.restore_backup(p, backup)

    assert count == 1
    assert len(attempts) == 3
    assert safety is not None
    assert p.read_bytes() == backup_content


# --- doctor --fix ---------------------------------------------------------

FIX_NOW = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)


def _record(record_id, text, timestamp="2026-11-29T11:30:00+00:00"):
    record = {"id": record_id, "text": text}
    if timestamp is not None:
        record["timestamp"] = timestamp
        record["recorded_at"] = timestamp
    return record


def _write_records(p, records, trailing_newline=True):
    text = "".join(json.dumps(r) + "\n" for r in records)
    if not trailing_newline:
        text = text[:-1]
    p.write_text(text, encoding="utf-8", newline="\n")
    return text


def test_fix_store_missing_trailing_newline(tmp_path):
    p = tmp_path / "m.jsonl"
    before = _write_records(
        p, [_record("a1b2c3d4", "one"), _record("e5f6a7b8", "two")], trailing_newline=False
    )
    fixes, remaining, backup_path = store_mod.fix_store(p, now=FIX_NOW)
    assert fixes == ["missing trailing newline"]
    assert remaining == []
    assert backup_path == tmp_path / "backup-2026-12-01T000000.jsonl"
    assert backup_path.read_text(encoding="utf-8") == before
    assert p.read_text(encoding="utf-8") == before + "\n"
    assert [r["text"] for r in store_mod.load_all(p)] == ["one", "two"]


def test_fix_store_duplicate_ids_reassign_rest(tmp_path):
    p = tmp_path / "m.jsonl"
    before = _write_records(
        p, [_record("a1b2c3d4", "one"), _record("a1b2c3d4", "two"), _record("a1b2c3d4", "three")]
    )
    fixes, remaining, backup_path = store_mod.fix_store(p, now=FIX_NOW)
    assert remaining == []
    assert backup_path is not None
    assert backup_path.read_bytes() == before.encode("utf-8")
    records = store_mod.load_all(p)
    assert records[0]["id"] == "a1b2c3d4"
    assert len({r["id"] for r in records}) == 3
    assert all(len(r["id"]) == 8 for r in records)
    assert [r["text"] for r in records] == ["one", "two", "three"]
    assert len(fixes) == 2
    assert fixes[0].startswith("duplicate id a1b2c3d4 on line 2 ")
    assert records[1]["id"] in fixes[0]
    assert records[2]["id"] in fixes[1]


def test_fix_store_new_id_avoids_collisions(tmp_path, monkeypatch):
    p = tmp_path / "m.jsonl"
    _write_records(p, [_record("a1b2c3d4", "one"), _record("a1b2c3d4", "two")])
    ids = iter(["a1b2c3d4", "ffffffff"])
    monkeypatch.setattr(store_mod, "_new_id", lambda: next(ids))
    store_mod.fix_store(p, now=FIX_NOW)
    assert [r["id"] for r in store_mod.load_all(p)] == ["a1b2c3d4", "ffffffff"]


def test_fix_store_unparseable_timestamp_prev_plus_one_second(tmp_path):
    p = tmp_path / "m.jsonl"
    _write_records(
        p,
        [
            _record("a1b2c3d4", "one", "2026-11-29T11:30:00+00:00"),
            _record("e5f6a7b8", "two", "not a date"),
            _record("c9d8e7f6", "three", "2026-11-29T11:30:10+00:00"),
        ],
    )
    fixes, remaining, _ = store_mod.fix_store(p, now=FIX_NOW)
    assert remaining == []
    assert len(fixes) == 2
    assert all("unparseable" in fix for fix in fixes)
    records = store_mod.load_all(p)
    assert records[1]["timestamp"] == "2026-11-29T11:30:01+00:00"
    assert records[1]["recorded_at"] == "2026-11-29T11:30:01+00:00"


def test_fix_store_unparseable_timestamp_midpoint_when_next_is_close(tmp_path):
    p = tmp_path / "m.jsonl"
    _write_records(
        p,
        [
            _record("a1b2c3d4", "one", "2026-11-29T11:30:00+00:00"),
            _record("e5f6a7b8", "two", "junk"),
            _record("c9d8e7f6", "three", "2026-11-29T11:30:01+00:00"),
        ],
    )
    store_mod.fix_store(p, now=FIX_NOW)
    fixed = store_mod.load_all(p)[1]["timestamp"]
    assert store_mod._parse_timestamp(fixed) == datetime(
        2026, 11, 29, 11, 30, 0, 500000, tzinfo=timezone.utc
    )


def test_fix_store_unparseable_timestamp_next_minus_one_second(tmp_path):
    p = tmp_path / "m.jsonl"
    _write_records(
        p,
        [
            _record("a1b2c3d4", "one", "junk"),
            _record("e5f6a7b8", "two", "2026-11-29T11:30:10+00:00"),
        ],
    )
    store_mod.fix_store(p, now=FIX_NOW)
    assert store_mod.load_all(p)[0]["timestamp"] == "2026-11-29T11:30:09+00:00"


def test_fix_store_unparseable_timestamp_no_neighbours_use_now(tmp_path):
    p = tmp_path / "m.jsonl"
    _write_records(p, [_record("a1b2c3d4", "one", "junk"), _record("e5f6a7b8", "two", "also junk")])
    store_mod.fix_store(p, now=FIX_NOW)
    records = store_mod.load_all(p)
    assert records[0]["timestamp"] == "2026-12-01T00:00:01+00:00"
    assert records[1]["timestamp"] == "2026-12-01T00:00:02+00:00"


def test_fix_store_unparseable_recorded_at_only(tmp_path):
    p = tmp_path / "m.jsonl"
    record = _record("a1b2c3d4", "one", "2026-11-29T11:30:00+00:00")
    record["recorded_at"] = "junk"
    _write_records(p, [record, _record("e5f6a7b8", "two", "2026-11-29T11:30:10+00:00")])
    fixes, _, _ = store_mod.fix_store(p, now=FIX_NOW)
    assert len(fixes) == 1
    assert "unparseable recorded_at" in fixes[0]
    loaded = store_mod.load_all(p)[0]
    assert loaded["timestamp"] == "2026-11-29T11:30:00+00:00"
    assert loaded["recorded_at"] == "2026-11-29T11:30:01+00:00"


def test_fix_store_missing_timestamp_key_left_alone(tmp_path):
    p = tmp_path / "m.jsonl"
    before = _write_records(p, [_record("a1b2c3d4", "one", timestamp=None)])
    fixes, remaining, backup_path = store_mod.fix_store(p, now=FIX_NOW)
    assert fixes == []
    assert remaining == []
    assert backup_path is None
    assert p.read_text(encoding="utf-8") == before


def test_fix_store_unfixable_lines_preserved_and_no_backup(tmp_path):
    p = tmp_path / "m.jsonl"
    before = '{"id": "a1b2c3d4", "text": "good note"}\n\n{bad json\n[1, 2, 3]\n{"id": "e5f6a7b8"}\n'
    p.write_text(before, encoding="utf-8")
    fixes, remaining, backup_path = store_mod.fix_store(p, now=FIX_NOW)
    assert fixes == []
    assert remaining == [
        (3, "not valid JSON"),
        (4, "not a JSON object"),
        (5, "missing text"),
    ]
    assert backup_path is None
    assert list(tmp_path.glob("backup-*.jsonl")) == []
    assert p.read_text(encoding="utf-8") == before


def test_fix_store_blank_lines_and_untouched_lines_preserved(tmp_path):
    p = tmp_path / "m.jsonl"
    spaced = '{"id":  "a1b2c3d4",   "text": "spaced out"}\n'
    before = spaced + "\n" + '{"id": "a1b2c3d4", "text": "dup", "timestamp": "junk"}\n'
    p.write_text(before, encoding="utf-8")
    store_mod.fix_store(p, now=FIX_NOW)
    lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
    assert lines[0] == spaced
    assert lines[1] == "\n"
    fixed = json.loads(lines[2])
    assert fixed["text"] == "dup"
    assert fixed["id"] != "a1b2c3d4"
    assert fixed["timestamp"] == "2026-12-01T00:00:01+00:00"


def test_fix_store_missing_store(tmp_path):
    p = tmp_path / "missing.jsonl"
    assert store_mod.fix_store(p, now=FIX_NOW) == ([], [], None)
    assert not p.exists()


def test_fix_store_clean_store_touches_nothing(tmp_path):
    p = tmp_path / "m.jsonl"
    before = _write_records(p, [_record("a1b2c3d4", "one"), _record("e5f6a7b8", "two")])
    fixes, remaining, backup_path = store_mod.fix_store(p, now=FIX_NOW)
    assert fixes == []
    assert remaining == []
    assert backup_path is None
    assert list(tmp_path.glob("backup-*.jsonl")) == []
    assert p.read_text(encoding="utf-8") == before


def test_fix_store_leaves_future_dated_and_empty_notes_unchanged(tmp_path):
    # Warnings are not fixable safely: --fix must not re-date, delete,
    # or report them as remaining errors.
    p = tmp_path / "m.jsonl"
    before = _write_records(
        p,
        [
            _record("a1b2c3d4", "future note", "2026-12-05T09:00:00+00:00"),
            _record("e5f6a7b8", ""),
            _record("c9d8e7f6", "   "),
        ],
    )
    fixes, remaining, backup_path = store_mod.fix_store(p, now=FIX_NOW)
    assert fixes == []
    assert remaining == []
    assert backup_path is None
    assert list(tmp_path.glob("backup-*.jsonl")) == []
    assert p.read_text(encoding="utf-8") == before


def test_fix_store_encrypted_refuses(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    store_mod.append(p, "secret note", passphrase=PASS)
    before = p.read_bytes()
    with pytest.raises(store_mod.EncryptedStoreError):
        store_mod.fix_store(p, now=FIX_NOW)
    assert p.read_bytes() == before
    assert list(tmp_path.glob("backup-*.jsonl")) == []
