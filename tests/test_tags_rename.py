"""Tests for `tags rename`: bulk tag cleanup across every note (#220)."""

import json
import os
import subprocess
import sys
import threading

import pytest

from agent_memory import locking as locking_mod
from agent_memory import store as store_mod
from agent_memory.__main__ import build_parser, generate_completion

PASS = "correct horse battery staple"


def _run(tmp_path, *args, extra_env=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_MEMORY_")}
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(tmp_path / "memory.jsonl"), *args],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )


def _seed(tmp_path):
    notes = [
        {
            "id": "aaa00001",
            "timestamp": "2026-01-01T09:00:00+00:00",
            "session": "work",
            "text": "first login note",
            "tags": [" Logins ", "AUTH", "logins"],
            "extra": "kept",
        },
        {
            "id": "bbb00002",
            "timestamp": "2026-01-02T09:00:00+00:00",
            "session": "home",
            "text": "second login note",
            "tags": ["login", "logins"],
        },
        {
            "id": "ccc00003",
            "timestamp": "2026-01-03T09:00:00+00:00",
            "session": "work",
            "text": "already login",
            "tags": ["login"],
        },
        {
            "id": "ddd00004",
            "timestamp": "2026-01-04T09:00:00+00:00",
            "session": "home",
            "text": "untagged note",
            "tags": [],
        },
    ]
    store_file = tmp_path / "memory.jsonl"
    store_file.write_text("".join(json.dumps(n) + "\n" for n in notes), encoding="utf-8")
    return store_file


def _tags_by_id(store_file, passphrase=None):
    return {r["id"]: r["tags"] for r in store_mod.load_all(store_file, passphrase=passphrase)}


def test_cli_tags_rename_rewrites_every_note_and_merges(tmp_path):
    store_file = _seed(tmp_path)
    # A config file session narrows listing, but a rename covers every note.
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"session": "work"}), encoding="utf-8")

    result = _run(
        tmp_path,
        "tags",
        "rename",
        "logins",
        "login",
        extra_env={"AGENT_MEMORY_CONFIG": str(config)},
    )

    assert result.returncode == 0, result.stderr
    assert "Renamed tag 'logins' to 'login' on 2 notes." in result.stdout
    assert _tags_by_id(store_file) == {
        "aaa00001": ["auth", "login"],
        # Renaming into an existing tag merges and deduplicates.
        "bbb00002": ["login"],
        "ccc00003": ["login"],
        "ddd00004": [],
    }
    records = {r["id"]: r for r in store_mod.load_all(store_file)}
    assert records["aaa00001"]["extra"] == "kept"
    assert records["aaa00001"]["session"] == "work"
    assert records["bbb00002"]["session"] == "home"


def test_cli_tags_rename_single_note_wording(tmp_path):
    _seed(tmp_path)

    result = _run(tmp_path, "tags", "rename", "auth", "login")

    assert result.returncode == 0, result.stderr
    assert "Renamed tag 'auth' to 'login' on 1 note." in result.stdout


def test_cli_tags_rename_normalizes_old_and_new_names(tmp_path):
    store_file = _seed(tmp_path)

    result = _run(tmp_path, "tags", "rename", " LOGINS ", " Login ")

    assert result.returncode == 0, result.stderr
    assert "Renamed tag 'logins' to 'login' on 2 notes." in result.stdout
    assert _tags_by_id(store_file)["aaa00001"] == ["auth", "login"]


