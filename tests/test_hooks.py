"""Tests for the Claude Code session hooks (`agent-memory hooks ...`)."""

import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent_memory
from agent_memory import search as search_mod
from agent_memory.handoff import render_handoff
from agent_memory.hooks import (
    install_snippet,
    render_session_start,
    select_session_notes,
    session_end_handoff,
)


def _note(record_id, text, age_days=0, session="current", tags=None):
    stamp = (datetime.now(timezone.utc) - timedelta(days=age_days)).isoformat()
    return {
        "id": record_id,
        "timestamp": stamp,
        "recorded_at": stamp,
        "session": session,
        "text": text,
        "tags": tags or [],
    }


def _run(tmp_path, *args, store=True):
    env = dict(os.environ)
    for name in ("AGENT_MEMORY_STORE", "AGENT_MEMORY_CONFIG", "AGENT_MEMORY_PASSPHRASE"):
        env.pop(name, None)
    env["HOME"] = str(tmp_path)
    # The subprocess runs in tmp_path, so a relative PYTHONPATH would not
    # find the package; point it at the package parent directory instead.
    package_parent = str(Path(agent_memory.__file__).resolve().parent.parent)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (package_parent, env.get("PYTHONPATH", "")) if part
    )
    command = [sys.executable, "-m", "agent_memory"]
    if store:
        command += ["--store", str(tmp_path / "memory.jsonl")]
    return subprocess.run(
        [*command, *args],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )


