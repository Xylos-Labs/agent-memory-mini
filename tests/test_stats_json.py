"""Tests for `stats --json` (#296).

The flag shipped with the stats command (#219); these tests pin the
issue acceptance criteria directly: valid JSON, no extra prose on
stdout, and the same data as the default output.
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone


def _run(tmp_path, *args):
    store = tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        cwd=".",
        env=dict(os.environ),
        check=False,
    )


def _write_store(tmp_path, records):
    store = tmp_path / "memory.jsonl"
    store.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )


def test_stats_json_is_valid_json_with_no_extra_prose(tmp_path):
    stamp = datetime.now(timezone.utc).isoformat()
    _write_store(
        tmp_path,
        [
            {"id": "a1", "timestamp": stamp, "session": "auth", "text": "one", "tags": ["bug"]},
            {
                "id": "b2",
                "timestamp": stamp,
                "session": "web",
                "text": "two",
                "tags": ["bug", "ui"],
            },
        ],
    )
    result = _run(tmp_path, "stats", "--json")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    # Exactly one line, and it parses as JSON with nothing around it.
    assert len(result.stdout.splitlines()) == 1
    stats = json.loads(result.stdout)
    assert stats["total_notes"] == 2
    assert stats["sessions"] == 2
    assert stats["by_tag"] == {"bug": 2, "ui": 1}
    assert stats["by_session"] == {"auth": 1, "web": 1}


def test_stats_json_matches_default_output_data(tmp_path):
    stamp = datetime.now(timezone.utc).isoformat()
    _write_store(
        tmp_path,
        [{"id": "a1", "timestamp": stamp, "session": "s", "text": "one", "tags": []}],
    )
    default = _run(tmp_path, "stats")
    compact = _run(tmp_path, "stats", "--json")
    assert default.returncode == compact.returncode == 0
    assert json.loads(compact.stdout) == json.loads(default.stdout)
    assert len(default.stdout.splitlines()) > 1
    assert len(compact.stdout.splitlines()) == 1


def test_stats_json_empty_store(tmp_path):
    result = _run(tmp_path, "stats", "--json")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    stats = json.loads(result.stdout)
    assert stats["total_notes"] == 0
    assert stats["by_tag"] == {}
    assert stats["oldest"] is None
    assert stats["newest"] is None


def test_stats_json_combines_with_days_and_top(tmp_path):
    stamp = datetime.now(timezone.utc).isoformat()
    _write_store(
        tmp_path,
        [{"id": "a1", "timestamp": stamp, "session": "s", "text": "one", "tags": ["bug"]}],
    )
    result = _run(tmp_path, "stats", "--days", "7", "--top", "5", "--json")
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 1
    stats = json.loads(result.stdout)
    assert stats["days"] == 7
    assert stats["total_notes"] == 1
    assert stats["other"] == {"by_session": 0, "by_tag": 0}
