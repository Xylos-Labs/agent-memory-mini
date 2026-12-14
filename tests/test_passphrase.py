"""Passphrase prompting: interactive getpass flows, tested in-process."""

import io
import json

import pytest

from agent_memory import __main__ as main_mod
from agent_memory import store as store_mod

PASS = "correct horse battery staple"


class _TtyStdin(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def tty_stdin(monkeypatch):
    monkeypatch.setattr("sys.stdin", _TtyStdin())


@pytest.fixture
def fast_kdf(monkeypatch):
    monkeypatch.setattr("agent_memory.crypto.PBKDF2_ITERATIONS", 1000)


def _main(tmp_path, *argv):
    return main_mod.main(["--store", str(tmp_path / "memory.jsonl"), *argv])


def _prompt(monkeypatch, *answers):
    """Answer getpass prompts from `answers`, in order."""
    given = iter(answers)
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(given))


def test_prompt_new_passphrase_matching_entries(tmp_path, monkeypatch, tty_stdin, fast_kdf):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    _prompt(monkeypatch, PASS, PASS)
    assert _main(tmp_path, "init", "--encrypt") == 0
    store = tmp_path / "memory.jsonl"
    assert store_mod.is_encrypted(store)
    assert store_mod.load_all(store, passphrase=PASS) == []


