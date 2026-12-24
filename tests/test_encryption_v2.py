import base64
import json

import pytest

from agent_memory import crypto as crypto_mod

PASS = "correct horse battery staple"


def test_default_envelope_stays_v1(monkeypatch):
    monkeypatch.delenv(crypto_mod.ENCRYPTION_ENV, raising=False)
    envelope = json.loads(crypto_mod.encrypt_text("note", PASS))
    assert envelope["format"] == crypto_mod.FORMAT


def test_absurd_iterations_refused_fast(monkeypatch):
    monkeypatch.delenv(crypto_mod.ENCRYPTION_ENV, raising=False)
    envelope = json.loads(crypto_mod.encrypt_text("note", PASS))
    envelope["iterations"] = crypto_mod.MAX_PBKDF2_ITERATIONS + 1
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps(envelope), PASS)


def test_aesgcm_round_trip(monkeypatch):
    pytest.importorskip("cryptography")
    monkeypatch.setenv(crypto_mod.ENCRYPTION_ENV, "aesgcm")
    sealed = crypto_mod.encrypt_text("fixed login bug", PASS)
    envelope = json.loads(sealed)
    assert envelope["format"] == crypto_mod.FORMAT_V2
    assert envelope["cipher"] == "aes-256-gcm"
    assert crypto_mod.is_encrypted_text(sealed)
    # Decryption reads v2 even when the env var is gone again.
    monkeypatch.delenv(crypto_mod.ENCRYPTION_ENV)
    assert crypto_mod.decrypt_text(sealed, PASS) == "fixed login bug"
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(sealed, "wrong passphrase")


def test_aesgcm_tamper_detected(monkeypatch):
    pytest.importorskip("cryptography")
    monkeypatch.setenv(crypto_mod.ENCRYPTION_ENV, "aesgcm")
    envelope = json.loads(crypto_mod.encrypt_text("note", PASS))
    raw = bytearray(base64.b64decode(envelope["ciphertext"]))
    raw[0] ^= 1
    envelope["ciphertext"] = base64.b64encode(bytes(raw)).decode()
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps(envelope), PASS)
