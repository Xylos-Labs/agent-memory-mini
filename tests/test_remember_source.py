"""remember --source (#490)."""

import json
import os
import subprocess
import sys


def _run(tmp_path, *args, input_text=None):
    store = tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        cwd=".",
        input=input_text,
        env=dict(os.environ),
        check=False,
    )


def _stored(tmp_path):
    path = tmp_path / "memory.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_remember_source_is_saved_and_printed(tmp_path):
    r = _run(tmp_path, "remember", "fixed login bug", "--source", "slack #auth")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["source"] == "slack #auth"
    assert _stored(tmp_path)[0]["source"] == "slack #auth"


def test_remember_source_is_stripped(tmp_path):
    r = _run(tmp_path, "remember", "note", "--source", "  ticket-42  ")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["source"] == "ticket-42"


def test_remember_without_source_has_no_source_field(tmp_path):
    r = _run(tmp_path, "remember", "plain note")
    assert r.returncode == 0, r.stderr
    assert "source" not in json.loads(r.stdout)
    assert "source" not in _stored(tmp_path)[0]


def test_remember_empty_source_is_rejected(tmp_path):
    for value in ("", "   "):
        r = _run(tmp_path, "remember", "note", "--source", value)
        assert r.returncode == 2
        assert "--source must not be empty" in r.stderr
    assert not (tmp_path / "memory.jsonl").exists()


def test_remember_source_combines_with_tags_and_session(tmp_path):
    r = _run(
        tmp_path,
        "remember",
        "decision",
        "--source",
        "docs/adr-1.md",
        "--tags",
        "decision",
        "--session",
        "arch",
    )
    assert r.returncode == 0, r.stderr
    record = _stored(tmp_path)[0]
    assert record["source"] == "docs/adr-1.md"
    assert record["tags"] == ["decision"]
    assert record["session"] == "arch"


def test_remember_source_empty_with_stdin_does_not_write(tmp_path):
    r = _run(tmp_path, "remember", "--stdin", "--source", " ", input_text="from stdin\n")
    assert r.returncode == 2
    assert "--source must not be empty" in r.stderr
    assert not (tmp_path / "memory.jsonl").exists()
