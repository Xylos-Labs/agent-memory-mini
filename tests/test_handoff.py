"""Unit tests for the handoff brief renderer."""

import json
from datetime import datetime, timedelta, timezone

from agent_memory.handoff import render_handoff


def _note(
    record_id,
    text,
    age_days=1,
    session="work",
    tags=None,
    policy_key=None,
    scope=None,
    effective_from=None,
    recorded_at=None,
    supersedes=None,
):
    now = datetime.now(timezone.utc)
    record = {
        "id": record_id,
        "timestamp": (now - timedelta(days=age_days)).isoformat(),
        "recorded_at": recorded_at or (now - timedelta(days=age_days)).isoformat(),
        "session": session,
        "text": text,
        "tags": tags or [],
    }
    if policy_key:
        record["policy_key"] = policy_key
        record["scope"] = scope or "all"
        record["effective_from"] = effective_from or record["recorded_at"]
        if supersedes:
            record["supersedes"] = supersedes
    return record


def test_render_handoff_has_all_sections():
    records = [
        _note("aaaa0001", "use sqlite for the prototype", tags=["decision", "db"]),
        _note(
            "aaaa0002",
            "5",
            session="auth",
            tags=["decision", "auth"],
            policy_key="login.rate_limit",
            scope="all",
        ),
        _note("aaaa0003", "login page copy", session="auth", tags=["auth"]),
    ]
    brief = render_handoff(records, days=7)
    assert brief.startswith("# Agent handoff\n")
    assert "## Recent decisions" in brief
    assert "`login.rate_limit` (all): 5" in brief
    assert "## Notes by session" in brief
    assert "### work (1 note)" in brief
    assert "### auth (2 notes)" in brief
    assert "use sqlite for the prototype" in brief
    assert "## Top tags" in brief
    assert "`auth`: 2 notes" in brief
    assert "`decision`: 2 notes" in brief
    assert "## Unresolved ambiguities" in brief
    assert "No unresolved ambiguities in the last 7 days." in brief


def test_render_handoff_empty_store_is_a_brief_not_an_error():
    brief = render_handoff([], days=7)
    assert brief.startswith("# Agent handoff\n")
    assert "No notes recorded in the last 7 days." in brief
    for heading in (
        "## Recent decisions",
        "## Notes by session",
        "## Top tags",
        "## Unresolved ambiguities",
    ):
        assert heading in brief
    assert "No decisions recorded in the last 7 days." in brief
    assert "No tags recorded in the last 7 days." in brief
    assert "No unresolved ambiguities in the last 7 days." in brief


def test_render_handoff_days_window():
    records = [
        _note("aaaa0001", "old note", age_days=10),
        _note("aaaa0002", "recent note", age_days=1),
    ]
    assert "old note" not in render_handoff(records, days=7)
    assert "recent note" in render_handoff(records, days=7)
    brief = render_handoff(records, days=30)
    assert "old note" in brief
    assert "recent note" in brief


def test_render_handoff_days_one_uses_singular_day():
    brief = render_handoff([], days=1)
    assert "No notes recorded in the last 1 day." in brief
    assert "last 1 days" not in brief


def test_render_handoff_lists_ambiguous_decisions():
    first = _note(
        "aaaa0001",
        "5",
        policy_key="login.rate_limit",
        scope="all",
        effective_from="2026-12-01T00:00:00+00:00",
        recorded_at="2026-12-01T00:00:00+00:00",
    )
    second = _note(
        "aaaa0002",
        "3",
        policy_key="login.rate_limit",
        scope="mobile",
        effective_from="2026-12-01T00:00:00+00:00",
        recorded_at="2026-12-02T00:00:00+00:00",
    )
    brief = render_handoff([first, second], days=365)
    section = brief.split("## Unresolved ambiguities")[1]
    assert "`login.rate_limit`" in section
    assert "aaaa0001" in section
    assert "aaaa0002" in section
    assert "No unresolved ambiguities" not in section


def test_render_handoff_superseded_note_is_not_ambiguous():
    first = _note(
        "aaaa0001",
        "5",
        policy_key="login.rate_limit",
        scope="all",
        effective_from="2026-12-01T00:00:00+00:00",
        recorded_at="2026-12-01T00:00:00+00:00",
    )
    second = _note(
        "aaaa0002",
        "3",
        policy_key="login.rate_limit",
        scope="all",
        effective_from="2026-12-01T00:00:00+00:00",
        recorded_at="2026-12-02T00:00:00+00:00",
        supersedes="aaaa0001",
    )
    brief = render_handoff([first, second], days=365)
    assert "No unresolved ambiguities in the last 365 days." in brief


def test_render_handoff_resolved_decision_is_not_ambiguous():
    record = _note(
        "aaaa0001",
        "5",
        policy_key="login.rate_limit",
        scope="all",
        effective_from="2026-12-01T00:00:00+00:00",
        recorded_at="2026-12-01T00:00:00+00:00",
    )
    brief = render_handoff([record], days=365)
    assert "No unresolved ambiguities in the last 365 days." in brief


def test_render_handoff_json_round_trip_of_note_text():
    # Multi-line note text stays on one bullet line, so the brief is readable.
    record = _note("aaaa0001", "first line\nsecond line", tags=["bug"])
    brief = render_handoff([record], days=7)
    assert "- " in brief
    assert "first line second line" in brief
    assert json.dumps({"brief": brief})
