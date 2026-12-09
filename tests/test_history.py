"""Tests for recall history logging and the `history` CLI command."""

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_memory import __main__ as main_mod
from agent_memory import history as history_mod
from agent_memory import mcp as mcp_mod
from agent_memory import store as store_mod


def _seed_store(store_path: Path) -> list[str]:
    r1 = store_mod.append(
        store_path, "login limit is 5 attempts", session="auth", tags=["security"]
    )
    r2 = store_mod.append(store_path, "database pool size is 20", session="backend", tags=["db"])
    r3 = store_mod.append(store_path, "login timeout is 30s", session="auth", tags=["bug"])
    return [r1["id"], r2["id"], r3["id"]]


# ---------------------------------------------------------------------------
# A. History storage unit tests
# ---------------------------------------------------------------------------


def test_log_recall_creates_and_appends(tmp_path: Path):
    store_path = tmp_path / "custom" / "memory.jsonl"
    history_mod.log_recall(store_path, "login limit", {"exact": False}, ["id1", "id2"])
    history_mod.log_recall(store_path, "db pool", {"session": "backend"}, [])

    hist_path = history_mod.history_path_for(store_path)
    assert hist_path == tmp_path / "custom" / "recall-history.jsonl"
    assert hist_path.exists()

    lines = hist_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2

    e1 = json.loads(lines[0])
    e2 = json.loads(lines[1])
    assert e1["query"] == "login limit"
    assert e1["returned_note_ids"] == ["id1", "id2"]
    assert e1["filters"] == {"exact": False}
    assert "T" in e1["timestamp"]

    assert e2["query"] == "db pool"
    assert e2["returned_note_ids"] == []
    assert e2["filters"] == {"session": "backend"}


def test_log_recall_unicode_and_special_chars(tmp_path: Path):
    store_path = tmp_path / "memory.jsonl"
    q = 'café "quoted" \n line2 — 🚀'
    history_mod.log_recall(store_path, q, {"regex": False}, ["abc"])
    entries, skipped = history_mod.load_history(store_path)
    assert skipped == 0
    assert len(entries) == 1
    assert entries[0]["query"] == q


# ---------------------------------------------------------------------------
# B. CLI recall logging tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra_args,query",
    [
        ([], "login"),
        (["--exact"], "login limit"),
        (["--fuzzy"], "logni"),
        (["--regex"], r"limit is \d+"),
        (["--session", "auth", "--tag", "security"], "login"),
        (["--days", "7"], "login"),
    ],
)
def test_cli_recall_modes_log_one_entry(tmp_path: Path, capsys, extra_args, query):
    store_path = tmp_path / "memory.jsonl"
    _seed_store(store_path)

    rc = main_mod.main(["--store", str(store_path), "recall", *extra_args, query])
    assert rc == 0
    out = capsys.readouterr().out
    assert json.loads(out)  # stdout remains valid JSON

    entries, skipped = history_mod.load_history(store_path)
    assert skipped == 0
    assert len(entries) == 1
    assert entries[0]["query"] == query
    assert len(entries[0]["returned_note_ids"]) >= 1


def test_cli_empty_recall_logs_empty_ids(tmp_path: Path, capsys):
    store_path = tmp_path / "memory.jsonl"
    _seed_store(store_path)

    rc = main_mod.main(["--store", str(store_path), "recall", "nonexistent_xyz"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == []

    entries, _ = history_mod.load_history(store_path)
    assert len(entries) == 1
    assert entries[0]["query"] == "nonexistent_xyz"
    assert entries[0]["returned_note_ids"] == []


def test_cli_failed_regex_recall_does_not_log(tmp_path: Path, capsys):
    store_path = tmp_path / "memory.jsonl"
    _seed_store(store_path)

    rc = main_mod.main(["--store", str(store_path), "recall", "--regex", "[unclosed"])
    assert rc == 2
    capsys.readouterr()

    assert not history_mod.history_path_for(store_path).exists()


def test_repeated_cli_recalls_are_not_deduplicated(tmp_path: Path, capsys):
    store_path = tmp_path / "memory.jsonl"
    _seed_store(store_path)

    assert main_mod.main(["--store", str(store_path), "recall", "login"]) == 0
    assert main_mod.main(["--store", str(store_path), "recall", "login"]) == 0
    capsys.readouterr()

    entries, _ = history_mod.load_history(store_path)
    assert len(entries) == 2


# ---------------------------------------------------------------------------
# C. MCP recall logging tests
# ---------------------------------------------------------------------------


def test_mcp_recall_logs_and_shares_store_with_cli(tmp_path: Path):
    store_path = tmp_path / "memory.jsonl"
    _seed_store(store_path)

    # Call MCP recall via JSON-RPC serve loop
    req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "recall",
            "arguments": {"query": "login", "session": "auth", "limit": 5},
        },
    }
    in_stream = io.StringIO(json.dumps(req) + "\n")
    out_stream = io.StringIO()
    mcp_mod.serve(store_path, stdin=in_stream, stdout=out_stream)

    resp = json.loads(out_stream.getvalue().strip())
    assert "result" in resp
    returned = json.loads(resp["result"]["content"][0]["text"])
    returned_ids = [r["id"] for r in returned]
    assert len(returned_ids) == 2

    # Also do a CLI recall on the same store
    assert main_mod.main(["--store", str(store_path), "recall", "database"]) == 0

    entries, _ = history_mod.load_history(store_path)
    assert len(entries) == 2
    queries = {e["query"] for e in entries}
    assert queries == {"login", "database"}


