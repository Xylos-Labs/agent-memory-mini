from datetime import datetime, timedelta, timezone

import pytest

from agent_memory.summary import (
    count_tags,
    render_markdown,
    session_prune_candidates,
    summarise,
)


def test_render_markdown_matches_issue_example():
    summary = {
        "days": 7,
        "total": 12,
        "recent": 12,
        "by_tag": {"bug": 5},
        "by_session": {"default": 12},
        "by_day": {"2026-12-05": 12},
        "latest": [
            {
                "timestamp": "2026-12-05T10:00:00+00:00",
                "session": "default",
                "text": "fixed login bug",
                "tags": ["bug"],
            }
        ],
    }
    out = render_markdown(summary)
    assert out.startswith("# Summary (last 7 days)\n")
    assert "Total: 12" in out
    assert "Recent: 12" in out
    assert "## By tag\n\n- bug: 5" in out
    assert "## By session\n\n- default: 12" in out
    assert "## By day\n\n- 2026-12-05: 12" in out
    assert "- 2026-12-05T10:00:00+00:00 (default) fixed login bug [bug]" in out
    assert out.endswith("\n")


def test_render_markdown_empty_summary():
    out = render_markdown(summarise([]))
    assert out.startswith("# Summary (last 7 days)\n")
    assert "Total: 0" in out
    assert "## By tag\n\n- none" in out
    assert "## By session\n\n- none" in out
    assert "## By day\n\n- none" in out
    assert "## Latest\n\n- none" in out


def test_render_markdown_collapses_multiline_note_text():
    summary = summarise(
        [
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "session": "work",
                "text": "first line\nsecond line",
                "tags": [],
            }
        ],
        days=7,
    )
    out = render_markdown(summary)
    assert "first line second line" in out
    assert "second line\n- " not in out


@pytest.mark.parametrize("days", [1, 30])
def test_render_markdown_uses_summary_days(days):
    assert render_markdown(summarise([], days=days)).startswith(f"# Summary (last {days} days)\n")


def test_summary_counts_recent_notes_by_utc_day():
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=2) + timedelta(minutes=30)
    second = today - timedelta(days=1)
    western = timezone(timedelta(hours=-2))
    notes = [
        {"timestamp": (today - timedelta(days=15)).isoformat()},
        {"timestamp": first.astimezone(western).isoformat()},
        {"timestamp": (first + timedelta(hours=2)).isoformat()},
        {"timestamp": second.isoformat()},
    ]

    assert summarise(notes, days=7)["by_day"] == {
        first.date().isoformat(): 2,
        second.date().isoformat(): 1,
    }


def test_count_tags_merges_case_and_spacing_variants():
    notes = [
        {"tags": ["Bug", "auth"]},
        {"tags": [" bug ", "AUTH", ""]},
    ]
    assert count_tags(notes) == {"bug": 2, "auth": 2}


def test_summary_empty_store_has_no_days():
    assert summarise([])["by_day"] == {}


def test_summarise_top_limits_tag_and_session_counts():
    today = datetime.now(timezone.utc).isoformat()
    notes = [
        {"timestamp": today, "session": "work", "tags": ["bug", "auth"]},
        {"timestamp": today, "session": "work", "tags": ["bug"]},
        {"timestamp": today, "session": "home", "tags": ["copy"]},
        {"timestamp": today, "session": "other", "tags": ["docs"]},
    ]
    out = summarise(notes, days=7, top=2)
    assert list(out["by_tag"].items()) == [("bug", 2), ("auth", 1)]
    assert list(out["by_session"].items()) == [("work", 2), ("home", 1)]
    assert list(summarise(notes, days=7)["by_tag"]) == ["bug", "auth", "copy", "docs"]


def _prune_note(session, when):
    return {"timestamp": when.isoformat(), "session": session, "text": "x", "tags": []}


def test_session_prune_age_boundary_is_strict():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    notes = [
        _prune_note("exactly", now - timedelta(days=30)),
        _prune_note("just-over", now - timedelta(days=30, seconds=1)),
        _prune_note("future", now + timedelta(days=1)),
        _prune_note("mixed", now - timedelta(days=90)),
        _prune_note("mixed", now - timedelta(days=1)),
    ]
    candidates, protected = session_prune_candidates(notes, older_than_days=30, now=now)
    assert [c["session"] for c in candidates] == ["just-over"]
    assert protected is None


def test_session_prune_keeps_unparseable_timestamps():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    notes = [
        _prune_note("stale", now - timedelta(days=45)),
        {"timestamp": "not-a-date", "session": "stale", "text": "x", "tags": []},
    ]
    candidates, _ = session_prune_candidates(notes, older_than_days=30, now=now)
    assert candidates == []


def test_session_prune_empty_only_zero_note_sessions():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    notes = [_prune_note("auth", now - timedelta(days=90))]
    candidates, protected = session_prune_candidates(
        notes, empty=True, known_sessions=["spike", "auth"], now=now
    )
    assert candidates == [{"session": "spike", "count": 0, "newest": None}]
    assert protected is None


def test_session_prune_current_session_is_protected():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    notes = [
        _prune_note("current", now - timedelta(days=45)),
        _prune_note("other", now - timedelta(days=45)),
    ]
    candidates, protected = session_prune_candidates(
        notes, older_than_days=30, current_session="current", now=now
    )
    assert [c["session"] for c in candidates] == ["other"]
    assert protected == "current"
