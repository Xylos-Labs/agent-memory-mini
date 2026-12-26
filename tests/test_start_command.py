"""One-command `start`: store, client setup, hooks and a welcome note."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def _run(tmp_path, *argv):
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
        cwd=tmp_path,
        env=env,
    )


def _start_args(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir(exist_ok=True)
    project.mkdir(exist_ok=True)
    return home, project, ("--home", str(home), "--project", str(project))


def test_start_sets_up_everything_and_saves_welcome_note(tmp_path):
    home, project, extra = _start_args(tmp_path)
    result = _run(tmp_path, "start", "--clients", "claude", *extra)
    assert result.returncode == 0, result.stderr
    assert "Store ready" in result.stdout
    assert "Welcome note saved" in result.stdout
    assert "agent-memory save" in result.stdout
    # Client config and hooks were written.
    claude = json.loads((project / ".mcp.json").read_text())
    assert claude["mcpServers"]["agent-memory"]["command"] == "agent-memory"
    assert (project / ".claude" / "settings.json").exists()
    # The welcome note is in the store and ask finds it.
    ask = _run(tmp_path, "ask", "what did the supervisor say")
    assert ask.returncode == 0, ask.stderr
    assert "Welcome to agent-memory-mini" in ask.stdout


def test_start_is_safe_to_run_again(tmp_path):
    home, project, extra = _start_args(tmp_path)
    first = _run(tmp_path, "start", "--clients", "claude", *extra)
    assert first.returncode == 0, first.stderr
    second = _run(tmp_path, "start", "--clients", "claude", *extra)
    assert second.returncode == 0, second.stderr
    assert "already has notes" in second.stdout
    lines = (tmp_path / "memory.jsonl").read_text().strip().splitlines()
    assert len(lines) == 1


def test_start_no_note_and_dry_run_write_no_note(tmp_path):
    home, project, extra = _start_args(tmp_path)
    dry = _run(tmp_path, "start", "--dry-run", *extra)
    assert dry.returncode == 0, dry.stderr
    assert "dry run" in dry.stdout
    assert not (tmp_path / "memory.jsonl").exists()
    assert not (project / ".mcp.json").exists()

    result = _run(tmp_path, "start", "--no-note", *extra)
    assert result.returncode == 0, result.stderr
    assert "Welcome note skipped" in result.stdout
    assert (tmp_path / "memory.jsonl").read_text().strip() == ""


def test_start_unknown_client_is_a_clear_error(tmp_path):
    home, project, extra = _start_args(tmp_path)
    result = _run(tmp_path, "start", "--clients", "nope", *extra)
    assert result.returncode == 2
    assert "unknown client" in result.stderr


def test_start_in_help_and_completion(tmp_path):
    help_result = _run(tmp_path, "--help")
    assert help_result.returncode == 0
    assert "start" in help_result.stdout
    for shell in ("bash", "zsh", "fish", "powershell"):
        result = _run(tmp_path, "completion", shell)
        assert result.returncode == 0, result.stderr
        assert "start" in result.stdout