def _remember(tmp_path, text, session="current", tags=None):
    args = ["remember", text, "--session", session]
    if tags:
        args += ["--tags", tags]
    result = _run(tmp_path, *args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# --- session-start selection and rendering (unit) ---


def test_select_session_notes_filters_by_session():
    records = [
        _note("aaaa0001", "login bug fixed"),
        _note("aaaa0002", "login page copy", session="other"),
    ]
    notes = select_session_notes(records, session="current")
    assert [n["id"] for n in notes] == ["aaaa0001"]


def test_select_session_notes_without_session_uses_whole_store():
    records = [_note("aaaa0001", "one"), _note("aaaa0002", "two", session="other")]
    notes = select_session_notes(records)
    assert [n["id"] for n in notes] == ["aaaa0002", "aaaa0001"]


def test_select_session_notes_ranks_like_recall():
    records = [
        _note("aaaa0001", "login", age_days=60),
        _note("aaaa0002", "login rate limit", age_days=60),
        _note("aaaa0003", "unrelated note"),
        _note("aaaa0004", "login rate limit", session="other"),
    ]
    notes = select_session_notes(records, session="current", query="login rate")
    expected = search_mod.recall(
        [r for r in records if r["session"] == "current"], "login rate", limit=10
    )
    assert [n["id"] for n in notes] == [n["id"] for n in expected]
    assert notes[0]["id"] == "aaaa0002"


def test_select_session_notes_no_query_is_newest_first_and_limited():
    records = [_note(f"aaaa000{i}", f"note {i}") for i in range(5)]
    notes = select_session_notes(records, session="current", limit=2)
    assert [n["id"] for n in notes] == ["aaaa0004", "aaaa0003"]


def test_render_session_start_empty_store():
    text = render_session_start([], session="current")
    assert text.startswith("# Agent memory\n")
    assert "No notes recorded for session `current` yet." in text
    assert "No notes recorded yet." in render_session_start([])
    assert 'No notes matching "login" recorded yet.' in render_session_start([], query="login")


def test_render_session_start_lists_notes_on_one_line_each():
    notes = [_note("aaaa0001", "fixed login\nbug", tags=["auth", "bug"])]
    text = render_session_start(notes, session="current")
    assert "Most relevant notes for session `current`, best match first:" in text
    assert "fixed login bug (tags: auth, bug) [id aaaa0001]" in text


def test_render_session_start_shows_session_when_unfiltered():
    text = render_session_start([_note("aaaa0001", "hello", session="auth")])
    assert "[session auth, id aaaa0001]" in text


# --- session-end handoff (unit) ---


def test_session_end_handoff_matches_export_handoff_format():
    records = [
        _note("aaaa0001", "use sqlite for the prototype", tags=["decision"]),
        _note("aaaa0002", "other session note", session="other"),
    ]
    brief = session_end_handoff(records, session="current", days=7)
    assert brief == render_handoff([records[0]], days=7)
    assert "use sqlite for the prototype" in brief
    assert "other session note" not in brief


def test_session_end_handoff_empty_store_is_clear_brief():
    brief = session_end_handoff([], session="current")
    assert brief.startswith("# Agent handoff\n")
    assert "No notes recorded in the last 7 days." in brief


# --- install snippet (unit) ---


def test_install_snippet_is_valid_claude_code_hooks_json():
    snippet = install_snippet()
    assert json.loads(json.dumps(snippet)) == snippet
    start = snippet["hooks"]["SessionStart"][0]["hooks"][0]
    end = snippet["hooks"]["SessionEnd"][0]["hooks"][0]
    assert start == {
        "type": "command",
        "command": "agent-memory hooks session-start --session current",
    }
    assert end == {
        "type": "command",
        "command": "agent-memory hooks session-end --session current",
    }


def test_install_snippet_embeds_session_and_store():
    snippet = install_snippet(session="my session", store="/tmp/my store.jsonl")
    start = snippet["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert start == (
        "agent-memory --store '/tmp/my store.jsonl' hooks session-start --session 'my session'"
    )


# --- CLI (subprocess, as a hook would run it) ---


def test_cli_hooks_session_start_empty_store_exits_zero(tmp_path):
    result = _run(tmp_path, "hooks", "session-start", "--session", "current")
    assert result.returncode == 0, result.stderr
    assert "No notes recorded for session `current` yet." in result.stdout


def test_cli_hooks_session_start_prints_session_notes_only(tmp_path):
    _remember(tmp_path, "fixed login bug", tags="bug,auth")
    _remember(tmp_path, "other session note", session="other")
    result = _run(tmp_path, "hooks", "session-start", "--session", "current")
    assert result.returncode == 0, result.stderr
    assert "fixed login bug (tags: auth, bug)" in result.stdout
    assert "other session note" not in result.stdout


def test_cli_hooks_session_start_query_ranks_like_recall(tmp_path):
    _remember(tmp_path, "login")
    _remember(tmp_path, "unrelated note")
    _remember(tmp_path, "login rate limit")
    result = _run(tmp_path, "hooks", "session-start", "login rate", "--session", "current")
    assert result.returncode == 0, result.stderr
    note_lines = [line for line in result.stdout.splitlines() if line.startswith("- ")]
    assert "login rate limit" in note_lines[0]
    assert ": login [" in note_lines[1]
    assert "unrelated note" not in result.stdout


def test_cli_hooks_session_start_json_and_limit(tmp_path):
    _remember(tmp_path, "first note")
    _remember(tmp_path, "second note")
    result = _run(
        tmp_path, "hooks", "session-start", "--session", "current", "--limit", "1", "--json"
    )
    assert result.returncode == 0, result.stderr
    notes = json.loads(result.stdout)
    assert [n["text"] for n in notes] == ["second note"]


def test_cli_hooks_session_start_rejects_bad_limit(tmp_path):
    result = _run(tmp_path, "hooks", "session-start", "--limit", "0")
    assert result.returncode == 2
    assert "--limit must be a positive integer" in result.stderr


def test_cli_hooks_session_end_matches_export_handoff(tmp_path):
    _remember(tmp_path, "use sqlite for the prototype", tags="decision")
    _remember(tmp_path, "other session note", session="other")
    hook = _run(tmp_path, "hooks", "session-end", "--session", "current")
    export = _run(tmp_path, "export", "--format", "handoff", "--session", "current")
    assert hook.returncode == 0, hook.stderr
    assert export.returncode == 0, export.stderr
    assert hook.stdout == export.stdout
    assert "other session note" not in hook.stdout


def test_cli_hooks_session_end_empty_store_exits_zero(tmp_path):
    result = _run(tmp_path, "hooks", "session-end", "--session", "current")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("# Agent handoff\n")
    assert "No notes recorded in the last 7 days." in result.stdout


def test_cli_hooks_session_end_days_window_and_validation(tmp_path):
    _remember(tmp_path, "recent note")
    result = _run(tmp_path, "hooks", "session-end", "--session", "current", "--days", "30")
    assert result.returncode == 0, result.stderr
    assert "Covers the last 30 days" in result.stdout
    bad = _run(tmp_path, "hooks", "session-end", "--days", "0")
    assert bad.returncode == 2
    assert "--days must be a positive integer" in bad.stderr


def test_cli_hooks_install_prints_valid_json_snippet(tmp_path):
    result = _run(tmp_path, "hooks", "install", store=False)
    assert result.returncode == 0, result.stderr
    snippet = json.loads(result.stdout)
    assert snippet == install_snippet()


def test_cli_hooks_install_custom_session_and_store(tmp_path):
    result = _run(
        tmp_path,
        "hooks",
        "install",
        "--session",
        "auth",
        "--store",
        "/tmp/auth.jsonl",
        store=False,
    )
    assert result.returncode == 0, result.stderr
    snippet = json.loads(result.stdout)
    command = snippet["hooks"]["SessionEnd"][0]["hooks"][0]["command"]
    assert command == "agent-memory --store /tmp/auth.jsonl hooks session-end --session auth"


def test_cli_hooks_install_embeds_global_store_flag(tmp_path):
    result = _run(tmp_path, "hooks", "install")
    assert result.returncode == 0, result.stderr
    snippet = json.loads(result.stdout)
    command = snippet["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    # shlex.quote wraps Windows paths (backslashes) in single quotes, so
    # compare against the quoted form the command actually embeds.
    assert f"--store {shlex.quote(str(tmp_path / 'memory.jsonl'))}" in command


def test_cli_hooks_install_rejects_empty_session(tmp_path):
    result = _run(tmp_path, "hooks", "install", "--session", "  ", store=False)
    assert result.returncode == 2
    assert "--session must not be empty" in result.stderr


def test_cli_hooks_needs_a_subcommand(tmp_path):
    result = _run(tmp_path, "hooks", store=False)
    assert result.returncode == 2
