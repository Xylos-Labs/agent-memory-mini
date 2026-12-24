"""Tests for `export --format obsidian` (#297)."""

import json
import os
import subprocess
import sys


def _run(tmp_path, *args):
    store = tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        cwd=".",
        env=dict(os.environ),
        check=False,
    )


def _write_store(tmp_path, records):
    store = tmp_path / "memory.jsonl"
    store.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )


def test_export_obsidian_one_file_per_note_with_frontmatter(tmp_path):
    _write_store(
        tmp_path,
        [
            {
                "id": "a1b2",
                "timestamp": "2026-12-20T09:00:00+00:00",
                "session": "auth",
                "title": "Login fix",
                "text": "Raised the limit to 10.",
                "tags": ["bug", "auth"],
            },
            {
                "id": "c3d4",
                "timestamp": "2026-12-21T09:00:00+00:00",
                "session": "web",
                "text": "Untitled note body",
                "tags": [],
            },
        ],
    )
    vault = tmp_path / "vault"
    result = _run(tmp_path, "export", "--format", "obsidian", "--out", str(vault))
    assert result.returncode == 0, result.stderr
    assert "Exported 2 notes" in result.stdout
    files = sorted(p.name for p in vault.glob("*.md"))
    assert files == ["login-fix-a1b2.md", "untitled-note-body-c3d4.md"]

    note = (vault / "login-fix-a1b2.md").read_text(encoding="utf-8")
    assert note.startswith("---\n")
    assert 'id: "a1b2"' in note
    assert 'title: "Login fix"' in note
    assert 'created: "2026-12-20T09:00:00+00:00"' in note
    assert 'session: "auth"' in note
    assert '  - "bug"' in note
    assert '  - "auth"' in note
    assert note.rstrip().endswith("Raised the limit to 10.")

    untitled = (vault / "untitled-note-body-c3d4.md").read_text(encoding="utf-8")
    assert 'session: "web"' in untitled
    assert "tags: []" in untitled


def test_export_obsidian_requires_out_directory(tmp_path):
    result = _run(tmp_path, "export", "--format", "obsidian")
    assert result.returncode == 2
    assert "--format obsidian requires --out DIRECTORY" in result.stderr

    a_file = tmp_path / "notes.md"
    a_file.write_text("x", encoding="utf-8")
    result = _run(tmp_path, "export", "--format", "obsidian", "--out", str(a_file))
    assert result.returncode == 2
    assert "not a directory" in result.stderr
    assert a_file.read_text(encoding="utf-8") == "x"


def test_export_obsidian_empty_store_creates_directory(tmp_path):
    vault = tmp_path / "deep" / "vault"
    result = _run(tmp_path, "export", "--format", "obsidian", "--out", str(vault))
    assert result.returncode == 0, result.stderr
    assert vault.is_dir()
    assert list(vault.glob("*.md")) == []
    assert "Exported 0 notes" in result.stdout


def test_export_obsidian_filenames_are_safe_and_unique(tmp_path):
    _write_store(
        tmp_path,
        [
            {
                "id": "a1",
                "timestamp": "2026-12-20T09:00:00+00:00",
                "session": "s",
                "title": "../../etc/passwd",
                "text": "one",
                "tags": [],
            },
            {
                "id": "a1",
                "timestamp": "2026-12-20T10:00:00+00:00",
                "session": "s",
                "title": "../../etc/passwd",
                "text": "two",
                "tags": [],
            },
        ],
    )
    vault = tmp_path / "vault"
    result = _run(tmp_path, "export", "--format", "obsidian", "--out", str(vault))
    assert result.returncode == 0, result.stderr
    files = sorted(p.name for p in vault.glob("*.md"))
    assert files == ["etc-passwd-a1-2.md", "etc-passwd-a1.md"]
    assert not (tmp_path / "etc").exists()


def test_export_obsidian_frontmatter_quotes_special_values(tmp_path):
    _write_store(
        tmp_path,
        [
            {
                "id": "a1",
                "timestamp": "2026-12-20T09:00:00+00:00",
                "session": "weird: session",
                "title": 'He said "hi": yes',
                "text": "body",
                "tags": ["a: b"],
            },
        ],
    )
    vault = tmp_path / "vault"
    result = _run(tmp_path, "export", "--format", "obsidian", "--out", str(vault))
    assert result.returncode == 0, result.stderr
    note = next(vault.glob("*.md")).read_text(encoding="utf-8")
    assert 'title: "He said \\"hi\\": yes"' in note
    assert 'session: "weird: session"' in note
    assert '  - "a: b"' in note


def test_export_obsidian_respects_tag_filter_and_rejects_columns(tmp_path):
    _write_store(
        tmp_path,
        [
            {
                "id": "a1",
                "timestamp": "2026-12-20T09:00:00+00:00",
                "session": "s",
                "text": "keep",
                "tags": ["bug"],
            },
            {
                "id": "b2",
                "timestamp": "2026-12-20T10:00:00+00:00",
                "session": "s",
                "text": "drop",
                "tags": ["ui"],
            },
        ],
    )
    vault = tmp_path / "vault"
    result = _run(tmp_path, "export", "--format", "obsidian", "--out", str(vault), "--tag", "bug")
    assert result.returncode == 0, result.stderr
    assert [p.name for p in vault.glob("*.md")] == ["keep-a1.md"]

    result = _run(
        tmp_path, "export", "--format", "obsidian", "--out", str(vault), "--columns", "text"
    )
    assert result.returncode == 2
    assert "--columns only works with --format csv" in result.stderr
