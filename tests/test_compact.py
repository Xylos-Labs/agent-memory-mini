"""Tests for `compact`: dry-run, summary content, archive behaviour."""

import json
import subprocess
import sys
from datetime import date

from agent_memory import compact as compact_mod


def _note(note_id, text, day, session="default", tags=None):
    return {
        "id": note_id,
        "timestamp": f"{day}T10:00:00+00:00",
        "recorded_at": f"{day}T10:00:00+00:00",
        "session": session,
        "text": text,
        "tags": tags or [],
    }


def _seed(tmp_path, notes):
    store = tmp_path / "memory.jsonl"
    store.write_text("".join(json.dumps(n) + "\n" for n in notes), encoding="utf-8")
    return store


def _load(store):
    return [json.loads(line) for line in store.read_text(encoding="utf-8").splitlines() if line]


def _run(tmp_path, *args, store_path=None):
    store = store_path or tmp_path / "memory.jsonl"
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(store), *args],
        capture_output=True,
        text=True,
        cwd=".",
        check=False,
    )


BEFORE = date(2026, 1, 1)


def test_old_records_strictly_before():
    notes = [
        _note("aaaa0001", "old", "2025-12-31"),
        _note("aaaa0002", "boundary", "2026-01-01"),
        _note("aaaa0003", "new", "2026-01-02"),
        {
            "id": "aaaa0004",
            "timestamp": "not-a-date",
            "session": "default",
            "text": "bad",
            "tags": [],
        },
    ]
    assert [r["id"] for r in compact_mod.old_records(notes, BEFORE)] == ["aaaa0001"]


def test_group_records_by_session():
    notes = [
        _note("aaaa0001", "one", "2025-12-01", session="work"),
        _note("aaaa0002", "two", "2025-12-02", session="work"),
        _note("aaaa0003", "three", "2025-12-03", session="home"),
    ]
    groups = compact_mod.group_records(notes, "session")
    assert list(groups) == ["work", "home"]
    assert [r["id"] for r in groups["work"]] == ["aaaa0001", "aaaa0002"]


def test_group_records_by_tag():
    notes = [
        _note("aaaa0001", "one", "2025-12-01", tags=["bug", "auth"]),
        _note("aaaa0002", "two", "2025-12-02", tags=[]),
    ]
    groups = compact_mod.group_records(notes, "tag")
    assert list(groups) == ["bug", "auth", "(untagged)"]
    assert [r["id"] for r in groups["bug"]] == ["aaaa0001"]
    assert [r["id"] for r in groups["auth"]] == ["aaaa0001"]
    assert [r["id"] for r in groups["(untagged)"]] == ["aaaa0002"]


def test_group_records_by_tag_normalizes_case_and_spacing():
    notes = [
        _note("aaaa0001", "one", "2025-12-01", tags=["Bug", " AUTH "]),
        _note("aaaa0002", "two", "2025-12-02", tags=[" bug "]),
    ]
    groups = compact_mod.group_records(notes, "tag")
    assert list(groups) == ["bug", "auth"]
    assert [r["id"] for r in groups["bug"]] == ["aaaa0001", "aaaa0002"]


def test_build_summary_text_records_source_ids():
    notes = [
        _note("aaaa0001", "fixed login bug", "2025-12-01"),
        _note("aaaa0002", "auth review", "2025-12-31"),
    ]
    text = compact_mod.build_summary_text("work", "session", notes, BEFORE)
    assert "aaaa0001" in text and "aaaa0002" in text
    assert "work" in text and "2 notes" in text
    assert "2025-12-01 to 2025-12-31" in text
    assert "fixed login bug" in text and "auth review" in text


def test_archive_records_dedupes_by_id(tmp_path):
    archive = tmp_path / "memory.archive.jsonl"
    notes = [_note("aaaa0001", "one", "2025-12-01"), _note("aaaa0002", "two", "2025-12-02")]
    assert compact_mod.archive_records(archive, notes) == 2
    assert compact_mod.archive_records(archive, notes) == 0
    assert len(_load(archive)) == 2


