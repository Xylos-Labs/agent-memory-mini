"""Consolidate one session's notes into durable consolidated notes.

Decision notes (those carrying a `policy_key`) are grouped by
(`policy_key`, `scope`): each group becomes one consolidated decision
note that keeps the group's policy key and scope, the latest source's
`effective_from` and `valid_until`, and supersedes that latest source,
so `resolve` answers with the consolidated note from that effective
date on instead of reporting the original and the copy as ambiguous.
Plain notes without decision fields become one plain consolidated note
for the session; no policy key is invented for them, so `resolve` is
unaffected.

Every consolidated note lists its source texts and ids in its text,
records the ids in a `consolidated_from` field, and carries the
`consolidated` tag. Notes that are already consolidated output are
never used as sources again.
"""

from datetime import datetime, timezone

from . import resolve as resolve_mod
from . import store as store_mod

_EARLIEST = datetime.min.replace(tzinfo=timezone.utc)


def _scope(record) -> str:
    return str(record.get("scope") or "all").strip().lower() or "all"


def _policy_key(record) -> str | None:
    key = record.get("policy_key")
    if isinstance(key, str) and key.strip():
        return key.strip()
    return None


def _effective_moment(record):
    moment = resolve_mod._record_moment(record, "effective_from")
    if moment is None:
        moment = resolve_mod._record_moment(record, "recorded_at", "timestamp")
    return moment or _EARLIEST


def _recorded_moment(record):
    return resolve_mod._record_moment(record, "recorded_at", "timestamp") or _EARLIEST


def _latest(notes: list) -> dict:
    """Source that decides the group's effective window.

    Latest `effective_from` wins (falling back to when the note was
    recorded), with the later recording breaking a tie, matching how
    `resolve` picks its winner.
    """
    return max(notes, key=lambda r: (_effective_moment(r), _recorded_moment(r)))


def _raw_moment(record, *fields) -> str | None:
    for field in fields:
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def build_text(session: str, notes: list, policy_key: str | None, scope: str | None) -> str:
    """Extractive consolidated text listing every source id and text."""
    source_ids = [str(r.get("id", "")) for r in notes]
    count = len(notes)
    noun = "note" if count == 1 else "notes"
    if policy_key:
        header = (
            f"Consolidated decision for {policy_key} (scope {scope}) "
            f"from session {session!r}: {count} {noun}."
        )
    else:
        header = f"Consolidated notes from session {session!r}: {count} {noun}."
    lines = [header, f"Sources: {', '.join(source_ids)}."]
    lines.extend(f"- {str(r.get('text', ''))}" for r in notes)
    return "\n".join(lines)


def plan_consolidation(records: list, session: str) -> list[dict]:
    """Plan the consolidated notes for *session*.

    Returns one plan per decision group (in first-appearance order),
    plus one plan for the plain notes when the session has any. Each
    plan carries the text, tags, source ids, and the decision fields
    to store (`policy_key`, `scope`, `effective_from`, `valid_until`,
    `supersedes`), with the decision fields None for plain notes.
    Already-consolidated notes in the session are not sources.
    """
    sources = [r for r in records if r.get("session") == session and not r.get("consolidated_from")]
    groups: dict[tuple, list] = {}
    plain: list = []
    for record in sources:
        key = _policy_key(record)
        if key is None:
            plain.append(record)
        else:
            groups.setdefault((key, _scope(record)), []).append(record)

    plans = []
    for (policy_key, scope), notes in groups.items():
        latest = _latest(notes)
        plans.append(
            {
                "policy_key": policy_key,
                "scope": scope,
                "effective_from": _raw_moment(latest, "effective_from", "recorded_at", "timestamp"),
                "valid_until": _raw_moment(latest, "valid_until"),
                "supersedes": str(latest.get("id", "")) or None,
                "source_ids": [str(r.get("id", "")) for r in notes],
                "text": build_text(session, notes, policy_key, scope),
                "tags": sorted(
                    {t for r in notes for t in store_mod.normalize_tags(r.get("tags", []))}
                    | {"consolidated"}
                ),
            }
        )
    if plain:
        plans.append(
            {
                "policy_key": None,
                "scope": None,
                "effective_from": None,
                "valid_until": None,
                "supersedes": None,
                "source_ids": [str(r.get("id", "")) for r in plain],
                "text": build_text(session, plain, None, None),
                "tags": sorted(
                    {t for r in plain for t in store_mod.normalize_tags(r.get("tags", []))}
                    | {"consolidated"}
                ),
            }
        )
    return plans


def existing_consolidated(records: list, session: str, plan: dict) -> dict | None:
    """Already-written consolidated note covering exactly *plan*'s sources.

    Lets a repeated run reuse the earlier note instead of writing a
    duplicate, while still reporting its id (and still deleting the
    originals when asked).
    """
    wanted = list(plan["source_ids"])
    for record in records:
        if record.get("session") != session:
            continue
        if list(record.get("consolidated_from") or []) != wanted:
            continue
        if _policy_key(record) != plan["policy_key"]:
            continue
        if plan["policy_key"] is not None and _scope(record) != plan["scope"]:
            continue
        return record
    return None
