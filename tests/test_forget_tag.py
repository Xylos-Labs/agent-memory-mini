"""CLI tests for `forget --tag`: delete notes by tag with confirmation."""

import json
import subprocess
import sys


def _run(tmp_path, *args, store_path=None):
    store = store_path or tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        cwd=".",
        check=False,
    )


def _seed(tmp_path):
    notes = [
        {
            "id": "old00001",
            "timestamp": "2026-01-01T09:00:00+00:00",
            "session": "default",
            "text": "first old note",
            "tags": ["old"],
        },
        {
            "id": "old00002",
            "timestamp": "2026-01-02T09:00:00+00:00",
            "session": "default",
            "text": "second old note",
            "tags": ["old", "misc"],
        },
        {
            "id": "new00003",
            "timestamp": "2026-01-03T09:00:00+00:00",
            "session": "default",
            "text": "new note",
            "tags": ["new"],
        },
        {
            "id": "unt00004",
            "timestamp": "2026-01-04T09:00:00+00:00",
            "session": "default",
            "text": "untagged note",
            "tags": [],
        },
    ]
    store_file = tmp_path / "memory.jsonl"
    store_file.write_text("".join(json.dumps(n) + "\n" for n in notes), encoding="utf-8")


def _list_ids(tmp_path):
    result = _run(tmp_path, "list")
    assert result.returncode == 0, result.stderr
    return sorted(n["id"] for n in json.loads(result.stdout))


def test_cli_forget_tag_preview_deletes_nothing(tmp_path):
    _seed(tmp_path)

    preview = _run(tmp_path, "forget", "--tag", "old")
    assert preview.returncode == 0, preview.stderr
    assert "Would delete 2 notes tagged 'old'" in preview.stdout
    assert "--yes" in preview.stdout
    assert _list_ids(tmp_path) == ["new00003", "old00001", "old00002", "unt00004"]


def test_cli_forget_tag_yes_deletes_only_tagged(tmp_path):
    _seed(tmp_path)

    deleted = _run(tmp_path, "forget", "--tag", "old", "--yes")
    assert deleted.returncode == 0, deleted.stderr
    assert "Deleted 2 notes." in deleted.stdout
    assert _list_ids(tmp_path) == ["new00003", "unt00004"]


def test_cli_forget_tag_is_case_insensitive(tmp_path):
    _seed(tmp_path)

    deleted = _run(tmp_path, "forget", "--tag", "OLD", "--yes")
    assert deleted.returncode == 0, deleted.stderr
    assert "Deleted 2 notes." in deleted.stdout
    assert _list_ids(tmp_path) == ["new00003", "unt00004"]


def test_cli_forget_tag_zero_matches(tmp_path):
    _seed(tmp_path)

    preview = _run(tmp_path, "forget", "--tag", "missing")
    assert preview.returncode == 0, preview.stderr
    assert "Would delete 0 notes tagged 'missing'" in preview.stdout
    assert _list_ids(tmp_path) == ["new00003", "old00001", "old00002", "unt00004"]

    deleted = _run(tmp_path, "forget", "--tag", "missing", "--yes")
    assert deleted.returncode == 0, deleted.stderr
    assert "Deleted 0 notes." in deleted.stdout
    assert _list_ids(tmp_path) == ["new00003", "old00001", "old00002", "unt00004"]


def test_cli_forget_tag_with_id_fails(tmp_path):
    _seed(tmp_path)

    both = _run(tmp_path, "forget", "old00001", "--tag", "old")
    assert both.returncode == 2
    assert "not both" in both.stderr
    assert _list_ids(tmp_path) == ["new00003", "old00001", "old00002", "unt00004"]


def test_cli_forget_tag_with_before_fails(tmp_path):
    _seed(tmp_path)

    both = _run(tmp_path, "forget", "--tag", "old", "--before", "2026-01-01")
    assert both.returncode == 2
    assert "not both" in both.stderr
    assert _list_ids(tmp_path) == ["new00003", "old00001", "old00002", "unt00004"]
