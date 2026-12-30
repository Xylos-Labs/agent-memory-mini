"""summary --smart: extractive TF-IDF centrality ranking (#283)."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from agent_memory.summary import render_smart_markdown, smart_summary

NOW = datetime.now(timezone.utc).isoformat()


def _note(note_id, text, session="default", tags=None, timestamp=NOW):
    return {
        "id": note_id,
        "text": text,
        "session": session,
        "tags": tags or [],
        "timestamp": timestamp,
    }


def _run(tmp_path, *args):
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(tmp_path / "memory.jsonl"), *args],
        capture_output=True,
        text=True,
        cwd=".",
        env=dict(os.environ),
        check=False,
    )


def _remember(tmp_path, text, *extra):
    result = _run(tmp_path, "remember", text, *extra)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_smart_summary_ranks_representative_notes_first():
    records = [
        _note("a1", "login bug in the auth session handling"),
        _note("a2", "auth session login token expired bug"),
        _note("a3", "login session cookie auth fix"),
        _note("z9", "quarterly picnic sandwich ordering spreadsheet"),
    ]
    result = smart_summary(records, limit=4)
    assert result["total"] == 4
    assert result["notes"][-1]["id"] == "z9"
    assert result["notes"][0]["score"] > result["notes"][-1]["score"]


def test_smart_summary_is_deterministic_and_limit_caps_notes():
    records = [_note(f"n{i}", f"shared topic words note {i}") for i in range(6)]
    first = smart_summary(records, limit=2)
    second = smart_summary(list(records), limit=2)
    assert first == second
    assert len(first["notes"]) == 2
    assert first["limit"] == 2


def test_smart_summary_empty_store():
    assert smart_summary([]) == {"smart": True, "total": 0, "limit": 5, "notes": []}
    assert "- none" in render_smart_markdown(smart_summary([]))


def test_cli_summary_smart_filters_by_session_tag_and_days(tmp_path):
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    keep = _remember(tmp_path, "login auth session bug", "--session", "auth", "--tags", "bug")
    _remember(tmp_path, "login auth session token", "--session", "auth", "--tags", "bug")
    _remember(tmp_path, "picnic sandwich ordering", "--session", "social", "--tags", "food")
    _remember(
        tmp_path,
        "login auth session old",
        "--session",
        "auth",
        "--tags",
        "bug",
        "--date",
        old,
    )
    result = _run(
        tmp_path, "summary", "--smart", "--session", "auth", "--tag", "bug", "--days", "7"
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["smart"] is True
    assert payload["total"] == 2
    assert keep["id"] in {note["id"] for note in payload["notes"]}
    assert all("score" in note for note in payload["notes"])


def test_cli_summary_smart_limit_and_empty_store(tmp_path):
    empty = _run(tmp_path, "summary", "--smart")
    assert empty.returncode == 0, empty.stderr
    assert json.loads(empty.stdout)["notes"] == []
    for i in range(3):
        _remember(tmp_path, f"shared topic note {i}")
    result = _run(tmp_path, "summary", "--smart", "--limit", "2")
    assert result.returncode == 0, result.stderr
    assert len(json.loads(result.stdout)["notes"]) == 2


def test_cli_summary_plain_output_unchanged_and_smart_flags_rejected(tmp_path):
    _remember(tmp_path, "login bug")
    plain = _run(tmp_path, "summary")
    assert plain.returncode == 0, plain.stderr
    payload = json.loads(plain.stdout)
    assert "smart" not in payload
    assert payload["total"] == 1
    rejected = _run(tmp_path, "summary", "--limit", "2")
    assert rejected.returncode == 2
    assert "--smart" in rejected.stderr
    tagged = _run(tmp_path, "summary", "--tag", "bug")
    assert tagged.returncode == 0, tagged.stderr
    assert json.loads(tagged.stdout)["total"] == 0
    bad_limit = _run(tmp_path, "summary", "--smart", "--limit", "0")
    assert bad_limit.returncode == 2
    assert "--limit" in bad_limit.stderr


def test_cli_summary_smart_markdown(tmp_path):
    _remember(tmp_path, "login auth session bug", "--tags", "bug")
    result = _run(tmp_path, "summary", "--smart", "--format", "markdown")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("# Smart summary\n")
    assert "login auth session bug [bug] (score " in result.stdout
