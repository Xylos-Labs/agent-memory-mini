"""Crypto unit tests: envelope round-trips, tampering, wrong passphrase.

Most tests run PBKDF2 with a small iteration count so the suite stays
fast; one test uses the real default to prove it works end to end.
"""

import json

import pytest

from agent_memory import crypto as crypto_mod

PASS = "correct horse battery staple"
_DEFAULT_ITERATIONS = crypto_mod.PBKDF2_ITERATIONS


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    monkeypatch.setattr(crypto_mod, "PBKDF2_ITERATIONS", 1000)


def _envelope_dict(text, passphrase=PASS):
    return json.loads(crypto_mod.encrypt_text(text, passphrase))


def test_round_trip():
    assert crypto_mod.decrypt_text(crypto_mod.encrypt_text("fixed login bug", PASS), PASS) == (
        "fixed login bug"
    )


def test_round_trip_with_default_iterations(monkeypatch):
    monkeypatch.setattr(crypto_mod, "PBKDF2_ITERATIONS", _DEFAULT_ITERATIONS)
    assert crypto_mod.decrypt_text(crypto_mod.encrypt_text("fixed login bug", PASS), PASS) == (
        "fixed login bug"
    )


def test_default_iterations_are_strong():
    assert _DEFAULT_ITERATIONS >= 100_000


def test_envelope_is_not_plain_jsonl():
    secret = "s3cret-note-text-xyzzy"
    envelope = crypto_mod.encrypt_text(secret, PASS)
    parsed = json.loads(envelope)
    assert parsed["format"] == "agent-memory-encrypted-v1"
    assert parsed["kdf"] == "pbkdf2-hmac-sha256"
    assert secret not in envelope
    assert "text" not in parsed


def test_same_plaintext_encrypts_differently():
    first = crypto_mod.encrypt_text("same note", PASS)
    second = crypto_mod.encrypt_text("same note", PASS)
    assert first != second
    assert crypto_mod.decrypt_text(first, PASS) == "same note"
    assert crypto_mod.decrypt_text(second, PASS) == "same note"


def test_wrong_passphrase_raises():
    envelope = crypto_mod.encrypt_text("fixed login bug", PASS)
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(envelope, "wrong passphrase")


def test_tampered_ciphertext_raises():
    envelope = _envelope_dict("fixed login bug")
    flipped = "A" if envelope["ciphertext"][0] != "A" else "B"
    envelope["ciphertext"] = flipped + envelope["ciphertext"][1:]
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps(envelope), PASS)


def test_tampered_tag_raises():
    envelope = _envelope_dict("fixed login bug")
    flipped = "A" if envelope["tag"][0] != "A" else "B"
    envelope["tag"] = flipped + envelope["tag"][1:]
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps(envelope), PASS)


def test_tampered_salt_raises():
    envelope = _envelope_dict("fixed login bug")
    flipped = "A" if envelope["salt"][0] != "A" else "B"
    envelope["salt"] = flipped + envelope["salt"][1:]
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps(envelope), PASS)


def test_empty_passphrase_rejected():
    with pytest.raises(ValueError):
        crypto_mod.encrypt_text("note", "")
    with pytest.raises(ValueError):
        crypto_mod.decrypt_text(crypto_mod.encrypt_text("note", PASS), "")


def test_unicode_and_empty_round_trip():
    assert crypto_mod.decrypt_text(crypto_mod.encrypt_text("caf\xe9 \u2603 bug", PASS), PASS) == (
        "caf\xe9 \u2603 bug"
    )
    assert crypto_mod.decrypt_text(crypto_mod.encrypt_text("", PASS), PASS) == ""


def test_malformed_envelope_raises():
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text("not json at all", PASS)
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text('{"format": "something-else"}', PASS)
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps({"format": "agent-memory-encrypted-v1"}), PASS)


def test_is_encrypted_text():
    assert crypto_mod.is_encrypted_text(crypto_mod.encrypt_text("note", PASS))
    assert crypto_mod.is_encrypted_text(crypto_mod.encrypt_text("note", PASS) + "\n")
    assert not crypto_mod.is_encrypted_text("")
    assert not crypto_mod.is_encrypted_text('{"id": "a1b2c3d4", "text": "note"}\n')
    assert not crypto_mod.is_encrypted_text("plain text, not json")
    # Detection is by the format marker alone, even without the other fields.
    assert crypto_mod.is_encrypted_text('{"format": "agent-memory-encrypted-v1"}')


def test_damaged_envelope_short_salt_raises():
    envelope = _envelope_dict("fixed login bug")
    envelope["salt"] = crypto_mod._b64encode(b"short")
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps(envelope), PASS)


def test_damaged_envelope_zero_iterations_raises():
    envelope = _envelope_dict("fixed login bug")
    envelope["iterations"] = 0
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(json.dumps(envelope), PASS)


def test_decrypt_valid_tag_but_invalid_utf8_raises():
    import hashlib
    import hmac

    salt = b"0" * crypto_mod.SALT_BYTES
    nonce = b"1" * crypto_mod.NONCE_BYTES
    enc_key, mac_key = crypto_mod._derive_keys(PASS, salt)
    plaintext = b"\xff\xfe\xfd"
    ciphertext = crypto_mod._xor(plaintext, crypto_mod._keystream(enc_key, nonce, len(plaintext)))
    tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
    envelope = json.dumps(
        {
            "format": crypto_mod.FORMAT,
            "kdf": "pbkdf2-hmac-sha256",
            "iterations": 1000,
            "salt": crypto_mod._b64encode(salt),
            "nonce": crypto_mod._b64encode(nonce),
            "ciphertext": crypto_mod._b64encode(ciphertext),
            "tag": crypto_mod._b64encode(tag),
        }
    )
    with pytest.raises(crypto_mod.DecryptionError):
        crypto_mod.decrypt_text(envelope, PASS)
