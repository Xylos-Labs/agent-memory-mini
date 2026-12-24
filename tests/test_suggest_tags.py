"""remember --suggest-tags: auto-tag suggestion from note text (#280)."""

import json
import os
import subprocess
import sys

from agent_memory.search import suggest_tags

RECORDS = [
    {"id": "a1", "text": "login session token expired for mobile users", "tags": ["auth"]},
    {"id": "a2", "text": "auth cookie refresh after login failure", "tags": ["auth", "bug"]},
    {"id": "b1", "text": "database migration for billing tables and invoices", "tags": ["db"]},
    {"id": "b2", "text": "postgres index rebuild on the billing database", "tags": ["db"]},
]


def _run(tmp_path, *args):
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", "--store", str(tmp_path / "memory.jsonl"), *args],
        capture_output=True,
        text=True,
        cwd=".",
        env=dict(os.environ),
        check=False,
    )


def _remember(tmp_path, text, *extra):
    result = _run(tmp_path, "remember", text, *extra)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _count(tmp_path):
    result = _run(tmp_path, "count")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["count"]


def test_suggestions_come_from_existing_tags_ranked_by_relevance():
    suggestions = suggest_tags(RECORDS, "login token session problem")
    assert suggestions[0]["tag"] == "auth"
    assert {item["tag"] for item in suggestions} <= {"auth", "bug", "db"}
    assert all(item["score"] > 0 for item in suggestions)


def test_suggestions_are_deterministic_with_limit_and_exclude():
    first = suggest_tags(RECORDS, "login database billing token", limit=2)
    second = suggest_tags(list(RECORDS), "login database billing token", limit=2)
    assert first == second
    assert len(first) <= 2
    excluded = suggest_tags(RECORDS, "login token session", exclude=["auth"])
    assert "auth" not in {item["tag"] for item in excluded}


def test_suggestions_empty_store_and_irrelevant_text():
    assert suggest_tags([], "login token") == []
    assert suggest_tags([{"id": "x", "text": "login token", "tags": []}], "login") == []
    assert suggest_tags(RECORDS, "zebra xylophone quokka") == []


def test_cli_suggest_tags_saves_nothing(tmp_path):
    _remember(tmp_path, "login session token expired", "--tags", "auth")
    _remember(tmp_path, "database migration billing tables", "--tags", "db")
    result = _run(tmp_path, "remember", "login token refresh issue", "--suggest-tags")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["saved"] is False
    assert payload["suggested_tags"][0]["tag"] == "auth"
    assert "Nothing was saved" in payload["message"]
    assert _count(tmp_path) == 2


def test_cli_apply_suggested_tags_saves_with_tags(tmp_path):
    _remember(tmp_path, "login session token expired", "--tags", "auth")
    _remember(tmp_path, "database migration billing tables", "--tags", "db")
    result = _run(
        tmp_path,
        "remember",
        "login token refresh issue",
        "--suggest-tags",
        "--apply-suggested-tags",
        "--tags",
        "urgent",
    )
    assert result.returncode == 0, result.stderr
    record = json.loads(result.stdout)
    assert "auth" in record["tags"]
    assert "urgent" in record["tags"]
    assert "Applied suggested tags" in result.stderr
    assert _count(tmp_path) == 3


def test_cli_suggest_tags_empty_store_exits_zero(tmp_path):
    result = _run(tmp_path, "remember", "login token issue", "--suggest-tags")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["suggested_tags"] == []
    assert payload["saved"] is False
    assert "no tagged notes" in payload["message"]
    assert _count(tmp_path) == 0


def test_cli_apply_without_suggest_and_bad_limit_fail(tmp_path):
    result = _run(tmp_path, "remember", "login issue", "--apply-suggested-tags")
    assert result.returncode == 2
    assert "--suggest-tags" in result.stderr
    bad = _run(tmp_path, "remember", "login issue", "--suggest-tags", "--suggest-tags-limit", "0")
    assert bad.returncode == 2
    assert "--suggest-tags-limit" in bad.stderr
    assert _count(tmp_path) == 0