def test_cli_tags_rename_dry_run_previews_without_changes(tmp_path):
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    result = _run(tmp_path, "tags", "rename", "logins", "login", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert "Would rename tag 'logins' to 'login' on 2 notes." in result.stdout
    assert store_file.read_bytes() == before


def test_cli_tags_rename_missing_tag_exits_0_and_changes_nothing(tmp_path):
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    result = _run(tmp_path, "tags", "rename", "missing", "login")
    dry = _run(tmp_path, "tags", "rename", "missing", "login", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert "No notes tagged 'missing'; nothing renamed." in result.stdout
    assert dry.returncode == 0, dry.stderr
    assert "No notes tagged 'missing'; nothing renamed." in dry.stdout
    assert store_file.read_bytes() == before


def test_cli_tags_rename_same_tag_is_a_no_op(tmp_path):
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    result = _run(tmp_path, "tags", "rename", "login", "LOGIN")
    missing = _run(tmp_path, "tags", "rename", "missing", "Missing")

    assert result.returncode == 0, result.stderr
    assert "Tag 'login' is already named 'login'; no notes changed." in result.stdout
    assert missing.returncode == 0, missing.stderr
    assert "No notes tagged 'missing'; nothing renamed." in missing.stdout
    assert store_file.read_bytes() == before


@pytest.mark.parametrize("args", [("  ", "login"), ("logins", "  ")])
def test_cli_tags_rename_empty_name_fails(tmp_path, args):
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    result = _run(tmp_path, "tags", "rename", *args)

    assert result.returncode == 2
    assert "tag names must not be empty" in result.stderr
    assert store_file.read_bytes() == before


def test_cli_tags_listing_still_works_and_rename_rejects_listing_flags(tmp_path):
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    listed = _run(tmp_path, "tags", "--session", "work", "--sort", "name")
    assert listed.returncode == 0, listed.stderr
    assert json.loads(listed.stdout) == {"auth": 1, "login": 1, "logins": 1}

    rejected = _run(tmp_path, "tags", "--session", "work", "rename", "logins", "login")
    assert rejected.returncode == 2
    assert "only apply to listing tags" in rejected.stderr
    rejected_json = _run(tmp_path, "tags", "--json", "rename", "logins", "login")
    assert rejected_json.returncode == 2
    assert "only apply to listing tags" in rejected_json.stderr
    rejected_limit = _run(tmp_path, "tags", "--limit", "1", "rename", "logins", "login")
    assert rejected_limit.returncode == 2
    assert "only apply to listing tags" in rejected_limit.stderr
    rejected_prefix = _run(tmp_path, "tags", "--prefix", "log", "rename", "logins", "login")
    assert rejected_prefix.returncode == 2
    assert "only apply to listing tags" in rejected_prefix.stderr
    assert store_file.read_bytes() == before


def test_store_rename_tag_counts_and_dry_run(tmp_path):
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    assert store_mod.rename_tag(store_file, "logins", "login", dry_run=True) == 2
    assert store_file.read_bytes() == before
    assert store_mod.rename_tag(store_file, "logins", "login") == 2
    assert store_mod.rename_tag(store_file, "logins", "login") == 0
    assert store_mod.rename_tag(store_file, "login", "login") == 0
    with pytest.raises(ValueError, match="must not be empty"):
        store_mod.rename_tag(store_file, "logins", " ")


def test_store_rename_tag_missing_store(tmp_path):
    assert store_mod.rename_tag(tmp_path / "missing.jsonl", "logins", "login") == 0


def test_cli_tags_rename_encrypted_store(tmp_path, monkeypatch):
    monkeypatch.setattr("agent_memory.crypto.PBKDF2_ITERATIONS", 1000)
    store_file = tmp_path / "memory.jsonl"
    store_mod.initialize(store_file, passphrase=PASS)
    store_mod.append(store_file, "login note", tags=["logins"], passphrase=PASS)
    store_mod.append(store_file, "other note", tags=["login", "logins"], passphrase=PASS)

    result = _run(
        tmp_path,
        "tags",
        "rename",
        "logins",
        "login",
        extra_env={"AGENT_MEMORY_PASSPHRASE": PASS},
    )

    assert result.returncode == 0, result.stderr
    assert "Renamed tag 'logins' to 'login' on 2 notes." in result.stdout
    assert store_mod.is_encrypted(store_file)
    assert [r["tags"] for r in store_mod.load_all(store_file, passphrase=PASS)] == [
        ["login"],
        ["login"],
    ]


def test_cli_tags_rename_encrypted_store_needs_right_passphrase(tmp_path, monkeypatch):
    monkeypatch.setattr("agent_memory.crypto.PBKDF2_ITERATIONS", 1000)
    store_file = tmp_path / "memory.jsonl"
    store_mod.initialize(store_file, passphrase=PASS)
    store_mod.append(store_file, "login note", tags=["logins"], passphrase=PASS)
    before = store_file.read_bytes()

    no_pass = _run(tmp_path, "tags", "rename", "logins", "login")
    assert no_pass.returncode == 2
    assert "store is encrypted" in no_pass.stderr

    wrong = _run(
        tmp_path,
        "tags",
        "rename",
        "logins",
        "login",
        extra_env={"AGENT_MEMORY_PASSPHRASE": "wrong passphrase"},
    )
    assert wrong.returncode == 2
    assert "wrong passphrase" in wrong.stderr
    assert store_file.read_bytes() == before


def test_store_rename_tag_while_locked_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(locking_mod, "DEFAULT_TIMEOUT_SECONDS", 0.2)
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    with (
        locking_mod.acquire(store_file),
        pytest.raises(locking_mod.StoreLockedError, match="locked by another process"),
    ):
        store_mod.rename_tag(store_file, "logins", "login")
    assert store_file.read_bytes() == before


def test_cli_tags_rename_on_locked_store_exits_2(tmp_path):
    store_file = _seed(tmp_path)
    before = store_file.read_bytes()

    with locking_mod.acquire(store_file):
        result = _run(
            tmp_path,
            "tags",
            "rename",
            "logins",
            "login",
            extra_env={"AGENT_MEMORY_LOCK_TIMEOUT": "0.2"},
        )

    assert result.returncode == 2
    assert "locked by another process" in result.stderr
    assert store_file.read_bytes() == before


def test_store_rename_tag_concurrent_appends_are_not_lost(tmp_path):
    store_file = _seed(tmp_path)
    errors = []

    def rename():
        try:
            store_mod.rename_tag(store_file, "logins", "login")
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    def append(n):
        try:
            store_mod.append(store_file, f"concurrent note {n}", tags=["misc"])
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=rename)]
    threads += [threading.Thread(target=append, args=(n,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    records = store_mod.load_all(store_file)
    assert len(records) == 10
    assert _tags_by_id(store_file)["aaa00001"] == ["auth", "login"]
    assert _tags_by_id(store_file)["bbb00002"] == ["login"]


def test_fish_completion_includes_tags_rename():
    script = generate_completion(build_parser(), "fish")
    assert "__agent_memory_using tags' -a rename" in script
    assert "__agent_memory_using tags rename' -l dry-run" in script


def test_cli_tags_rename_missing_store_is_clear_message_and_creates_nothing(tmp_path):
    result = _run(tmp_path, "tags", "rename", "old", "new")
    assert result.returncode == 0, result.stderr
    assert "No notes tagged 'old'; nothing renamed." in result.stdout
    assert not (tmp_path / "memory.jsonl").exists()


def test_cli_tags_help_mentions_rename_command(tmp_path):
    result = _run(tmp_path, "tags", "--help")
    assert result.returncode == 0, result.stderr
    assert "rename" in result.stdout
    assert "Rename a tag on every note" in result.stdout
    rename_help = _run(tmp_path, "tags", "rename", "--help")
    assert rename_help.returncode == 0, rename_help.stderr
    assert "old_tag" in rename_help.stdout
    assert "new_tag" in rename_help.stdout
