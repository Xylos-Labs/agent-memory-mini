"""Zero-friction `init --setup`: MCP client detection and config wiring."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_memory import setup as setup_mod  # noqa: E402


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


def _no_binaries(_name):
    return None


def test_detects_only_installed_clients(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".cursor").mkdir(parents=True)
    project.mkdir()
    plan = setup_mod.plan_setup(home, project, which=_no_binaries)
    by_client = {item["client"]: item["action"] for item in plan}
    assert by_client["cursor"] == "create"
    assert by_client["claude"] == "not-detected"
    assert by_client["vscode"] == "not-detected"
    assert by_client["codex"] == "not-detected"


def test_binary_on_path_counts_as_installed(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    plan = setup_mod.plan_setup(
        home, project, which=lambda name: "/usr/bin/codex" if name == "codex" else None
    )
    by_client = {item["client"]: item["action"] for item in plan}
    assert by_client["codex"] == "create"


def test_apply_creates_configs_and_is_idempotent(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    clients = ["claude", "cursor", "vscode", "codex"]
    results = setup_mod.apply_plan(setup_mod.plan_setup(home, project, clients=clients))
    assert [r["action"] for r in results] == ["create"] * 4
    claude = json.loads((project / ".mcp.json").read_text())
    assert claude["mcpServers"]["agent-memory"] == {"command": "agent-memory", "args": ["mcp"]}
    vscode = json.loads((project / ".vscode" / "mcp.json").read_text())
    assert vscode["servers"]["agent-memory"]["command"] == "agent-memory"
    codex = (home / ".codex" / "config.toml").read_text()
    assert "[mcp_servers.agent-memory]" in codex
    # Second run: everything already configured, nothing rewritten.
    again = setup_mod.apply_plan(setup_mod.plan_setup(home, project, clients=clients))
    assert [r["action"] for r in again] == ["unchanged"] * 4


def test_existing_config_preserved_with_backup(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    (project / ".cursor").mkdir(parents=True)
    home.mkdir()
    config = project / ".cursor" / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}))
    results = setup_mod.apply_plan(setup_mod.plan_setup(home, project, clients=["cursor"]))
    assert results[0]["action"] == "update"
    assert Path(results[0]["backup"]).exists()
    data = json.loads(config.read_text())
    assert data["mcpServers"]["other"] == {"command": "other"}
    assert "agent-memory" in data["mcpServers"]


def test_unparseable_config_is_skipped_untouched(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    (project / ".vscode").mkdir(parents=True)
    home.mkdir()
    config = project / ".vscode" / "mcp.json"
    config.write_text('{\n  // a comment makes this JSONC\n  "servers": {}\n}\n')
    results = setup_mod.apply_plan(setup_mod.plan_setup(home, project, clients=["vscode"]))
    assert results[0]["action"] == "skip"
    assert "comment" in config.read_text()


def test_dry_run_writes_nothing(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    plan = setup_mod.plan_setup(home, project, clients=["claude", "codex"])
    setup_mod.apply_plan(plan, dry_run=True)
    assert not (project / ".mcp.json").exists()
    assert not (home / ".codex" / "config.toml").exists()


def test_store_path_embedded_in_entry():
    entry = setup_mod.mcp_entry("/tmp/memory.jsonl")
    assert entry["args"] == ["--store", "/tmp/memory.jsonl", "mcp"]


def test_cli_init_setup_dry_run_and_apply(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    dry = _run(
        tmp_path,
        "init",
        "--setup",
        "--dry-run",
        "--clients",
        "cursor",
        "--home",
        str(home),
        "--project",
        str(project),
    )
    assert dry.returncode == 0, dry.stderr
    assert "would create" in dry.stdout
    assert not (project / ".cursor" / "mcp.json").exists()
    assert not (tmp_path / "memory.jsonl").exists()
    real = _run(
        tmp_path,
        "init",
        "--setup",
        "--clients",
        "cursor",
        "--home",
        str(home),
        "--project",
        str(project),
    )
    assert real.returncode == 0, real.stderr
    assert (project / ".cursor" / "mcp.json").exists()
    assert (tmp_path / "memory.jsonl").exists()


def test_cli_unknown_client_rejected(tmp_path):
    result = _run(tmp_path, "init", "--setup", "--clients", "emacs")
    assert result.returncode == 2
    assert "unknown client" in result.stderr


def test_unknown_client_has_no_targets_or_markers(tmp_path):
    assert setup_mod._config_targets("emacs", tmp_path, tmp_path) == []
    assert setup_mod._detect_markers("emacs", tmp_path, tmp_path) == []


def test_backup_numbers_when_taken(tmp_path):
    config = tmp_path / "mcp.json"
    config.write_text("{}")
    (tmp_path / "mcp.json.bak").write_text("old")
    (tmp_path / "mcp.json.bak.1").write_text("older")
    backup = setup_mod._backup(config)
    assert backup.name == "mcp.json.bak.2"
    assert backup.read_text() == "{}"


def test_atomic_write_failure_cleans_temp(tmp_path, monkeypatch):
    target = tmp_path / "sub" / "mcp.json"

    def fail_replace(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(setup_mod.os, "replace", fail_replace)
    try:
        setup_mod._atomic_write(target, "{}")
    except OSError as exc:
        assert "disk full" in str(exc)
    else:
        raise AssertionError("expected OSError")
    assert list((tmp_path / "sub").iterdir()) == []


def test_json_config_wrong_shapes_are_skipped(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    (project / ".vscode").mkdir(parents=True)
    config = project / ".vscode" / "mcp.json"
    config.write_text("[1, 2]")
    plan = setup_mod.plan_setup(home, project, clients=["vscode"])
    assert plan[0]["action"] == "skip"
    assert "not a JSON object" in plan[0]["reason"]
    config.write_text(json.dumps({"servers": ["nope"]}))
    plan = setup_mod.plan_setup(home, project, clients=["vscode"])
    assert plan[0]["action"] == "skip"
    assert '"servers" is not an object' in plan[0]["reason"]
    assert json.loads(config.read_text()) == {"servers": ["nope"]}


def test_json_existing_entry_is_updated(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    (project / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"agent-memory": {"command": "old", "args": []}}})
    )
    results = setup_mod.apply_plan(
        setup_mod.plan_setup(home, project, store="/tmp/m.jsonl", clients=["claude"])
    )
    assert results[0]["action"] == "update"
    data = json.loads((project / ".mcp.json").read_text())
    assert data["mcpServers"]["agent-memory"]["args"] == ["--store", "/tmp/m.jsonl", "mcp"]


def test_codex_existing_toml_appended_with_backup(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".codex").mkdir(parents=True)
    project.mkdir()
    config = home / ".codex" / "config.toml"
    config.write_text('model = "gpt-5"\n')
    results = setup_mod.apply_plan(setup_mod.plan_setup(home, project, clients=["codex"]))
    assert results[0]["action"] == "update"
    assert Path(results[0]["backup"]).read_text() == 'model = "gpt-5"\n'
    text = config.read_text()
    assert 'model = "gpt-5"' in text
    assert "[mcp_servers.agent-memory]" in text
    again = setup_mod.plan_setup(home, project, clients=["codex"])
    assert again[0]["action"] == "unchanged"


def test_codex_unparseable_toml_skipped(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".codex").mkdir(parents=True)
    project.mkdir()
    config = home / ".codex" / "config.toml"
    config.write_text("model = [unclosed\n")
    plan = setup_mod.plan_setup(home, project, clients=["codex"])
    assert plan[0]["action"] == "skip"
    assert "cannot parse" in plan[0]["reason"]
    assert config.read_text() == "model = [unclosed\n"


def test_codex_unreadable_config_skipped(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".codex").mkdir(parents=True)
    project.mkdir()
    config = home / ".codex" / "config.toml"
    config.write_bytes(b"\xff\xfe\x00bad")
    plan = setup_mod.plan_setup(home, project, clients=["codex"])
    assert plan[0]["action"] == "skip"
    assert "cannot read" in plan[0]["reason"]


def test_render_results_all_actions(tmp_path):
    path = tmp_path / "mcp.json"
    results = [
        {"display": "Claude Code", "action": "not-detected", "path": None},
        {"display": "Cursor", "action": "unchanged", "path": path},
        {"display": "VS Code", "action": "skip", "path": path, "reason": "bad json"},
        {"display": "Codex", "action": "create", "path": path},
        {
            "display": "Claude Code",
            "action": "update",
            "path": path,
            "backup": path.with_name("mcp.json.bak"),
        },
    ]
    text = setup_mod.render_results(results)
    assert "not detected, skipped" in text
    assert "already configured" in text
    assert "skipped" in text and "bad json" in text
    assert "created" in text
    assert "updated" in text and "backup:" in text
    dry = setup_mod.render_results(results[3:], dry_run=True)
    assert "would create" in dry
    assert "would update" in dry


def _hide_toml_parsers(monkeypatch):
    """Simulate Python 3.10 with no tomllib and no tomli installed."""
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)


def test_codex_unparseable_toml_skipped_without_tomllib(tmp_path, monkeypatch):
    _hide_toml_parsers(monkeypatch)
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".codex").mkdir(parents=True)
    project.mkdir()
    config = home / ".codex" / "config.toml"
    for broken in (
        "model = [unclosed\n",
        "model = 'unterminated\n",
        "this is not toml\n",
        "model =\n",
        "= value\n",
        "model = not-a-value\n",
        "[table]\nkey = 1\n[table]\nkey = 2\n",
        "key = 1\nkey = 2\n",
        "key = [1]]\n",
        "[bad header!]\nkey = 1\n",
        "[[bad header!]]\nkey = 1\n",
        'key = """unterminated\n',
    ):
        config.write_text(broken)
        plan = setup_mod.plan_setup(home, project, clients=["codex"])
        assert plan[0]["action"] == "skip", broken
        assert "cannot parse" in plan[0]["reason"]
        assert config.read_text() == broken


