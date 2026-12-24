"""Extractive summary: counts only, no LLM, no invented content.

Returns counts by tag, session, and UTC day, total notes, and the newest notes.
"""

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from itertools import islice


def _record_timestamp(record: dict) -> datetime:
    return datetime.fromisoformat(str(record.get("timestamp", "")).replace("Z", "+00:00"))


def _utc_day(timestamp: datetime) -> str:
    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(timezone.utc)
    return timestamp.date().isoformat()


def filter_by_date(records: list, after: date | None, before: date | None) -> list:
    """Keep records whose UTC day is within [after, before], inclusive."""
    if after is None and before is None:
        return records

    def _in_range(record):
        day = date.fromisoformat(_utc_day(_record_timestamp(record)))
        return (after is None or day >= after) and (before is None or day <= before)

    return [r for r in records if _in_range(r)]


def filter_by_tags(records: list, tags_arg) -> list:
    """Keep only records having every listed tag (case-insensitive)."""
    wanted = {t.strip().lower() for t in (tags_arg or "").split(",") if t.strip()}
    if not wanted:
        return records
    return [r for r in records if wanted <= {t.lower() for t in r.get("tags", [])}]


def filter_by_tags_any(records: list, tags_arg) -> list:
    """Keep only records having at least one of the listed tags (case-insensitive)."""
    wanted = {t.strip().lower() for t in (tags_arg or "").split(",") if t.strip()}
    if not wanted:
        return records
    return [r for r in records if wanted & {t.lower() for t in r.get("tags", [])}]


def recent_records(records: list, days: int) -> list:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days) if days else None
    recent = []
    for r in records:
        try:
            ts = _record_timestamp(r)
        except ValueError:
            continue
        if cutoff is None or ts >= cutoff:
            recent.append(r)
    return recent


def count_sessions(records: list) -> dict[str, int]:
    return dict(Counter(r.get("session", "default") for r in records).most_common())


def record_session(record: dict) -> str:
    """Effective session name for *record* (missing or blank means default)."""
    session = record.get("session")
    return session if isinstance(session, str) and session else "default"


def session_prune_candidates(
    records: list,
    *,
    older_than_days: int | None = None,
    empty: bool = False,
    current_session: str | None = None,
    known_sessions=(),
    now: datetime | None = None,
) -> tuple[list[dict], str | None]:
    """Sessions that `sessions prune` would delete, plus a protected name.

    Exactly one selector applies: *empty* keeps only sessions with zero
    notes, *older_than_days* keeps only sessions whose newest note is
    strictly older than that many days. Sessions are derived from notes,
    so a zero-note session only exists when named in *known_sessions*
    (for example the config file session). A session holding a note with
    an unparseable timestamp is never age-pruned: its age cannot be
    proven. The *current_session*, when it would otherwise match, is
    left out of the candidates and returned as the second value so the
    caller can say it was kept. Candidates are sorted by session name;
    each is {"session": name, "count": notes, "newest": datetime | None}.
    """
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    grouped: dict[str, dict] = {}
    for name in known_sessions:
        if isinstance(name, str) and name:
            grouped.setdefault(name, {"session": name, "count": 0, "newest": None, "bad": False})
    for record in records:
        name = record_session(record)
        entry = grouped.setdefault(
            name, {"session": name, "count": 0, "newest": None, "bad": False}
        )
        entry["count"] += 1
        try:
            stamp = _record_timestamp(record)
        except ValueError:
            entry["bad"] = True
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if entry["newest"] is None or stamp > entry["newest"]:
            entry["newest"] = stamp
    cutoff = moment - timedelta(days=older_than_days) if older_than_days is not None else None
    candidates = []
    protected = None
    for name in sorted(grouped):
        entry = grouped[name]
        if empty:
            matches = entry["count"] == 0
        elif cutoff is not None:
            matches = (
                entry["count"] > 0
                and not entry["bad"]
                and entry["newest"] is not None
                and entry["newest"] < cutoff
            )
        else:
            matches = False
        if not matches:
            continue
        if current_session is not None and name == current_session:
            protected = name
            continue
        candidates.append({"session": name, "count": entry["count"], "newest": entry["newest"]})
    return candidates, protected


def count_tags(records: list) -> dict[str, int]:
    """Count notes per tag, merging case and spacing variants ("Bug", " bug ")."""
    return dict(
        Counter(
            t.strip().lower()
            for r in records
            for t in r.get("tags", [])
            if isinstance(t, str) and t.strip()
        ).most_common()
    )


def _one_line(text: str) -> str:
    """Collapse *text* to a single line, for a Markdown bullet."""
    return " ".join(str(text or "").split())


