"""summary --tag without --smart (#499)."""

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


def _seed(tmp_path):
    assert _run(tmp_path, "remember", "a", "--tags", "bug", "--session", "work").returncode == 0
    assert (
        _run(tmp_path, "remember", "b", "--tags", "Bug,docs", "--session", "work").returncode == 0
    )
    assert _run(tmp_path, "remember", "c", "--tags", "copy", "--session", "home").returncode == 0


def test_summary_tag_filters_counts_and_latest(tmp_path):
    _seed(tmp_path)
    r = _run(tmp_path, "summary", "--tag", "bug", "--days", "7")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["total"] == 2
    assert out["recent"] == 2
    assert out["by_tag"] == {"bug": 2, "docs": 1}
    assert out["by_session"] == {"work": 2}
    assert [note["text"] for note in out["latest"]] == ["b", "a"]


def test_summary_tag_is_case_and_space_insensitive(tmp_path):
    _seed(tmp_path)
    r = _run(tmp_path, "summary", "--tag", "  BUG ", "--days", "7")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["total"] == 2


def test_summary_without_tag_is_unchanged(tmp_path):
    _seed(tmp_path)
    r = _run(tmp_path, "summary", "--days", "7")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["total"] == 3
    assert out["by_tag"] == {"bug": 2, "copy": 1, "docs": 1}


def test_summary_tag_with_no_matches_is_empty(tmp_path):
    _seed(tmp_path)
    r = _run(tmp_path, "summary", "--tag", "missing", "--format", "markdown")
    assert r.returncode == 0, r.stderr
    assert "Total: 0" in r.stdout


def test_summary_tag_works_with_format_csv_and_markdown(tmp_path):
    _seed(tmp_path)
    csv_out = _run(tmp_path, "summary", "--tag", "bug", "--days", "7", "--format", "csv")
    assert csv_out.returncode == 0, csv_out.stderr
    assert '"total","a",0' not in csv_out.stdout
    assert '"total","total",2' in csv_out.stdout
    md_out = _run(tmp_path, "summary", "--tag", "bug", "--days", "7", "--format", "markdown")
    assert md_out.returncode == 0, md_out.stderr
    assert "Total: 2" in md_out.stdout


def test_summary_tag_with_smart_still_filters(tmp_path):
    _seed(tmp_path)
    r = _run(tmp_path, "summary", "--smart", "--tag", "bug", "--days", "7")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert [note["text"] for note in out["notes"]] == ["a", "b"] or {
        note["text"] for note in out["notes"]
    } == {"a", "b"}


def test_summary_empty_tag_is_rejected(tmp_path):
    _seed(tmp_path)
    r = _run(tmp_path, "summary", "--tag", "   ")
    assert r.returncode == 2
    assert "--tag must not be empty" in r.stderr


def test_summary_limit_still_needs_smart(tmp_path):
    _seed(tmp_path)
    r = _run(tmp_path, "summary", "--limit", "2")
    assert r.returncode == 2
    assert "--limit needs --smart" in r.stderr
