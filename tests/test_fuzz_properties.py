"""Deterministic property/fuzz-style tests for security-sensitive paths.

No new dependency: a seeded RNG generates the cases, so a failure
reproduces exactly from the seed in this file. These pin invariants
(redaction never leaves the secret behind, tampered ciphertext never
decrypts, merges never lose a note) rather than single examples.
"""

import json
import random
import string

import pytest

from agent_memory import crypto, gitsync
from agent_memory.auth import TokenAuth, parse_tokens
from agent_memory.extract import MAX_FACTS, _clean_facts
from agent_memory.secrets_scan import redact_text, scan_records
from agent_memory.server import MAX_LIMIT, _int_param

RNG = random.Random(20261226)


def _rand_text(rng, alphabet=string.ascii_letters + string.digits + " _-.,:;!?"):
    return "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 80)))


def test_redaction_never_leaves_generated_secrets():
    rng = random.Random(1)
    for _ in range(200):
        secret = "ghp_" + "".join(
            rng.choice(string.ascii_letters + string.digits) for _ in range(36)
        )
        text = f"{_rand_text(rng)} {secret} {_rand_text(rng)}"
        cleaned, kinds = redact_text(text)
        assert secret not in cleaned
        assert "github-token" in kinds
        # Redacting twice is a fixed point.
        assert redact_text(cleaned)[0] == cleaned


def test_scan_records_never_reports_values():
    rng = random.Random(2)
    records = []
    secrets = []
    for i in range(50):
        secret = "AKIA" + "".join(
            rng.choice(string.ascii_uppercase + string.digits) for _ in range(16)
        )
        secrets.append(secret)
        records.append({"id": f"n{i}", "text": f"key {secret} here"})
    findings = scan_records(records)
    assert findings
    blob = repr(findings)
    for secret in secrets:
        assert secret not in blob


def test_crypto_roundtrip_and_tamper_always_fails():
    rng = random.Random(3)
    for _ in range(5):
        plaintext = _rand_text(rng, string.printable[:90])
        envelope = crypto.encrypt_text(plaintext, "correct horse battery staple")
        assert crypto.decrypt_text(envelope, "correct horse battery staple") == plaintext
        with pytest.raises(crypto.DecryptionError):
            crypto.decrypt_text(envelope, "wrong passphrase")
        data = json.loads(envelope)
        raw = bytearray(data["ciphertext"].encode())
        raw[0] = ord("A") if raw[0] != ord("A") else ord("B")
        data["ciphertext"] = raw.decode()
        with pytest.raises(crypto.DecryptionError):
            crypto.decrypt_text(json.dumps(data), "correct horse battery staple")


def test_crypto_rejects_absurd_iterations():
    envelope = json.loads(crypto.encrypt_text("hello", "pw"))
    envelope["iterations"] = 10**9
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_text(json.dumps(envelope), "pw")


def test_auth_roles_monotonic_and_unknown_never_allowed():
    auth = TokenAuth("admin-tok", {"read-tok": "read", "write-tok": "write"})
    rng = random.Random(4)
    for _ in range(100):
        presented = _rand_text(rng, string.ascii_letters + "-")
        if presented in ("admin-tok", "read-tok", "write-tok"):
            continue
        assert auth.role_for(f"Bearer {presented}") is None
    assert auth.allows("Bearer read-tok", "read") == "read"
    assert auth.allows("Bearer read-tok", "write") is None
    assert auth.allows("Bearer write-tok", "read") == "write"
    assert auth.allows("Bearer admin-tok", "admin") == "admin"
    assert auth.role_for("admin-tok") is None  # missing Bearer prefix


def test_parse_tokens_rejects_malformed_specs():
    rng = random.Random(5)
    for _ in range(100):
        role = _rand_text(rng, string.ascii_lowercase)
        if role in ("read", "write", "admin"):
            continue
        with pytest.raises(ValueError):
            parse_tokens(f"tok:{role}")
    assert parse_tokens("a:read, b:write") == {"a": "read", "b": "write"}
    assert parse_tokens("") == {}
    assert parse_tokens(None) == {}


def _line(note_id, text, ts="2026-12-01T00:00:00+00:00"):
    return json.dumps({"id": note_id, "text": text, "timestamp": ts})


def test_merge_store_lines_never_loses_added_notes():
    rng = random.Random(6)
    for trial in range(50):
        base_ids = [f"b{i}" for i in range(rng.randrange(0, 6))]
        local_ids = base_ids + [f"l{trial}-{i}" for i in range(rng.randrange(0, 5))]
        remote_ids = base_ids + [f"r{trial}-{i}" for i in range(rng.randrange(0, 5))]
        base = "".join(_line(i, "base") + "\n" for i in base_ids)
        local = "".join(_line(i, "local") + "\n" for i in local_ids)
        remote = "".join(_line(i, "remote") + "\n" for i in remote_ids)
        merged = gitsync.merge_store_lines(base, local, remote)
        merged_ids = {json.loads(line)["id"] for line in merged.splitlines() if line.strip()}
        assert set(local_ids) | set(remote_ids) <= merged_ids
        # Merging the result with itself changes nothing.
        assert gitsync.merge_store_lines(base, merged, merged) == merged


def test_clean_facts_caps_and_dedupes():
    rng = random.Random(7)
    raw = [
        {"text": _rand_text(rng) + " durable fact", "tags": ["x", "x", "Bad Tag!"]}
        for _ in range(80)
    ]
    raw += raw[:10]  # duplicates
    facts = _clean_facts(raw)
    assert len(facts) <= MAX_FACTS
    texts = [f["text"].lower() for f in facts]
    assert len(texts) == len(set(texts))
    for fact in facts:
        assert len(fact["tags"]) <= 5
        assert len(fact["tags"]) == len(set(fact["tags"]))


def test_server_limit_param_always_bounded():
    rng = random.Random(8)
    for _ in range(200):
        value = rng.randrange(1, 10**9)
        result = _int_param({"limit": [str(value)]}, "limit", 5)
        assert 1 <= result <= MAX_LIMIT
    for bad in ("0", "-1", "abc", "1.5", ""):
        with pytest.raises(ValueError):
            _int_param({"limit": [bad]}, "limit", 5)
