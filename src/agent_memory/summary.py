"""Extractive summary: counts only, no LLM, no invented content.

Returns counts by tag, session, and UTC day, total notes, and the newest notes.
"""

from collections import Counter
from datetime import date, datetime, timedelta, timezone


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
