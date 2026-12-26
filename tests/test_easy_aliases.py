"""Plain-language aliases for the everyday commands.

Both names work for every pair: the original command stays for
scripts and existing habits, the easy name is there for students
and new users. Created by Umesh Tharuka Malaviarachchi at Histic
and Xylos Labs.
"""

import json

import pytest

from agent_memory.__main__ import build_parser, generate_completion, main

ALIASES = {
    "remember": "save",
    "recall": "ask",
    "forget": "delete",
    "list": "all",
    "search": "find",
    "summary": "tell",
    "export": "download",
    "import": "upload",
    "count": "how-many",
    "stats": "overview",
    "doctor": "check",
    "edit": "change",
    "show": "open",
    "tags": "labels",
    "sessions": "groups",
    "backup": "copy",
    "restore": "bring-back",
}


def _run(capsys, store, *args):
    code = main(["--store", str(store), *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_help_lists_both_names_for_every_pair():
    help_text = build_parser().format_help()
    for canonical, alias in ALIASES.items():
        assert f"{canonical} ({alias})" in help_text


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish", "powershell"])
def test_completion_offers_every_alias(shell):
    script = generate_completion(build_parser(), shell)
    for canonical, alias in ALIASES.items():
        assert canonical in script
        assert alias in script


def test_easy_names_work_end_to_end(tmp_path, capsys):
    store = tmp_path / "memory.jsonl"
    code, out, _ = _run(capsys, store, "save", "supervisor said change the model")
    assert code == 0
    note_id = json.loads(out)["id"]

    assert "supervisor" in _run(capsys, store, "find", "supervisor")[1]
    assert "supervisor" in _run(capsys, store, "all")[1]
    assert "supervisor" in _run(capsys, store, "open", note_id)[1]
    assert _run(capsys, store, "how-many")[0] == 0
    assert _run(capsys, store, "tell")[0] == 0
    assert _run(capsys, store, "overview")[0] == 0
    assert _run(capsys, store, "labels")[0] == 0
    assert _run(capsys, store, "groups")[0] == 0
    assert _run(capsys, store, "check")[0] == 0
    assert "supervisor" in _run(capsys, store, "download", "--format", "txt")[1]

    code, out, _ = _run(capsys, store, "change", note_id, "--append", "tomorrow")
    assert code == 0

    backup = tmp_path / "backup.jsonl"
    assert _run(capsys, store, "copy", "--out", str(backup))[0] == 0
    assert backup.exists()

    assert _run(capsys, store, "delete", note_id)[0] == 0
    assert "supervisor" not in _run(capsys, store, "all")[1]

    assert _run(capsys, store, "bring-back", str(backup), "--yes")[0] == 0
    assert "supervisor" in _run(capsys, store, "all")[1]


def test_upload_alias_imports_a_file(tmp_path, capsys):
    store = tmp_path / "memory.jsonl"
    source = tmp_path / "notes.txt"
    source.write_text("first imported note\n\nsecond imported note\n", encoding="utf-8")
    code, _out, _err = _run(capsys, store, "upload", str(source), "--format", "txt")
    assert code == 0
    assert "imported" in _run(capsys, store, "all")[1]
