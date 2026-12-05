"""Markdown handoff brief for the next agent session.

`render_handoff` turns the notes in a window into one markdown file the
next session can read first: recent decisions, notes grouped by session,
top tags, and any unresolved `resolve` ambiguities. It never invents
content: every line comes from a stored note, and an empty window gives a
clear empty brief instead of an error.
"""

from collections import Counter
from datetime import datetime, timezone

from . import resolve as resolve_mod
from . import summary as summary_mod

TOP_TAGS = 10


def _record_time(record: dict) -> datetime:
    try:
        return summary_mod._record_timestamp(record)
    except (ValueError, TypeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _note_line(record: dict) -> str:
    day = summary_mod._utc_day(_record_time(record))
    text = _one_line(record.get("text", ""))
    tags = record.get("tags", [])
    suffix = f" (tags: {', '.join(tags)})" if tags else ""
    return f"- {day}: {text}{suffix}"


def _decision_line(record: dict) -> str:
    day = summary_mod._utc_day(_record_time(record))
    scope = str(record.get("scope") or "all").strip().lower()
    return (
        f"- `{record.get('policy_key', '')}` ({scope}): "
        f"{_one_line(record.get('text', ''))} "
        f"[{day}, session {record.get('session', 'default')}, "
        f"id {record.get('id', '')}]"
    )


def _find_ambiguities(records: list) -> list:
    """Return one entry per policy key `resolve` reports as ambiguous.

    A key is checked for every scope its notes use, plus the universal
    scope, so a conflict between an `all` note and a `mobile` note is
    caught when the question is about mobile. Superseded notes are
    already ignored by `resolve`. The same key is reported once even if
    it is ambiguous under more than one scope.
    """
    keys: dict[str, set] = {}
    for record in records:
        key = record.get("policy_key")
        if not key:
            continue
        scope = str(record.get("scope") or "all").strip().lower()
        keys.setdefault(key, set()).add(scope)
    found = []
    seen = set()
    for key in sorted(keys):
        for scope in sorted({"all"} | keys[key]):
            result = resolve_mod.resolve(records, key, scope=scope)
            if result.get("status") != "ambiguous":
                continue
            candidate_ids = tuple(sorted(c.get("id", "") for c in result.get("candidates", [])))
            if (key, candidate_ids) in seen:
                continue
            seen.add((key, candidate_ids))
            found.append({"policy_key": key, "scope": scope, "candidates": result["candidates"]})
    return found


def render_handoff(records: list, days: int = 7) -> str:
    """Render a markdown handoff brief for notes from the last `days` days."""
    recent = summary_mod.recent_records(records, days)
    day_word = "day" if days == 1 else "days"
    lines = ["# Agent handoff", ""]
    if not recent:
        lines.append(f"No notes recorded in the last {days} {day_word}.")
        lines.append("")
        lines.append("## Recent decisions")
        lines.append("")
        lines.append(f"No decisions recorded in the last {days} {day_word}.")
        lines.append("")
        lines.append("## Notes by session")
        lines.append("")
        lines.append(f"No notes recorded in the last {days} {day_word}.")
        lines.append("")
        lines.append("## Top tags")
        lines.append("")
        lines.append(f"No tags recorded in the last {days} {day_word}.")
        lines.append("")
        lines.append("## Unresolved ambiguities")
        lines.append("")
        lines.append(f"No unresolved ambiguities in the last {days} {day_word}.")
        lines.append("")
        return "\n".join(lines)

    sessions = {r.get("session", "default") for r in recent}
    session_word = "session" if len(sessions) == 1 else "sessions"
    note_word = "note" if len(recent) == 1 else "notes"
    lines.append(
        f"Covers the last {days} {day_word}: {len(recent)} {note_word} "
        f"from {len(sessions)} {session_word}."
    )
    lines.append("")

    decisions = [r for r in recent if r.get("policy_key")]
    decisions.sort(key=_record_time, reverse=True)
    lines.append("## Recent decisions")
    lines.append("")
    if decisions:
        lines.extend(_decision_line(r) for r in decisions)
    else:
        lines.append(f"No decisions recorded in the last {days} {day_word}.")
    lines.append("")

    lines.append("## Notes by session")
    lines.append("")
    grouped: dict[str, list] = {}
    for record in recent:
        grouped.setdefault(record.get("session", "default"), []).append(record)
    for session in sorted(grouped, key=lambda s: (-len(grouped[s]), s)):
        count = len(grouped[session])
        noun = "note" if count == 1 else "notes"
        lines.append(f"### {session} ({count} {noun})")
        lines.append("")
        notes = sorted(grouped[session], key=_record_time, reverse=True)
        lines.extend(_note_line(r) for r in notes)
        lines.append("")

    lines.append("## Top tags")
    lines.append("")
    tag_counts = Counter(
        t.strip().lower()
        for r in recent
        for t in r.get("tags", [])
        if isinstance(t, str) and t.strip()
    )
    top = sorted(tag_counts.items(), key=lambda item: (-item[1], item[0]))[:TOP_TAGS]
    if top:
        for tag, count in top:
            noun = "note" if count == 1 else "notes"
            lines.append(f"- `{tag}`: {count} {noun}")
    else:
        lines.append(f"No tags recorded in the last {days} {day_word}.")
    lines.append("")

    lines.append("## Unresolved ambiguities")
    lines.append("")
    ambiguities = _find_ambiguities(recent)
    if ambiguities:
        for entry in ambiguities:
            lines.append(f"- `{entry['policy_key']}` (scope {entry['scope']}):")
            for candidate in entry["candidates"]:
                lines.append(
                    f"  - {_one_line(candidate.get('text', ''))} [id {candidate.get('id', '')}]"
                )
    else:
        lines.append(f"No unresolved ambiguities in the last {days} {day_word}.")
    lines.append("")
    return "\n".join(lines)
