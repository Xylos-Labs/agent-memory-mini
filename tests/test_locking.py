"""Store locking: concurrent writers, timeouts, and lock cleanup."""

import json
import os
import subprocess
import sys
import threading
import time

import pytest

from agent_memory import locking as locking_mod
from agent_memory import store as store_mod

PASS = "correct horse battery staple"


@pytest.fixture
def fast_kdf(monkeypatch):
    monkeypatch.setattr("agent_memory.crypto.PBKDF2_ITERATIONS", 1000)


@pytest.fixture
def short_timeout(monkeypatch):
    monkeypatch.setattr(locking_mod, "DEFAULT_TIMEOUT_SECONDS", 0.2)


def _texts(store_path):
    return [r["text"] for r in store_mod.load_all(store_path)]


def test_lock_file_lives_next_to_store(tmp_path):
    p = tmp_path / "memory.jsonl"
    assert locking_mod.lock_path_for(p) == tmp_path / "memory.jsonl.lock"


def test_append_leaves_lock_file_but_releases_lock(tmp_path):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "first note")
    lock_path = locking_mod.lock_path_for(p)
    assert lock_path.exists()
    # A second write takes the lock again with no wait.
    store_mod.append(p, "second note")
    assert _texts(p) == ["first note", "second note"]


def test_concurrent_appends_from_threads(tmp_path):
    p = tmp_path / "memory.jsonl"
    errors = []

    def worker(n):
        try:
            store_mod.append(p, f"thread note {n}")
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(_texts(p)) == sorted(f"thread note {n}" for n in range(16))
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 16
    assert all(json.loads(line) for line in lines)


def test_concurrent_appends_from_cli_processes(tmp_path):
    # The issue example: two terminals at once, both notes land.
    store = tmp_path / "memory.jsonl"
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "agent_memory",
                "--store",
                str(store),
                "remember",
                f"process note {n}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for n in range(8)
    ]
    results = [proc.communicate(timeout=30) for proc in procs]
    assert [proc.returncode for proc in procs] == [0] * 8, results
    assert sorted(_texts(store)) == sorted(f"process note {n}" for n in range(8))
    lines = store.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 8
    assert all(json.loads(line) for line in lines)


def test_concurrent_appends_to_encrypted_store(tmp_path, fast_kdf):
    p = tmp_path / "memory.jsonl"
    store_mod.initialize(p, passphrase=PASS)
    errors = []

    def worker(n):
        try:
            store_mod.append(p, f"encrypted note {n}", passphrase=PASS)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(r["text"] for r in store_mod.load_all(p, passphrase=PASS)) == [
        f"encrypted note {n}" for n in range(6)
    ]


def test_concurrent_delete_and_append(tmp_path):
    p = tmp_path / "memory.jsonl"
    victim = store_mod.append(p, "to be deleted")
    errors = []

    def deleter():
        try:
            store_mod.delete(p, victim["id"])
        except Exception as exc:
            errors.append(exc)

    def appender(n):
        try:
            store_mod.append(p, f"kept note {n}")
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=deleter)]
    threads += [threading.Thread(target=appender, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(_texts(p)) == [f"kept note {n}" for n in range(4)]


def test_append_while_locked_raises_and_does_not_hang(tmp_path, short_timeout):
    p = tmp_path / "memory.jsonl"
    store_mod.append(p, "before")
    started = time.monotonic()
    with (
        locking_mod.acquire(p),
        pytest.raises(locking_mod.StoreLockedError, match="locked by another process"),
    ):
        store_mod.append(p, "blocked note")
    assert time.monotonic() - started < 5
    assert _texts(p) == ["before"]


def test_delete_and_write_all_while_locked_raise(tmp_path, short_timeout):
    p = tmp_path / "memory.jsonl"
    record = store_mod.append(p, "only note")
    with locking_mod.acquire(p):
        with pytest.raises(locking_mod.StoreLockedError):
            store_mod.delete(p, record["id"])
        with pytest.raises(locking_mod.StoreLockedError):
            store_mod.write_all(p, [])
    assert _texts(p) == ["only note"]


def test_cli_remember_on_locked_store_exits_2(tmp_path):
    store = tmp_path / "memory.jsonl"
    store_mod.append(store, "before")
    env = dict(os.environ, AGENT_MEMORY_LOCK_TIMEOUT="0.2")
    with locking_mod.acquire(store):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "agent_memory",
                "--store",
                str(store),
                "remember",
                "blocked note",
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
            check=False,
        )
    assert result.returncode == 2
    assert "locked by another process" in result.stderr
    assert _texts(store) == ["before"]


def test_lock_timeout_env_var_parsed(monkeypatch):
    monkeypatch.setenv("AGENT_MEMORY_LOCK_TIMEOUT", "0.25")
    assert locking_mod._timeout_seconds(None) == 0.25
    monkeypatch.setenv("AGENT_MEMORY_LOCK_TIMEOUT", "not a number")
    assert locking_mod._timeout_seconds(None) == locking_mod.DEFAULT_TIMEOUT_SECONDS
    assert locking_mod._timeout_seconds(1.5) == 1.5


def test_concurrent_write_all_keeps_file_valid_jsonl(tmp_path):
    p = tmp_path / "memory.jsonl"
    errors = []

    # Two writers rewriting the whole file at once: the file must stay
    # parseable, with no half-written line, even though the last writer
    # wins on content.
    def rewrite(n):
        try:
            records = [{"id": f"{n:08d}", "text": f"rewrite {n}", "tags": []}]
            store_mod.write_all(p, records)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=rewrite, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["text"].startswith("rewrite ")


# --- O_EXCL fallback lock (used where neither fcntl nor msvcrt exists) ---


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="pid liveness via os.kill(pid, 0) is POSIX-only; on Windows 0 is CTRL_C_EVENT",
)
def test_fallback_lock_reclaims_lock_of_dead_process(tmp_path):
    lock_path = tmp_path / "memory.jsonl.lock"
    lock_path.write_text("999999", encoding="utf-8")
    assert locking_mod._lock_is_stale(lock_path) is True


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="pid liveness via os.kill(pid, 0) is POSIX-only; on Windows 0 is CTRL_C_EVENT",
)
def test_fallback_lock_keeps_lock_of_live_process(tmp_path):
    lock_path = tmp_path / "memory.jsonl.lock"
    lock_path.write_text(str(os.getpid()), encoding="utf-8")
    assert locking_mod._lock_is_stale(lock_path) is False


def test_fallback_lock_stale_only_when_old_and_unrecorded(tmp_path):
    lock_path = tmp_path / "memory.jsonl.lock"
    lock_path.write_text("", encoding="utf-8")
    assert locking_mod._lock_is_stale(lock_path) is False
    old = time.time() - 120
    os.utime(lock_path, (old, old))
    assert locking_mod._lock_is_stale(lock_path) is True


def test_fallback_acquire_and_release(tmp_path):
    store = tmp_path / "memory.jsonl"
    lock_path = locking_mod.lock_path_for(store)
    deadline = time.monotonic() + 5
    with locking_mod._acquire_excl(lock_path, store, deadline, 5.0):
        assert lock_path.exists()
        assert lock_path.read_text(encoding="utf-8") == str(os.getpid())
    assert not lock_path.exists()