def test_compact_dry_run_changes_nothing(tmp_path):
    notes = [
        _note("aaaa0001", "fixed login bug", "2025-12-01", session="work", tags=["bug"]),
        _note("aaaa0002", "auth review", "2025-12-02", session="work", tags=["auth"]),
        _note("aaaa0003", "fresh note", "2026-02-01", session="work"),
    ]
    store = _seed(tmp_path, notes)
    before = store.read_bytes()

    result = _run(tmp_path, "compact", "--before", "2026-01-01", "--dry-run")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["dry_run"] is True
    assert report["summaries_created"] == 0
    assert report["archived"] == 0
    assert report["would_archive_count"] == 2
    assert report["would_archive_ids"] == ["aaaa0001", "aaaa0002"]
    assert report["deleted_originals"] is False
    assert report["would_delete_originals"] is False
    assert report["would_delete_originals_count"] == 0
    assert report["would_delete_originals_ids"] == []
    assert report["groups"] == [
        {
            "group": "work",
            "count": 2,
            "source_ids": ["aaaa0001", "aaaa0002"],
            "summary_id": None,
        }
    ]
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_compact_dry_run_no_matches(tmp_path):
    notes = [
        _note("aaaa0001", "boundary note", "2026-01-01", session="work"),
        _note("aaaa0002", "fresh note", "2026-02-01", session="work"),
    ]
    store = _seed(tmp_path, notes)
    before = store.read_bytes()

    result = _run(tmp_path, "compact", "--before", "2026-01-01", "--dry-run", "--delete-originals")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["dry_run"] is True
    assert report["groups"] == []
    assert report["summaries_created"] == 0
    assert report["archived"] == 0
    assert report["would_archive_count"] == 0
    assert report["would_archive_ids"] == []
    assert report["deleted_originals"] is False
    assert report["would_delete_originals"] is False
    assert report["would_delete_originals_count"] == 0
    assert report["would_delete_originals_ids"] == []
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_compact_dry_run_delete_originals_previews_without_deleting(tmp_path):
    notes = [
        _note("aaaa0001", "fixed login bug", "2025-12-01", session="work", tags=["bug"]),
        _note("aaaa0002", "auth review", "2025-12-02", session="home", tags=["auth"]),
        _note("aaaa0003", "fresh note", "2026-02-01", session="work"),
    ]
    store = _seed(tmp_path, notes)
    before = store.read_bytes()

    result = _run(tmp_path, "compact", "--before", "2026-01-01", "--dry-run", "--delete-originals")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["dry_run"] is True
    assert report["summaries_created"] == 0
    assert report["archived"] == 0
    assert report["would_archive_count"] == 2
    assert report["would_archive_ids"] == ["aaaa0001", "aaaa0002"]
    assert report["deleted_originals"] is False
    assert report["would_delete_originals"] is True
    assert report["would_delete_originals_count"] == 2
    assert report["would_delete_originals_ids"] == ["aaaa0001", "aaaa0002"]
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_compact_dry_run_group_by_tag_flat_ids_count_each_note_once(tmp_path):
    notes = [
        _note("aaaa0001", "bug and auth", "2025-12-01", tags=["bug", "auth"]),
        _note("aaaa0002", "bug only", "2025-12-02", tags=["bug"]),
    ]
    store = _seed(tmp_path, notes)
    before = store.read_bytes()

    result = _run(
        tmp_path,
        "compact",
        "--before",
        "2026-01-01",
        "--group-by",
        "tag",
        "--dry-run",
        "--delete-originals",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    # aaaa0001 appears in both tag groups but once in the flat preview.
    assert [g["source_ids"] for g in report["groups"]] == [
        ["aaaa0001"],
        ["aaaa0001", "aaaa0002"],
    ]
    assert report["would_archive_count"] == 2
    assert report["would_archive_ids"] == ["aaaa0001", "aaaa0002"]
    assert report["would_delete_originals_count"] == 2
    assert report["would_delete_originals_ids"] == ["aaaa0001", "aaaa0002"]
    assert store.read_bytes() == before
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_compact_creates_summary_and_archives(tmp_path):
    notes = [
        _note("aaaa0001", "fixed login bug", "2025-12-01", session="work", tags=["bug"]),
        _note("aaaa0002", "auth review", "2025-12-02", session="work", tags=["auth"]),
        _note("aaaa0003", "fresh note", "2026-02-01", session="work"),
    ]
    store = _seed(tmp_path, notes)

    result = _run(tmp_path, "compact", "--before", "2026-01-01")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["summaries_created"] == 1
    assert report["archived"] == 2
    assert report["deleted_originals"] is False
    summary_id = report["groups"][0]["summary_id"]
    assert summary_id not in ("aaaa0001", "aaaa0002", "aaaa0003")

    records = _load(store)
    assert len(records) == 4
    summary = next(r for r in records if r["id"] == summary_id)
    assert summary["session"] == "work"
    assert summary["tags"] == ["auth", "bug", "compacted"]
    assert summary["compacted_from"] == ["aaaa0001", "aaaa0002"]
    assert summary["compacted_before"] == "2026-01-01"
    assert "aaaa0001" in summary["text"] and "aaaa0002" in summary["text"]
    assert "fixed login bug" in summary["text"]
    # Originals are preserved in the store by default.
    assert {r["id"] for r in records} >= {"aaaa0001", "aaaa0002", "aaaa0003"}

    archive = tmp_path / "memory.archive.jsonl"
    assert [r["id"] for r in _load(archive)] == ["aaaa0001", "aaaa0002"]


def test_compact_delete_originals_removes_from_store_keeps_archive(tmp_path):
    notes = [
        _note("aaaa0001", "old one", "2025-12-01", session="work"),
        _note("aaaa0002", "fresh one", "2026-02-01", session="work"),
    ]
    store = _seed(tmp_path, notes)

    result = _run(tmp_path, "compact", "--before", "2026-01-01", "--delete-originals")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["deleted_originals"] is True
    assert report["archived"] == 1

    records = _load(store)
    assert {r["id"] for r in records} == {"aaaa0002", report["groups"][0]["summary_id"]}
    archive = tmp_path / "memory.archive.jsonl"
    assert [r["id"] for r in _load(archive)] == ["aaaa0001"]


def test_compact_group_by_tag(tmp_path):
    notes = [
        _note("aaaa0001", "bug one", "2025-12-01", tags=["bug"]),
        _note("aaaa0002", "bug two", "2025-12-02", tags=["bug", "auth"]),
    ]
    store = _seed(tmp_path, notes)

    result = _run(tmp_path, "compact", "--before", "2026-01-01", "--group-by", "tag")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["summaries_created"] == 2
    assert [g["group"] for g in report["groups"]] == ["bug", "auth"]
    assert report["groups"][0]["source_ids"] == ["aaaa0001", "aaaa0002"]
    assert report["groups"][1]["source_ids"] == ["aaaa0002"]
    assert len(_load(store)) == 4


def test_compact_empty_store(tmp_path):
    store = tmp_path / "memory.jsonl"
    store.touch()
    result = _run(tmp_path, "compact", "--before", "2026-01-01")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["groups"] == []
    assert report["summaries_created"] == 0
    assert report["archived"] == 0
    assert not (tmp_path / "memory.archive.jsonl").exists()


def test_compact_no_old_notes_creates_no_archive(tmp_path):
    store = _seed(tmp_path, [_note("aaaa0001", "fresh", "2026-02-01")])
    result = _run(tmp_path, "compact", "--before", "2026-01-01")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["summaries_created"] == 0
    assert not (tmp_path / "memory.archive.jsonl").exists()
    assert len(_load(store)) == 1


def test_compact_invalid_date(tmp_path):
    result = _run(tmp_path, "compact", "--before", "banana")
    assert result.returncode == 2
    assert "error" in result.stderr


def test_compact_missing_before(tmp_path):
    result = _run(tmp_path, "compact")
    assert result.returncode == 2
