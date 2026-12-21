"""Tests for `agent-memory list --format markdown` (#294)."""

import json
import os
import subprocess
import sys


def _run(tmp_path, *args):
    store = tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        env=dict(os.environ),
        check=False,
    )


def _write_store(tmp_path, records):
    store = tmp_path / "memory.jsonl"
    store.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )
    return store


def test_list_format_markdown_outputs_valid_table(tmp_path):
    _write_store(
        tmp_path,
        [
            {
                "id": "n1",
                "timestamp": "2026-12-20T10:00:00+00:00",
                "session": "auth",
                "tags": ["bug", "login"],
                "text": "First note",
            },
            {
                "id": "n2",
                "timestamp": "2026-12-21T10:00:00+00:00",
                "session": "web",
                "tags": ["ui"],
                "text": "Second note",
            },
        ],
    )
    result = _run(tmp_path, "list", "--format", "markdown")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines == [
        "| ID | Timestamp | Session | Tags | Text |",
        "| --- | --- | --- | --- | --- |",
        "| n2 | 2026-12-21T10:00:00+00:00 | web | ui | Second note |",
        "| n1 | 2026-12-20T10:00:00+00:00 | auth | bug, login | First note |",
    ]


def test_list_format_markdown_escapes_pipes_and_newlines(tmp_path):
    _write_store(
        tmp_path,
        [
            {
                "id": "p1",
                "timestamp": "2026-12-21T12:00:00+00:00",
                "session": "ops|prod",
                "tags": ["a|b", "ci"],
                "text": "Run `a | b`\nsecond line",
            }
        ],
    )
    result = _run(tmp_path, "list", "--format", "markdown")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 3
    assert lines[2] == r"| p1 | 2026-12-21T12:00:00+00:00 | ops\|prod | a\|b, ci | Run `a \| b`<br>second line |"


def test_list_format_markdown_empty_store_outputs_header_table(tmp_path):
    result = _run(tmp_path, "list", "--format", "markdown")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "| ID | Timestamp | Session | Tags | Text |",
        "| --- | --- | --- | --- | --- |",
    ]


def test_list_format_markdown_rejects_json_flag(tmp_path):
    result = _run(tmp_path, "list", "--format", "markdown", "--json")
    assert result.returncode == 2
    assert "--json cannot be combined with --format markdown" in result.stderr