def render_markdown(summary: dict) -> str:
    """Render a `summarise` dict as Markdown headings and bullet lists.

    The same counts the JSON output carries: total, recent, by tag, by
    session and by UTC day, plus the newest notes. Empty sections print
    a single "- none" bullet so the shape stays stable.
    """

    def _section(lines: list, heading: str, counts: dict) -> None:
        lines.append(f"## {heading}")
        lines.append("")
        if counts:
            lines.extend(f"- {key}: {value}" for key, value in counts.items())
        else:
            lines.append("- none")
        lines.append("")

    lines = [f"# Summary (last {summary.get('days', 7)} days)", ""]
    lines.append(f"Total: {summary.get('total', 0)}")
    lines.append(f"Recent: {summary.get('recent', 0)}")
    lines.append("")
    _section(lines, "By tag", summary.get("by_tag", {}))
    _section(lines, "By session", summary.get("by_session", {}))
    _section(lines, "By day", summary.get("by_day", {}))
    lines.append("## Latest")
    lines.append("")
    latest = summary.get("latest", [])
    if latest:
        for note in latest:
            tags = ", ".join(note.get("tags", []))
            suffix = f" [{tags}]" if tags else ""
            lines.append(
                f"- {note.get('timestamp', '')} ({note.get('session', 'default')}) "
                f"{_one_line(note.get('text', ''))}{suffix}"
            )
    else:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def _stats_timestamp(record: dict) -> datetime | None:
    """Aware UTC timestamp for *record*, or None when it does not parse.

    A naive timestamp is read as UTC, matching how the store writes and
    repairs timestamps, so naive and aware notes can be compared.
    """
    try:
        stamp = _record_timestamp(record)
    except (TypeError, ValueError):
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _stats_counted(records: list, days: int | None, now: datetime | None) -> list:
    """Records `store_stats` counts: all, or those inside the *days* window."""
    if days is None:
        return list(records)
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    cutoff = moment - timedelta(days=days)
    return [
        record
        for record in records
        if (stamp := _stats_timestamp(record)) is not None and stamp >= cutoff
    ]


def count_untagged(records: list, days: int | None = None, now: datetime | None = None) -> int:
    """Notes with no usable tag, over the same window `store_stats` counts."""
    return sum(
        1
        for record in _stats_counted(records, days, now)
        if not any(isinstance(tag, str) and tag.strip() for tag in record.get("tags", []))
    )


def store_stats(
    records: list,
    days: int | None = None,
    store_size_bytes: int = 0,
    now: datetime | None = None,
    top: int | None = None,
) -> dict:
    """Store-wide insights for `agent-memory stats`.

    Counts cover every record, or only notes timestamped in the last
    *days* days when *days* is given (the same inclusive lower bound as
    `list --days`: a note exactly that old counts, and so does a
    future-dated note; a note whose timestamp does not parse cannot be
    placed in the window, so it is left out). *store_size_bytes* is the
    size of the whole store file and is never narrowed by *days*.
    Decision notes are those carrying a non-empty `policy_key`. The
    oldest and newest values are UTC ISO timestamps, or None when no
    counted note has a parseable timestamp. *top* limits only the ranked
    breakdowns. The omitted counts are summed separately under `other`.
    """
    counted = _stats_counted(records, days, now)
    by_session = dict(
        sorted(
            Counter(record_session(record) for record in counted).items(),
            key=lambda item: (-item[1], item[0]),
        )
    )
    by_tag = dict(sorted(count_tags(counted).items(), key=lambda item: (-item[1], item[0])))
    stamps = [stamp for record in counted if (stamp := _stats_timestamp(record)) is not None]
    result = {
        "days": days,
        "total_notes": len(counted),
        "sessions": len(by_session),
        "tags": len(by_tag),
        "decision_notes": sum(
            1
            for record in counted
            if isinstance(record.get("policy_key"), str) and record["policy_key"].strip()
        ),
        "oldest": min(stamps).isoformat() if stamps else None,
        "newest": max(stamps).isoformat() if stamps else None,
        "store_size_bytes": store_size_bytes,
        "by_session": by_session,
        "by_tag": by_tag,
        "notes_per_day": dict(sorted(Counter(_utc_day(stamp) for stamp in stamps).items())),
    }
    if top is not None:
        # Keep the remainder separate: "other" is a valid tag or session name.
        other = {}
        for key, counts in (("by_session", by_session), ("by_tag", by_tag)):
            entries = iter(counts.items())
            result[key] = dict(islice(entries, min(top, len(counts))))
            other[key] = sum(count for _, count in entries)
        result["other"] = other
    return result


def summarise(records: list, days: int = 7, top: int | None = None) -> dict:
    recent = recent_records(records, days)
    tag_counts = Counter(
        t.strip().lower()
        for r in recent
        for t in r.get("tags", [])
        if isinstance(t, str) and t.strip()
    )
    session_counts = count_sessions(recent)
    if top is not None:
        session_counts = dict(list(session_counts.items())[:top])
    return {
        "days": days,
        "total": len(records),
        "recent": len(recent),
        "by_tag": dict(tag_counts.most_common(top)),
        "by_session": session_counts,
        "latest": recent[-5:][::-1],
        "by_day": dict(Counter(_utc_day(_record_timestamp(r)) for r in recent)),
    }
