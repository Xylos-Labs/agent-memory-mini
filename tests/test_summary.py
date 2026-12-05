from datetime import datetime, timedelta, timezone

from agent_memory.summary import count_tags, summarise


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
