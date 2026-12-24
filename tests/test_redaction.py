import json
import os
import subprocess
import sys

from agent_memory import store as store_mod
from agent_memory.secrets_scan import redact_text

FAKE_GITHUB = "ghp_" + "A" * 36
FAKE_AWS = "AKIA" + "B" * 16


def test_redact_known_tokens():
    cleaned, kinds = redact_text(f"github {FAKE_GITHUB} aws {FAKE_AWS}")
    assert FAKE_GITHUB not in cleaned
    assert FAKE_AWS not in cleaned
    assert cleaned.count("[REDACTED]") == 2
    assert kinds == ["aws-access-key", "github-token"]


def test_redact_assignment_keeps_name():
    cleaned, kinds = redact_text('api_key = "hunter2hunter2" and password: correcthorse')
    assert cleaned == 'api_key = "[REDACTED]" and password: [REDACTED]'
    assert kinds == ["credential-assignment"]


def test_redact_env_style_names():
    cleaned, _ = redact_text("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY")
    assert "wJalr" not in cleaned
    assert cleaned.startswith("AWS_SECRET_ACCESS_KEY=[REDACTED]")


def test_redact_bearer_and_url_credentials():
    cleaned, kinds = redact_text(
        "Authorization: Bearer abcdef1234567890xyz db postgres://user:s3cretpass@host/db"
    )
    assert "abcdef1234567890xyz" not in cleaned
    assert "s3cretpass" not in cleaned
    assert "postgres://user:[REDACTED]@host/db" in cleaned
    assert kinds == ["bearer-token", "url-credentials"]


def test_redact_private_key_block():
    text = "key:\n-----BEGIN PRIVATE KEY-----\nabc123\n-----END PRIVATE KEY-----\ndone"
    cleaned, kinds = redact_text(text)
    assert "abc123" not in cleaned
    assert kinds == ["private-key"]


def test_redact_high_entropy_token():
    token = "aB3dF6hJ9kL2mN5pQ8rS1tV4wX7yZ0cE"
    cleaned, kinds = redact_text(f"session value {token} end")
    assert token not in cleaned
    assert kinds == ["high-entropy-token"]


def test_ordinary_text_untouched():
    text = "the password policy needs 12 characters, deploy on Fridays"
    assert redact_text(text) == (text, [])
    sha = "5f463f2abc123def4567890abc123def4567890a"
    assert redact_text(f"commit {sha} merged") == (f"commit {sha} merged", [])


def test_store_append_redacts_before_save(tmp_path):
    store = tmp_path / "memory.jsonl"
    record = store_mod.append(store, f"deploy key {FAKE_GITHUB} for staging")
    assert FAKE_GITHUB not in record["text"]
    assert record["redacted_secrets"] == ["github-token"]
    assert FAKE_GITHUB not in store.read_text(encoding="utf-8")


def test_store_append_many_redacts(tmp_path):
    store = tmp_path / "memory.jsonl"
    records = store_mod.append_many(store, [{"text": "api_key = hunter2hunter2"}])
    assert records[0]["text"] == "api_key = [REDACTED]"


def test_store_update_redacts(tmp_path):
    store = tmp_path / "memory.jsonl"
    record = store_mod.append(store, "clean note")
    updated = store_mod.update(store, record["id"], text=f"now {FAKE_AWS}")
    assert FAKE_AWS not in updated["text"]
    assert updated["redacted_secrets"] == ["aws-access-key"]
    updated = store_mod.update(store, record["id"], text="clean again")
    assert "redacted_secrets" not in updated


def test_redaction_opt_out(tmp_path, monkeypatch):
    store = tmp_path / "memory.jsonl"
    record = store_mod.append(store, f"key {FAKE_GITHUB}", redact_secrets=False)
    assert FAKE_GITHUB in record["text"]
    monkeypatch.setenv("AGENT_MEMORY_REDACT_SECRETS", "0")
    record = store_mod.append(store, f"key {FAKE_GITHUB}")
    assert FAKE_GITHUB in record["text"]


def test_cli_remember_redacts(tmp_path):
    store = tmp_path / "memory.jsonl"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "agent_memory",
            "--store",
            str(store),
            "remember",
            f"token {FAKE_GITHUB}",
        ],
        capture_output=True,
        text=True,
        env=dict(os.environ),
        check=False,
    )
    assert result.returncode == 0
    assert FAKE_GITHUB not in result.stdout
    assert FAKE_GITHUB not in store.read_text(encoding="utf-8")
    assert json.loads(result.stdout)["redacted_secrets"] == ["github-token"]