def test_codex_valid_toml_updated_without_tomllib(tmp_path, monkeypatch):
    _hide_toml_parsers(monkeypatch)
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".codex").mkdir(parents=True)
    project.mkdir()
    config = home / ".codex" / "config.toml"
    config.write_text(
        "# a comment with [brackets] and a # hash\n"
        'model = "gpt-5 # not a comment"\n'
        "temperature = 0.5\n"
        "enabled = true\n"
        "retries = 3\n"
        "when = 2026-12-23T10:00:00Z\n"
        'paths = [\n  "a",\n  "b",\n]\n'
        'note = """multi\nline"""\n'
        "[mcp_servers.other]\n"
        'command = "other"\n'
        "args = []\n"
        "[[profiles]]\n"
        'name = "one"\n'
        "[[profiles]]\n"
        'name = "two"\n'
    )
    results = setup_mod.apply_plan(setup_mod.plan_setup(home, project, clients=["codex"]))
    assert results[0]["action"] == "update"
    text = config.read_text()
    assert 'model = "gpt-5 # not a comment"' in text
    assert "[mcp_servers.agent-memory]" in text
    again = setup_mod.plan_setup(home, project, clients=["codex"])
    assert again[0]["action"] == "unchanged"


def test_tomli_used_when_tomllib_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "tomllib", None)
    seen = []

    class FakeTomli:
        @staticmethod
        def loads(text):
            seen.append(text)
            if "broken" in text:
                raise ValueError("bad toml")

    monkeypatch.setitem(sys.modules, "tomli", FakeTomli)
    setup_mod._parse_toml('model = "x"\n')
    assert seen == ['model = "x"\n']
    try:
        setup_mod._parse_toml("broken = [\n")
    except ValueError as exc:
        assert "bad toml" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def _main(tmp_path, monkeypatch, *argv, stdin=""):
    from agent_memory.__main__ import main

    monkeypatch.delenv("AGENT_MEMORY_STORE", raising=False)
    monkeypatch.delenv("AGENT_MEMORY_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    if stdin:
        import io

        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    return main(["--store", str(tmp_path / "memory.jsonl"), *argv])


def test_cli_init_setup_and_hooks_in_process(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    code = _main(
        tmp_path,
        monkeypatch,
        "init",
        "--setup",
        "--hooks",
        "--stop",
        "--clients",
        "cursor,codex",
        "--home",
        str(home),
        "--project",
        str(project),
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "MCP client setup" in out and "Auto-capture hooks" in out
    assert (project / ".cursor" / "mcp.json").exists()
    assert (home / ".codex" / "config.toml").exists()
    assert (project / ".claude" / "settings.json").exists()
    # Dry run variants and validation errors.
    assert _main(tmp_path, monkeypatch, "init", "--dry-run") == 2
    assert _main(tmp_path, monkeypatch, "init", "--setup", "--force") == 2
    assert _main(tmp_path, monkeypatch, "init", "--remote", "x") == 2
    dry = _main(
        tmp_path,
        monkeypatch,
        "init",
        "--setup",
        "--hooks",
        "--dry-run",
        "--clients",
        "claude",
        "--home",
        str(home),
        "--project",
        str(project),
    )
    assert dry == 0
    assert "dry run" in capsys.readouterr().out


def test_cli_hooks_commands_in_process(tmp_path, monkeypatch, capsys):
    (tmp_path / "home").mkdir()
    assert _main(tmp_path, monkeypatch, "remember", "I live in Colombo", "--session", "s") == 0
    capsys.readouterr()
    assert _main(tmp_path, monkeypatch, "hooks", "session-start", "--session", "s") == 0
    assert "Colombo" in capsys.readouterr().out
    assert _main(tmp_path, monkeypatch, "hooks", "session-start", "--session", "s", "--json") == 0
    assert "Colombo" in capsys.readouterr().out
    assert _main(tmp_path, monkeypatch, "hooks", "session-start", "--limit", "0") == 2
    assert _main(tmp_path, monkeypatch, "hooks", "session-end", "--session", "s") == 0
    capsys.readouterr()
    assert _main(tmp_path, monkeypatch, "hooks", "session-end", "--days", "0") == 2
    for extra in ([], ["--auto-capture", "--stop"], ["--cursor"]):
        assert _main(tmp_path, monkeypatch, "hooks", "install", *extra) == 0
        json.loads(capsys.readouterr().out)
    assert _main(tmp_path, monkeypatch, "hooks", "install", "--session", " ") == 2


def test_cli_hooks_capture_in_process(tmp_path, monkeypatch, capsys):
    (tmp_path / "home").mkdir()
    payload = json.dumps({"text": "I prefer dark mode and I live in Colombo."})
    assert _main(tmp_path, monkeypatch, "hooks", "capture", stdin=payload) == 0
    assert "captured" in capsys.readouterr().out
    assert _main(tmp_path, monkeypatch, "hooks", "capture", stdin=payload) == 0
    assert "captured 0" in capsys.readouterr().out
    assert _main(tmp_path, monkeypatch, "hooks", "capture", "--dry-run", stdin="") == 0
    assert "nothing to capture" in capsys.readouterr().out
    # capture-commit outside a git repo exits zero with a clear line.
    assert _main(tmp_path, monkeypatch, "hooks", "capture-commit") == 0
    assert "no git commit" in capsys.readouterr().out


def test_cli_capture_commit_in_process(tmp_path, monkeypatch, capsys):
    (tmp_path / "home").mkdir()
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
    subprocess.run(
        ["git", "commit", "-qm", "Add thing", "-m", "Body line"], cwd=repo, env=env, check=True
    )
    monkeypatch.chdir(repo)
    from agent_memory.__main__ import main

    argv = ["--store", str(tmp_path / "memory.jsonl"), "hooks", "capture-commit"]
    assert main([*argv, "--dry-run"]) == 0
    assert "would capture commit" in capsys.readouterr().out
    assert main(argv) == 0
    assert "captured commit" in capsys.readouterr().out
    assert main(argv) == 0
    assert "already captured" in capsys.readouterr().out
    notes = [
        json.loads(line)
        for line in (tmp_path / "memory.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert len(notes) == 1 and "Body line" in notes[0]["text"]


def test_api_store_resolution_from_config(tmp_path, monkeypatch):
    from agent_memory import api as api_mod

    monkeypatch.delenv("AGENT_MEMORY_STORE", raising=False)
    config = tmp_path / "config.json"
    monkeypatch.setenv("AGENT_MEMORY_CONFIG", str(config))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(api_mod.workspaces_mod, "current_store", lambda _path: None)
    assert api_mod.resolve_store_path() == api_mod.DEFAULT_STORE
    config.write_text("{broken")
    assert api_mod.resolve_store_path() == api_mod.DEFAULT_STORE
    config.write_text(json.dumps({"store": "  "}))
    assert api_mod.resolve_store_path() == api_mod.DEFAULT_STORE
    config.write_text(json.dumps({"store": str(tmp_path / "cfg.jsonl")}))
    assert api_mod.resolve_store_path() == tmp_path / "cfg.jsonl"
    monkeypatch.setenv("AGENT_MEMORY_STORE", str(tmp_path / "env.jsonl"))
    assert api_mod.resolve_store_path() == tmp_path / "env.jsonl"
    assert api_mod.resolve_store_path(tmp_path / "explicit.jsonl") == tmp_path / "explicit.jsonl"
