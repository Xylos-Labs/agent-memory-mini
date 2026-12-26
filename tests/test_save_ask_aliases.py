"""Plain-language CLI aliases: save for remember, ask for recall.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
"""

import json

import pytest

from agent_memory.__main__ import build_parser, generate_completion, main


def _run(capsys, store, *args):
    code = main(["--store", str(store), *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_save_then_ask_round_trip(tmp_path, capsys):
    store = tmp_path / "memory.jsonl"
    code, out, _ = _run(
        capsys, store, "save", "supervisor said change the model", "--tags", "feedback"
    )
    assert code == 0
    assert json.loads(out)["text"] == "supervisor said change the model"

    code, out, _ = _run(capsys, store, "ask", "supervisor model")
    assert code == 0
    assert "supervisor said change the model" in out


def test_aliases_share_the_store_with_canonical_commands(tmp_path, capsys):
    store = tmp_path / "memory.jsonl"
    assert _run(capsys, store, "remember", "bug fixed with the cache")[0] == 0
    assert _run(capsys, store, "save", "decision: use sqlite for the prototype")[0] == 0

    code, out, _ = _run(capsys, store, "ask", "cache bug")
    assert code == 0
    assert "bug fixed with the cache" in out

    code, out, _ = _run(capsys, store, "recall", "sqlite prototype")
    assert code == 0
    assert "decision: use sqlite for the prototype" in out


def test_alias_options_match_canonical_options(tmp_path, capsys):
    store = tmp_path / "memory.jsonl"
    code, out, _ = _run(capsys, store, "save", "login bug", "--tags", "bug,auth")
    assert code == 0
    assert json.loads(out)["tags"] == ["auth", "bug"]

    code, out, _ = _run(capsys, store, "ask", "login", "--json")
    assert code == 0
    assert json.loads(out)[0]["text"] == "login bug"


def test_help_lists_both_names():
    help_text = build_parser().format_help()
    assert "remember (save)" in help_text
    assert "recall (ask)" in help_text


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish", "powershell"])
def test_completion_offers_aliases(shell):
    script = generate_completion(build_parser(), shell)
    assert "save" in script
    assert "ask" in script
    assert "remember" in script
    assert "recall" in script