def test_mcp_failed_recall_does_not_log(tmp_path: Path):
    store_path = tmp_path / "memory.jsonl"
    _seed_store(store_path)

    with pytest.raises(mcp_mod.ToolError):
        mcp_mod._tool_recall(store_path, {"query": 123})

    assert not history_mod.history_path_for(store_path).exists()


# ---------------------------------------------------------------------------
# D. `history` CLI command tests
# ---------------------------------------------------------------------------


def test_history_command_empty_and_missing(tmp_path: Path, capsys):
    store_path = tmp_path / "memory.jsonl"
    rc = main_mod.main(["--store", str(store_path), "history"])
    assert rc == 0
    assert "No recall history found." in capsys.readouterr().out


def test_history_command_default_limit_20_and_newest_first(tmp_path: Path, capsys):
    store_path = tmp_path / "memory.jsonl"
    base = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    for i in range(25):
        ts = (base + timedelta(minutes=i)).isoformat()
        history_mod.log_recall(store_path, f"q-{i}", {}, [f"id-{i}"], timestamp=ts)

    rc = main_mod.main(["--store", str(store_path), "history"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Recall history (20 entries)" in out
    assert 'recall "q-24"' in out
    assert 'recall "q-5"' in out
    assert 'recall "q-4"' not in out
    assert out.index('recall "q-24"') < out.index('recall "q-23"')


def test_history_command_limit_and_days(tmp_path: Path, capsys):
    store_path = tmp_path / "memory.jsonl"
    now = datetime.now(timezone.utc)
    history_mod.log_recall(
        store_path, "old", {}, ["1"], timestamp=(now - timedelta(days=10)).isoformat()
    )
    history_mod.log_recall(
        store_path, "recent-1", {}, ["2"], timestamp=(now - timedelta(days=2)).isoformat()
    )
    history_mod.log_recall(
        store_path, "recent-2", {}, ["3"], timestamp=(now - timedelta(hours=1)).isoformat()
    )

    rc = main_mod.main(["--store", str(store_path), "history", "--days", "7", "--limit", "1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Recall history (1 entry)" in out
    assert 'recall "recent-2"' in out
    assert 'recall "recent-1"' not in out
    assert 'recall "old"' not in out


def test_history_command_malformed_lines(tmp_path: Path, capsys):
    store_path = tmp_path / "memory.jsonl"
    hist_path = history_mod.history_path_for(store_path)
    good = json.dumps(
        {
            "query": "ok",
            "timestamp": "2026-12-05T07:00:00+00:00",
            "filters": {},
            "returned_note_ids": [],
        }
    )
    hist_path.write_text(f"not json\n{good}\n", encoding="utf-8")

    rc = main_mod.main(["--store", str(store_path), "history"])
    assert rc == 0
    captured = capsys.readouterr()
    assert 'recall "ok"' in captured.out
    assert "skipped 1 malformed" in captured.err


@pytest.mark.parametrize(
    "flag,val",
    [("--limit", "0"), ("--limit", "-1"), ("--days", "0"), ("--days", "-5")],
)
def test_history_command_invalid_args(tmp_path: Path, capsys, flag, val):
    store_path = tmp_path / "memory.jsonl"
    rc = main_mod.main(["--store", str(store_path), "history", flag, val])
    assert rc == 2
    assert "error:" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# E. Failure-isolation tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("exc", [PermissionError("denied"), OSError("disk full")])
def test_logging_failure_never_fails_cli_or_mcp_recall(tmp_path: Path, capsys, exc):
    store_path = tmp_path / "memory.jsonl"
    _seed_store(store_path)

    orig_open = Path.open

    def fail_history_open(self, *args, **kwargs):
        if self.name == history_mod.HISTORY_FILENAME:
            raise exc
        return orig_open(self, *args, **kwargs)

    with patch.object(Path, "open", fail_history_open):
        rc = main_mod.main(["--store", str(store_path), "recall", "login"])
        assert rc == 0
        captured = capsys.readouterr()
        assert len(json.loads(captured.out)) == 2
        assert "warning: failed to write recall history" in captured.err

        results = mcp_mod._tool_recall(store_path, {"query": "login"})
        assert len(results) == 2
