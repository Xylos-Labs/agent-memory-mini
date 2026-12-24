import json
import os
import subprocess
import sys

from agent_memory.secrets_scan import scan_records, scan_text

FAKE_GITHUB = "ghp_" + "A" * 36
FAKE_AWS = "AKIA" + "B" * 16


def test_scan_text_kinds():
    assert scan_text(f"token is {FAKE_GITHUB}") == ["github-token"]
    assert scan_text(f"aws {FAKE_AWS}") == ["aws-access-key"]
    assert scan_text("api_key = hunter2hunter2") == ["credential-assignment"]
    assert scan_text("deploys go through staging on Fridays") == []
    assert scan_text("the password policy needs 12 characters") == []


def test_scan_records_never_returns_secret():
    records = [
        {"id": "n1", "text": f"remember {FAKE_GITHUB}"},
        {"id": "n2", "text": "ordinary note"},
    ]
    findings = scan_records(records)
    assert [(f.note_id, f.kind) for f in findings] == [("n1", "github-token")]
    assert FAKE_GITHUB not in repr(findings)


def run_cli(tmp_path, *args):
    store = tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        env=dict(os.environ),
        check=False,
    )


def test_cli_scan_secrets(tmp_path):
    store = tmp_path / "memory.jsonl"
    store.write_text(
        json.dumps({"id": "n1", "text": f"key {FAKE_GITHUB}"})
        + "\n"
        + json.dumps({"id": "n2", "text": "clean note"})
        + "\n",
        encoding="utf-8",
    )
    result = run_cli(tmp_path, "scan-secrets")
    assert result.returncode == 1
    assert "n1" in result.stdout
    assert FAKE_GITHUB not in result.stdout

    result = run_cli(tmp_path, "scan-secrets", "--json")
    assert result.returncode == 1
    assert json.loads(result.stdout) == [{"note_id": "n1", "kind": "github-token"}]

    store.write_text(json.dumps({"id": "n2", "text": "clean"}) + "\n", encoding="utf-8")
    result = run_cli(tmp_path, "scan-secrets")
    assert result.returncode == 0
    assert "No secrets found" in result.stdout