def test_prompt_new_passphrase_mismatch(tmp_path, monkeypatch, tty_stdin, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    _prompt(monkeypatch, PASS, "different passphrase")
    assert _main(tmp_path, "init", "--encrypt") == 2
    assert "do not match" in capsys.readouterr().err
    assert not (tmp_path / "memory.jsonl").exists()


def test_prompt_new_passphrase_empty(tmp_path, monkeypatch, tty_stdin, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    _prompt(monkeypatch, "", "")
    assert _main(tmp_path, "init", "--encrypt") == 2
    assert "must not be empty" in capsys.readouterr().err
    assert not (tmp_path / "memory.jsonl").exists()


def test_prompt_unlocks_with_correct_passphrase(tmp_path, monkeypatch, tty_stdin, fast_kdf, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    store = tmp_path / "memory.jsonl"
    store_mod.initialize(store, passphrase=PASS)
    store_mod.append(store, "fixed login bug", passphrase=PASS)
    _prompt(monkeypatch, PASS)
    assert _main(tmp_path, "recall", "login") == 0
    out = capsys.readouterr().out
    assert [r["text"] for r in json.loads(out)] == ["fixed login bug"]


def test_prompt_wrong_passphrase_errors(tmp_path, monkeypatch, tty_stdin, fast_kdf, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    store = tmp_path / "memory.jsonl"
    store_mod.initialize(store, passphrase=PASS)
    store_mod.append(store, "fixed login bug", passphrase=PASS)
    before = store.read_bytes()
    _prompt(monkeypatch, "wrong passphrase")
    assert _main(tmp_path, "recall", "login") == 2
    assert "wrong passphrase" in capsys.readouterr().err
    assert store.read_bytes() == before


def test_env_passphrase_skips_prompt(tmp_path, monkeypatch, tty_stdin):
    monkeypatch.setenv("AGENT_MEMORY_PASSPHRASE", PASS)

    def _fail_on_prompt(prompt):
        raise AssertionError("must not prompt")

    monkeypatch.setattr("getpass.getpass", _fail_on_prompt)
    assert _main(tmp_path, "init", "--encrypt") == 0
    assert store_mod.is_encrypted(tmp_path / "memory.jsonl")


def test_prompt_isatty_error_means_no_terminal(tmp_path, monkeypatch, capsys):
    class _BadStdin(io.StringIO):
        def isatty(self):
            raise ValueError("no tty")

    monkeypatch.setattr("sys.stdin", _BadStdin())
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    assert _main(tmp_path, "init", "--encrypt") == 2
    assert "AGENT_MEMORY_PASSPHRASE" in capsys.readouterr().err


def test_prompt_eof_means_no_terminal(tmp_path, monkeypatch, tty_stdin, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)

    def _eof(prompt):
        raise EOFError

    monkeypatch.setattr("getpass.getpass", _eof)
    assert _main(tmp_path, "init", "--encrypt") == 2
    assert "AGENT_MEMORY_PASSPHRASE" in capsys.readouterr().err


def test_prompt_empty_passphrase_for_unlock(tmp_path, monkeypatch, tty_stdin, fast_kdf, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    store = tmp_path / "memory.jsonl"
    store_mod.initialize(store, passphrase=PASS)
    _prompt(monkeypatch, "")
    assert _main(tmp_path, "recall", "login") == 2
    assert "must not be empty" in capsys.readouterr().err


def test_prompt_second_entry_cancelled(tmp_path, monkeypatch, tty_stdin, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    answers = iter([PASS])

    def _one_answer(prompt):
        try:
            return next(answers)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("getpass.getpass", _one_answer)
    assert _main(tmp_path, "init", "--encrypt") == 2
    assert "cancelled" in capsys.readouterr().err


def test_init_force_yes_encrypt_rekeys_interactively(tmp_path, monkeypatch, tty_stdin, fast_kdf):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    store = tmp_path / "memory.jsonl"
    store_mod.initialize(store, passphrase="old passphrase")
    store_mod.append(store, "fixed login bug", passphrase="old passphrase")
    new_pass = "new passphrase here"
    _prompt(monkeypatch, "old passphrase", new_pass, new_pass)
    assert _main(tmp_path, "init", "--force", "--yes", "--encrypt") == 0
    assert store_mod.is_encrypted(store)
    assert store_mod.load_all(store, passphrase=new_pass) == []
    with pytest.raises(store_mod.crypto_mod.DecryptionError):
        store_mod.load_all(store, passphrase="old passphrase")


def test_main_reports_locked_store_when_load_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    store = tmp_path / "memory.jsonl"
    store.write_text('{"id": "a1b2c3d4", "text": "note"}\n', encoding="utf-8")
    monkeypatch.setattr(store_mod, "is_encrypted", lambda path: False)

    def _locked(path, passphrase=None):
        raise store_mod.EncryptedStoreError("store is encrypted; a passphrase is required")

    monkeypatch.setattr(store_mod, "load_all", _locked)
    assert _main(tmp_path, "recall", "login") == 2
    assert "store is encrypted" in capsys.readouterr().err


NEW_PASS = "a brand new passphrase"


def _encrypted_store_with_note(tmp_path):
    store = tmp_path / "memory.jsonl"
    store_mod.initialize(store, passphrase=PASS)
    store_mod.append(store, "fixed login bug", passphrase=PASS)
    return store


def test_prompt_change_passphrase_rotates(tmp_path, monkeypatch, tty_stdin, fast_kdf, capsys):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    monkeypatch.delenv("AGENT_MEMORY_NEW_PASSPHRASE", raising=False)
    store = _encrypted_store_with_note(tmp_path)
    prompts = []
    answers = iter([PASS, NEW_PASS, NEW_PASS])

    def _answer(prompt):
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr("getpass.getpass", _answer)
    assert _main(tmp_path, "encrypt", "--change-passphrase") == 0
    assert "Passphrase changed." in capsys.readouterr().out
    assert prompts == [
        "Current passphrase: ",
        "New passphrase for the store: ",
        "Repeat the passphrase: ",
    ]
    assert [r["text"] for r in store_mod.load_all(store, passphrase=NEW_PASS)] == [
        "fixed login bug"
    ]
    with pytest.raises(store_mod.crypto_mod.DecryptionError):
        store_mod.load_all(store, passphrase=PASS)


def test_prompt_change_passphrase_wrong_current_asks_nothing_more(
    tmp_path, monkeypatch, tty_stdin, fast_kdf, capsys
):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    monkeypatch.delenv("AGENT_MEMORY_NEW_PASSPHRASE", raising=False)
    store = _encrypted_store_with_note(tmp_path)
    before = store.read_bytes()
    # Only one answer: asking for the new passphrase would exhaust it.
    _prompt(monkeypatch, "wrong passphrase")
    assert _main(tmp_path, "encrypt", "--change-passphrase") == 2
    assert "wrong passphrase" in capsys.readouterr().err
    assert store.read_bytes() == before
    assert [r["text"] for r in store_mod.load_all(store, passphrase=PASS)] == ["fixed login bug"]


def test_prompt_change_passphrase_new_mismatch_untouched(
    tmp_path, monkeypatch, tty_stdin, fast_kdf, capsys
):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    monkeypatch.delenv("AGENT_MEMORY_NEW_PASSPHRASE", raising=False)
    store = _encrypted_store_with_note(tmp_path)
    before = store.read_bytes()
    _prompt(monkeypatch, PASS, NEW_PASS, "different passphrase")
    assert _main(tmp_path, "encrypt", "--change-passphrase") == 2
    assert "do not match" in capsys.readouterr().err
    assert store.read_bytes() == before


def test_change_passphrase_env_vars_skip_prompts(tmp_path, monkeypatch, tty_stdin, fast_kdf):
    store = _encrypted_store_with_note(tmp_path)
    monkeypatch.setenv("AGENT_MEMORY_PASSPHRASE", PASS)
    monkeypatch.setenv("AGENT_MEMORY_NEW_PASSPHRASE", NEW_PASS)

    def _fail_on_prompt(prompt):
        raise AssertionError("must not prompt")

    monkeypatch.setattr("getpass.getpass", _fail_on_prompt)
    assert _main(tmp_path, "encrypt", "--change-passphrase") == 0
    assert [r["text"] for r in store_mod.load_all(store, passphrase=NEW_PASS)] == [
        "fixed login bug"
    ]


def test_change_passphrase_env_current_prompts_for_new(tmp_path, monkeypatch, tty_stdin, fast_kdf):
    store = _encrypted_store_with_note(tmp_path)
    monkeypatch.setenv("AGENT_MEMORY_PASSPHRASE", PASS)
    monkeypatch.delenv("AGENT_MEMORY_NEW_PASSPHRASE", raising=False)
    _prompt(monkeypatch, NEW_PASS, NEW_PASS)
    assert _main(tmp_path, "encrypt", "--change-passphrase") == 0
    assert [r["text"] for r in store_mod.load_all(store, passphrase=NEW_PASS)] == [
        "fixed login bug"
    ]


def test_change_passphrase_plain_store_errors_without_prompt(
    tmp_path, monkeypatch, tty_stdin, capsys
):
    monkeypatch.delenv("AGENT_MEMORY_PASSPHRASE", raising=False)
    monkeypatch.delenv("AGENT_MEMORY_NEW_PASSPHRASE", raising=False)
    store = tmp_path / "memory.jsonl"
    store_mod.append(store, "fixed login bug")
    before = store.read_bytes()

    def _fail_on_prompt(prompt):
        raise AssertionError("must not prompt")

    monkeypatch.setattr("getpass.getpass", _fail_on_prompt)
    assert _main(tmp_path, "encrypt", "--change-passphrase") == 2
    assert "not encrypted" in capsys.readouterr().err
    assert store.read_bytes() == before
