"""Tests for `agent-memory import` (issue #5).

Run as a subprocess exactly as a user would.
"""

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


def _write_jsonl(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _store_records(tmp_path):
    return [
        json.loads(line)
        for line in (tmp_path / "memory.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_import_valid_lines_keep_text_tags_session_and_regenerate_ids(tmp_path):
    source = tmp_path / "notes.jsonl"
    _write_jsonl(
        source,
        [
            json.dumps(
                {
                    "id": "oldid001",
                    "timestamp": "2026-01-01T00:00:00+00:00",
                    "session": "work",
                    "text": "first note",
                    "tags": ["bug", "auth"],
                }
            ),
            json.dumps(
                {
                    "id": "oldid002",
                    "timestamp": "2026-01-02T00:00:00+00:00",
                    "session": "home",
                    "text": "second note",
                    "tags": [],
                }
            ),
        ],
    )
    result = _run(tmp_path, "import", str(source))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Imported 2 notes, skipped 0 lines."
    records = _store_records(tmp_path)
    assert len(records) == 2
    assert [r["text"] for r in records] == ["first note", "second note"]
    assert [r["session"] for r in records] == ["work", "home"]
    assert records[0]["tags"] == ["auth", "bug"]
    assert records[1]["tags"] == []
    ids = [r["id"] for r in records]
    assert len(set(ids)) == 2
    assert "oldid001" not in ids and "oldid002" not in ids


def test_import_invalid_lines_reported_by_line_number_and_skipped(tmp_path):
    source = tmp_path / "notes.jsonl"
    _write_jsonl(
        source,
        [
            json.dumps({"text": "good note", "tags": ["ok"]}),
            "{not json",
            json.dumps(["not", "an", "object"]),
            json.dumps({"session": "work", "tags": []}),
            json.dumps({"text": "   "}),
            json.dumps({"text": "bad tags", "tags": "bug"}),
            json.dumps({"text": "bad session", "session": 42}),
            json.dumps({"text": "last good note"}),
        ],
    )
    result = _run(tmp_path, "import", str(source))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Imported 2 notes, skipped 6 lines."
    for number in (2, 3, 4, 5, 6, 7):
        assert f"skipped line {number}:" in result.stderr
    records = _store_records(tmp_path)
    assert [r["text"] for r in records] == ["good note", "last good note"]


def test_import_empty_file_imports_nothing(tmp_path):
    source = tmp_path / "empty.jsonl"
    source.write_text("", encoding="utf-8")
    result = _run(tmp_path, "import", str(source))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Imported 0 notes, skipped 0 lines."
    assert not (tmp_path / "memory.jsonl").exists()


def test_import_missing_file_is_an_error(tmp_path):
    result = _run(tmp_path, "import", str(tmp_path / "does-not-exist.jsonl"))
    assert result.returncode == 2
    assert "error: no such file" in result.stderr
    assert not (tmp_path / "memory.jsonl").exists()


def test_import_appends_to_existing_store(tmp_path):
    saved = _run(tmp_path, "remember", "already here")
    assert saved.returncode == 0, saved.stderr
    source = tmp_path / "notes.jsonl"
    _write_jsonl(source, [json.dumps({"text": "imported note", "session": "work"})])
    result = _run(tmp_path, "import", str(source))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Imported 1 notes, skipped 0 lines."
    records = _store_records(tmp_path)
    assert [r["text"] for r in records] == ["already here", "imported note"]
