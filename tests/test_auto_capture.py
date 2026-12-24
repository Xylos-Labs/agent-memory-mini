"""Auto-capture hooks: SessionEnd facts, git commits, safe install."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_memory import hooks as hooks_mod  # noqa: E402


def _run(tmp_path, *argv, input_text=None, cwd=None):
    env = dict(os.environ)
    package_parent = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (package_parent, env.get("PYTHONPATH", "")) if part
    )
    env.pop("AGENT_MEMORY_STORE", None)
    env.pop("AGENT_MEMORY_CONFIG", None)
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(tmp_path / "memory.jsonl"), *argv],
        check=False,
        capture_output=True,
        text=True,
        cwd=cwd or tmp_path,
        input=input_text,
        env=env,
    )


def _notes(tmp_path):
    store = tmp_path / "memory.jsonl"
    if not store.exists():
        return []
    return [json.loads(line) for line in store.read_text().splitlines() if line.strip()]


def test_transcript_text_parses_claude_jsonl(tmp_path):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps(
                    {"type": "user", "message": {"role": "user", "content": "I live in Colombo."}}
                ),
                json.dumps(
                    {
                        "type": "assistant",
                        "message": {
                            "role": "assistant",
                            "content": [{"type": "text", "text": "We decided to use SQLite."}],
                        },
                    }
                ),
                "not json",
            ]
        )
    )
    text = hooks_mod.transcript_text(transcript)
    assert "user: I live in Colombo." in text
    assert "assistant: We decided to use SQLite." in text


def test_capture_from_payload_saves_and_dedupes(tmp_path):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": "I live in Colombo and I prefer dark mode always.",
                },
            }
        )
        + "\n"
    )
    payload = json.dumps({"session_id": "s1", "transcript_path": str(transcript), "reason": "exit"})
    first = _run(tmp_path, "hooks", "capture", input_text=payload)
    assert first.returncode == 0, first.stderr
    notes = _notes(tmp_path)
    assert notes, first.stdout
    assert all("auto-capture" in note["tags"] for note in notes)
    second = _run(tmp_path, "hooks", "capture", input_text=payload)
    assert second.returncode == 0
    assert len(_notes(tmp_path)) == len(notes)


def test_capture_empty_input_exits_zero(tmp_path):
    result = _run(tmp_path, "hooks", "capture", input_text="")
    assert result.returncode == 0
    assert "nothing to capture" in result.stdout


def test_capture_commit_and_dedupe(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@t",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@t",
    )
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    (repo / "a.txt").write_text("hi")
    subprocess.run(["git", "add", "."], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "Add the thing"], cwd=repo, env=env, check=True)
    first = _run(tmp_path, "hooks", "capture-commit", cwd=repo)
    assert first.returncode == 0, first.stderr
    notes = _notes(tmp_path)
    assert len(notes) == 1
    assert notes[0]["text"].startswith("Git commit ")
    assert "Add the thing" in notes[0]["text"]
    assert "git-commit" in notes[0]["tags"]
    _run(tmp_path, "hooks", "capture-commit", cwd=repo)
    assert len(_notes(tmp_path)) == 1


def test_install_auto_capture_merges_and_preserves(tmp_path):
    project = tmp_path / "project"
    (project / ".claude").mkdir(parents=True)
    (project / ".git" / "hooks").mkdir(parents=True)
    settings = project / ".claude" / "settings.json"
    settings.write_text(json.dumps({"model": "opus", "hooks": {"PreToolUse": []}}))
    results = hooks_mod.install_auto_capture(project)
    data = json.loads(settings.read_text())
    assert data["model"] == "opus"
    assert "PreToolUse" in data["hooks"]
    commands = [
        hook["command"]
        for groups in data["hooks"].values()
        for group in groups
        for hook in group.get("hooks", [])
    ]
    assert any("hooks capture" in c for c in commands)
    assert any("session-start" in c for c in commands)
    hook = project / ".git" / "hooks" / "post-commit"
    assert hooks_mod.GIT_HOOK_MARKER in hook.read_text()
    assert os.access(hook, os.X_OK)
    assert results[0].get("backup")
    # Idempotent.
    again = hooks_mod.install_auto_capture(project)
    assert again[0]["action"] == "unchanged"


def test_install_never_overwrites_foreign_git_hook(tmp_path):
    project = tmp_path / "project"
    (project / ".git" / "hooks").mkdir(parents=True)
    hook = project / ".git" / "hooks" / "post-commit"
    hook.write_text("#!/bin/sh\necho mine\n")
    results = hooks_mod.install_auto_capture(project)
    assert hook.read_text() == "#!/bin/sh\necho mine\n"
    assert results[1]["action"] == "skip"


def test_cli_init_hooks_dry_run_writes_nothing(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    result = _run(tmp_path, "init", "--hooks", "--dry-run", "--project", str(project))
    assert result.returncode == 0, result.stderr
    assert not (project / ".claude" / "settings.json").exists()
    real = _run(tmp_path, "init", "--hooks", "--project", str(project))
    assert real.returncode == 0, real.stderr
    assert (project / ".claude" / "settings.json").exists()


def test_hooks_install_snippets(tmp_path):
    auto = _run(tmp_path, "hooks", "install", "--auto-capture", "--stop")
    snippet = json.loads(auto.stdout)
    assert "Stop" in snippet["hooks"]
    assert "SessionEnd" in snippet["hooks"]
    cursor = _run(tmp_path, "hooks", "install", "--cursor")
    assert json.loads(cursor.stdout)["version"] == 1


def test_render_session_start_variants():
    assert "No notes recorded yet." in hooks_mod.render_session_start([])
    assert "session `s`" in hooks_mod.render_session_start([], session="s")
    assert 'matching "q"' in hooks_mod.render_session_start([], query="q")
    both = hooks_mod.render_session_start([], session="s", query="q")
    assert 'matching "q" recorded for session `s`' in both
    notes = [
        {"id": "1", "text": "hello   world", "session": "s", "tags": ["x"], "timestamp": "bad"},
        {"id": "2", "text": "second", "session": "s", "timestamp": "2026-12-23T00:00:00+00:00"},
    ]
    text = hooks_mod.render_session_start(notes, session="s", query="hello")
    assert "unknown date: hello world (tags: x)" in text
    assert "2026-12-23: second" in text
    other = hooks_mod.render_session_start(notes)
    assert "session s" in other


def test_select_and_handoff_filter_session():
    records = [
        {"id": "1", "text": "alpha note", "session": "s"},
        {"id": "2", "text": "beta note", "session": "other"},
    ]
    picked = hooks_mod.select_session_notes(records, session="s", query="alpha")
    assert [r["id"] for r in picked] == ["1"]
    assert hooks_mod.session_end_handoff(records, session="s")
    assert hooks_mod.session_end_handoff(records)


def test_transcript_and_payload_edge_cases(tmp_path):
    assert hooks_mod.transcript_text(tmp_path / "missing.jsonl") == ""
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        "\n".join(
            [
                "",
                "[1, 2]",
                json.dumps({"type": "system", "message": {"role": "system", "content": "x"}}),
                json.dumps(
                    {
                        "role": "user",
                        "content": ["plain", {"type": "image"}, {"type": "text", "text": "hi"}],
                    }
                ),
                json.dumps({"role": "assistant", "content": 42}),
            ]
        )
    )
    assert hooks_mod.transcript_text(transcript) == "user: plain\nhi"
    assert hooks_mod.capture_text_from_payload("") == ""
    assert hooks_mod.capture_text_from_payload("plain text") == "plain text"
    assert hooks_mod.capture_text_from_payload("[1]") == "[1]"
    assert hooks_mod.capture_text_from_payload(json.dumps({"text": "hello"})) == "hello"
    assert hooks_mod.capture_text_from_payload(json.dumps({"other": 1})) == ""
    missing = json.dumps({"transcript_path": str(tmp_path / "nope"), "summary": "fallback"})
    assert hooks_mod.capture_text_from_payload(missing) == "fallback"


def test_snippets_with_store_and_stop():
    auto = hooks_mod.auto_capture_snippet(session="s", store="/tmp/m.jsonl", stop=True)
    assert "Stop" in auto["hooks"]
    assert "--store /tmp/m.jsonl" in auto["hooks"]["Stop"][0]["hooks"][0]["command"]
    cursor = hooks_mod.cursor_hooks_snippet(store="/tmp/m.jsonl")
    assert "--store /tmp/m.jsonl" in cursor["hooks"]["stop"][0]["command"]
    script = hooks_mod.git_post_commit_script("/tmp/m.jsonl")
    assert "capture-commit" in script and "/tmp/m.jsonl" in script
    assert "capture-commit" in hooks_mod.git_post_commit_script()


def test_merge_settings_skip_shapes(tmp_path):
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    snippet = hooks_mod.auto_capture_snippet()
    settings.write_text("{broken")
    assert hooks_mod._merge_claude_settings(settings, snippet)["action"] == "skip"
    settings.write_text("[1]")
    result = hooks_mod._merge_claude_settings(settings, snippet)
    assert "not a JSON object" in result["reason"]
    settings.write_text(json.dumps({"hooks": []}))
    result = hooks_mod._merge_claude_settings(settings, snippet)
    assert '"hooks" is not an object' in result["reason"]
    assert settings.read_text() == json.dumps({"hooks": []})


def test_install_dry_run_and_not_git_and_own_hook_update(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    dry = hooks_mod.install_auto_capture(project, dry_run=True)
    assert [r["action"] for r in dry] == ["would-merge", "skip"]
    assert not (project / ".claude" / "settings.json").exists()
    (project / ".git" / "hooks").mkdir(parents=True)
    dry_git = hooks_mod.install_auto_capture(project, dry_run=True)
    assert dry_git[1]["action"] == "would-write"
    hook = project / ".git" / "hooks" / "post-commit"
    hook.write_text(hooks_mod.git_post_commit_script())
    results = hooks_mod.install_auto_capture(project, stop=True)
    assert results[1]["action"] == "update"
    data = json.loads((project / ".claude" / "settings.json").read_text())
    assert "Stop" in data["hooks"]


def test_render_capture_results_all_actions(tmp_path):
    path = tmp_path / "settings.json"
    results = [
        {"what": "Claude", "action": "skip", "path": path, "reason": "bad"},
        {"what": "Claude", "action": "unchanged", "path": path},
        {"what": "git", "action": "would-write", "path": path},
        {"what": "git", "action": "create", "path": path},
        {"what": "Claude", "action": "update", "path": path, "backup": tmp_path / "b.bak"},
    ]
    text = hooks_mod.render_capture_results(results)
    assert "skipped" in text and "already configured" in text
    assert "would write" in text and "(dry run)" in text
    assert "created" in text and "updated" in text and "backup:" in text
