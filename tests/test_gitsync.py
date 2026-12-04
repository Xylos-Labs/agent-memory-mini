"""Git-backed sync tests: init --git, per-write commits, sync, conflicts.

Most tests drive the CLI as a subprocess against a local bare remote,
exactly as a user syncing between two machines would. Unit tests cover
the three-way union merge of store lines.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_memory import gitsync as gitsync_mod


def _run(tmp_path, *args, store_path=None, cwd=None, env=None):
    run_env = dict(os.environ)
    run_env.pop("AGENT_MEMORY_STORE", None)
    if env:
        run_env.update(env)
    cmd = [sys.executable, "-m", "agent_memory"]
    if store_path is not None:
        cmd += ["--store", str(store_path)]
    cmd += list(args)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(cwd or tmp_path),
        env=run_env,
        check=False,
    )


def _git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def _git_commit(repo, message):
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-qm",
        message,
    )


def _notes(store_path):
    return [
        json.loads(line)["text"]
        for line in Path(store_path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _commit_count(repo):
    return int(_git(repo, "rev-list", "--count", "HEAD").stdout.strip())


def _rmtree(path):
    """Remove a tree, clearing read-only flags first.

    Git marks pack files read-only, so a plain shutil.rmtree fails with
    PermissionError on Windows.
    """

    def _onerror(func, p, _exc_info):
        os.chmod(p, 0o700)
        func(p)

    shutil.rmtree(path, onerror=_onerror)


def _bare_remote(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
    return remote


def _remember(tmp_path, text, store_path=None):
    result = _run(tmp_path, "remember", text, store_path=store_path)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# --- merge_store_lines unit tests ---


def _line(note_id, text):
    return json.dumps({"id": note_id, "text": text})


def test_merge_union_of_appends_from_both_sides():
    base = _line("a1", "base") + "\n"
    local = base + _line("b2", "from local") + "\n"
    remote = base + _line("c3", "from remote") + "\n"
    merged = gitsync_mod.merge_store_lines(base, local, remote)
    assert [json.loads(line)["id"] for line in merged.splitlines()] == ["a1", "b2", "c3"]


def test_merge_respects_a_deletion_on_one_side():
    base = _line("a1", "keep") + "\n" + _line("b2", "drop me") + "\n"
    local = _line("a1", "keep") + "\n"  # deleted locally
    remote = base + _line("c3", "added remotely") + "\n"
    merged = gitsync_mod.merge_store_lines(base, local, remote)
    assert [json.loads(line)["id"] for line in merged.splitlines()] == ["a1", "c3"]


def test_merge_respects_a_deletion_on_the_remote_side():
    base = _line("a1", "keep") + "\n" + _line("b2", "drop me") + "\n"
    remote = _line("a1", "keep") + "\n"  # deleted remotely
    merged = gitsync_mod.merge_store_lines(base, base, remote)
    assert [json.loads(line)["id"] for line in merged.splitlines()] == ["a1"]


def test_merge_one_sided_edit_wins():
    base = _line("a1", "old") + "\n"
    local = _line("a1", "new text") + "\n"
    merged = gitsync_mod.merge_store_lines(base, local, base)
    assert json.loads(merged)["text"] == "new text"


def test_merge_remote_sided_edit_wins():
    base = _line("a1", "old") + "\n"
    remote = _line("a1", "new text") + "\n"
    merged = gitsync_mod.merge_store_lines(base, base, remote)
    assert json.loads(merged)["text"] == "new text"


def test_merge_same_note_edited_both_sides_conflicts():
    base = _line("a1", "old") + "\n"
    local = _line("a1", "edited locally") + "\n"
    remote = _line("a1", "edited remotely") + "\n"
    with pytest.raises(gitsync_mod.StoreConflictError, match="a1"):
        gitsync_mod.merge_store_lines(base, local, remote)


def test_merge_without_a_common_base_unions_both_sides():
    merged = gitsync_mod.merge_store_lines(
        "", _line("a1", "local") + "\n", _line("b2", "remote") + "\n"
    )
    assert [json.loads(line)["id"] for line in merged.splitlines()] == ["a1", "b2"]


def test_merge_skips_blank_lines_and_keeps_unparsable_lines():
    base = "\n" + _line("a1", "base") + "\n" + "not json\n"
    local = base + _line("b2", "added") + "\n"
    merged = gitsync_mod.merge_store_lines(base, local, base)
    assert "not json" in merged
    assert [json.loads(line)["id"] for line in merged.splitlines() if line.startswith("{")] == [
        "a1",
        "b2",
    ]


def test_merge_duplicate_id_keeps_the_latest_line():
    base = _line("a1", "base") + "\n"
    local = _line("a1", "first") + "\n" + _line("a1", "second") + "\n"
    merged = gitsync_mod.merge_store_lines(base, local, base)
    assert merged.splitlines() == [_line("a1", "second")]


# --- CLI tests ---


def test_init_git_creates_repo_and_initial_commit(tmp_path):
    result = _run(tmp_path, "init", "--git")
    assert result.returncode == 0, result.stderr
    assert "(git-backed)" in result.stdout
    repo = tmp_path / ".agent-memory"
    assert (repo / ".git").exists()
    assert (repo / "memory.jsonl").exists()
    assert _commit_count(repo) == 1
    assert _git(repo, "ls-files").stdout.strip() == "memory.jsonl"


def test_init_git_twice_is_a_noop_and_remote_can_change(tmp_path):
    first = _bare_remote(tmp_path)
    second = tmp_path / "second.git"
    subprocess.run(["git", "init", "--bare", "-q", str(second)], check=True)
    repo = tmp_path / ".agent-memory"
    assert _run(tmp_path, "init", "--git", "--remote", str(first)).returncode == 0
    assert _commit_count(repo) == 1
    result = _run(tmp_path, "init", "--git", "--remote", str(second))
    assert result.returncode == 0, result.stderr
    assert _commit_count(repo) == 1  # nothing new to commit
    assert _git(repo, "remote", "get-url", "origin").stdout.strip() == str(second)


def test_init_git_remote_sets_origin(tmp_path):
    remote = _bare_remote(tmp_path)
    result = _run(tmp_path, "init", "--git", "--remote", str(remote))
    assert result.returncode == 0, result.stderr
    assert _git(tmp_path / ".agent-memory", "remote", "get-url", "origin").stdout.strip() == str(
        remote
    )


def test_remote_without_git_is_an_error(tmp_path):
    result = _run(tmp_path, "init", "--remote", "https://example.com/x.git")
    assert result.returncode == 2
    assert "--remote needs --git" in result.stderr


def test_each_write_creates_a_commit(tmp_path):
    _run(tmp_path, "init", "--git")
    repo = tmp_path / ".agent-memory"
    _remember(tmp_path, "first note")
    _remember(tmp_path, "second note")
    assert _commit_count(repo) == 3
    messages = _git(repo, "log", "--format=%s").stdout.splitlines()
    assert messages[0].startswith("remember")
    assert "second note" in messages[0]
    note = _remember(tmp_path, "third note")
    assert _run(tmp_path, "forget", note["id"]).returncode == 0
    assert _commit_count(repo) == 5
    assert _git(repo, "log", "--format=%s", "-1").stdout.startswith("forget")


def test_store_inside_a_project_repo_is_not_git_backed(tmp_path):
    _git(tmp_path, "init", "-q")
    store = tmp_path / ".agent-memory" / "memory.jsonl"
    assert gitsync_mod.is_git_backed(store) is False
    _remember(tmp_path, "a note")
    # No commit was made into the project repo, and the store is untracked there.
    assert _git(tmp_path, "rev-list", "--count", "HEAD", check=False).returncode != 0
    assert ".agent-memory" in _git(tmp_path, "status", "--porcelain").stdout


def test_sync_without_remote_reports_a_clear_error(tmp_path):
    _run(tmp_path, "init", "--git")
    result = _run(tmp_path, "sync")
    assert result.returncode == 1
    assert "no remote" in result.stderr


def test_sync_without_git_backed_store_reports_a_clear_error(tmp_path):
    _run(tmp_path, "init")
    result = _run(tmp_path, "sync")
    assert result.returncode == 1
    assert "init --git" in result.stderr


def test_sync_pushes_to_a_bare_remote_and_a_clone_sees_the_notes(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "synced note")
    result = _run(tmp_path, "sync")
    assert result.returncode == 0, result.stderr
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    assert _notes(clone / "memory.jsonl") == ["synced note"]
    result = _run(tmp_path, "sync")
    assert result.returncode == 0, result.stderr
    assert "Already up to date" in result.stdout


def test_sync_fetch_failure_reports_a_clear_error(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "a note")
    assert _run(tmp_path, "sync").returncode == 0
    _rmtree(remote)
    result = _run(tmp_path, "sync")
    assert result.returncode == 1
    assert "could not fetch" in result.stderr


def test_sync_pulls_notes_added_on_another_machine(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "first note")
    assert _run(tmp_path, "sync").returncode == 0
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    clone_store = clone / "memory.jsonl"
    _remember(tmp_path, "second note")
    assert _run(tmp_path, "sync").returncode == 0
    result = _run(tmp_path, "sync", store_path=clone_store)
    assert result.returncode == 0, result.stderr
    assert _notes(clone_store) == ["first note", "second note"]


def test_sync_merges_divergent_appends_without_losing_data(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "base note")
    assert _run(tmp_path, "sync").returncode == 0
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    clone_store = clone / "memory.jsonl"
    local_store = tmp_path / ".agent-memory" / "memory.jsonl"
    _remember(tmp_path, "note from B", store_path=clone_store)
    _remember(tmp_path, "note from A")
    assert _run(tmp_path, "sync").returncode == 0
    result = _run(tmp_path, "sync", store_path=clone_store)
    assert result.returncode == 0, result.stderr
    assert "Merged" in result.stdout
    assert _notes(clone_store) == ["base note", "note from B", "note from A"]
    # The other side picks the merged result up on its next sync.
    assert _run(tmp_path, "sync").returncode == 0
    assert _notes(local_store) == ["base note", "note from B", "note from A"]


def test_sync_merges_unrelated_histories(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "note from A")
    assert _run(tmp_path, "sync").returncode == 0
    other = tmp_path / "other-machine"
    other.mkdir()
    assert _run(other, "init", "--git", "--remote", str(remote)).returncode == 0
    _remember(other, "note from B")
    result = _run(other, "sync")
    assert result.returncode == 0, result.stderr
    assert _git(other / ".agent-memory", "log", "--format=%s", "-1").stdout.startswith(
        "Merge remote memory changes"
    )
    assert sorted(_notes(other / ".agent-memory" / "memory.jsonl")) == [
        "note from A",
        "note from B",
    ]
    assert _run(tmp_path, "sync").returncode == 0
    assert sorted(_notes(tmp_path / ".agent-memory" / "memory.jsonl")) == [
        "note from A",
        "note from B",
    ]


def test_sync_clean_merge_when_changes_do_not_overlap(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    first = _remember(tmp_path, "note one")
    for text in ("note two", "note three", "note four", "note five", "note six"):
        _remember(tmp_path, text)
    assert _run(tmp_path, "sync").returncode == 0
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    clone_store = clone / "memory.jsonl"
    assert _run(tmp_path, "forget", first["id"]).returncode == 0
    assert _run(tmp_path, "sync").returncode == 0
    _remember(tmp_path, "note seven", store_path=clone_store)
    result = _run(tmp_path, "sync", store_path=clone_store)
    assert result.returncode == 0, result.stderr
    assert "Merged" in result.stdout
    # Git merged this one itself (no union fallback): the merge commit
    # carries git's default message, not the union-merge message.
    assert _git(clone, "log", "--format=%s", "-1").stdout.startswith("Merge remote-tracking branch")
    assert _notes(clone_store) == [
        "note two",
        "note three",
        "note four",
        "note five",
        "note six",
        "note seven",
    ]


def _edit_first_note(store_path, new_text):
    lines = [json.loads(line) for line in Path(store_path).read_text(encoding="utf-8").splitlines()]
    lines[0]["text"] = new_text
    Path(store_path).write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
    return lines[0]["id"]


def test_sync_conflict_is_reported_and_local_notes_are_unchanged(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "base note")
    assert _run(tmp_path, "sync").returncode == 0
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    clone_store = clone / "memory.jsonl"
    local_store = tmp_path / ".agent-memory" / "memory.jsonl"
    note_id = _edit_first_note(local_store, "edited on A")
    _git_commit(tmp_path / ".agent-memory", "edit on A")
    assert _run(tmp_path, "sync").returncode == 0
    _edit_first_note(clone_store, "edited on B")
    _git_commit(clone, "edit on B")
    before = clone_store.read_bytes()
    result = _run(tmp_path, "sync", store_path=clone_store)
    assert result.returncode == 1
    assert "conflict" in result.stderr
    assert note_id in result.stderr
    assert clone_store.read_bytes() == before  # nothing overwritten, no markers
    assert "edited on B" in _notes(clone_store)


def test_sync_conflict_in_another_file_aborts(tmp_path):
    remote = _bare_remote(tmp_path)
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "base note")
    assert _run(tmp_path, "sync").returncode == 0
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    clone_store = clone / "memory.jsonl"
    local_repo = tmp_path / ".agent-memory"
    (local_repo / "other.txt").write_text("version A", encoding="utf-8")
    _git_commit(local_repo, "other file on A")
    assert _run(tmp_path, "sync").returncode == 0
    (clone / "other.txt").write_text("version B", encoding="utf-8")
    _git_commit(clone, "other file on B")
    before = clone_store.read_bytes()
    result = _run(tmp_path, "sync", store_path=clone_store)
    assert result.returncode == 1
    assert "conflict" in result.stderr
    assert "other.txt" in result.stderr
    assert clone_store.read_bytes() == before


def test_sync_push_failure_reports_a_clear_error(tmp_path):
    # A non-bare remote rejects pushes to its checked-out branch, while
    # fetch still works: sync must report the failed push clearly.
    remote = tmp_path / "remote-dir"
    subprocess.run(["git", "init", "-q", str(remote)], check=True)
    (remote / "README").write_text("remote", encoding="utf-8")
    _git_commit(remote, "remote initial commit")
    _run(tmp_path, "init", "--git", "--remote", str(remote))
    _remember(tmp_path, "a note")
    result = _run(tmp_path, "sync")
    assert result.returncode == 1
    assert "could not push" in result.stderr
    # The merge commit is local now, so the next sync fails on the plain push.
    result = _run(tmp_path, "sync")
    assert result.returncode == 1
    assert "push" in result.stderr


@pytest.mark.parametrize("command", [["init", "--git"], ["sync"]])
def test_git_not_installed_fails_with_a_clear_error(tmp_path, command):
    _run(tmp_path, "init", "--git")  # set up a git-backed store with git present
    empty_dir = tmp_path / "empty-bin"
    empty_dir.mkdir()
    result = _run(tmp_path, *command, env={"PATH": str(empty_dir)})
    assert result.returncode != 0
    assert "git is not installed" in result.stderr


def test_mcp_remember_commits_when_git_backed(tmp_path):
    from agent_memory import mcp as mcp_mod

    store = tmp_path / ".agent-memory" / "memory.jsonl"
    gitsync_mod.init_git(store)
    repo = tmp_path / ".agent-memory"
    assert _commit_count(repo) == 1
    mcp_mod._tool_remember(store, {"text": "remembered over MCP"})
    assert _commit_count(repo) == 2
    assert _notes(store) == ["remembered over MCP"]
