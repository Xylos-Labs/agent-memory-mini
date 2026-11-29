from datetime import datetime, timedelta, timezone

from agent_memory.summary import summarise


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


def test_summary_empty_store_has_no_days():
    assert summarise([])["by_day"] == {}
