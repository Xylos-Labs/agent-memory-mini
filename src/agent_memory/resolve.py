"""Point-in-time decision lookup.

`resolve` answers "what did we know on this date, for this app, at that
time?" using the decision fields a note may carry:

- `recorded_at`: when the evidence was actually received (set by the store,
  never backdated). Only evidence with `recorded_at <= as_of` counts.
- `effective_from`: when the decision takes effect.
- `valid_until`: optional end date; the decision applies while `at` is
  before it.
- `policy_key`: which decision this note is about, e.g. `login.rate_limit`.
- `scope`: which app the decision applies to, e.g. `mobile`, `web`, or
  `all` (applies everywhere).
- `supersedes`: id of the note this decision replaces.

Plain notes without a `policy_key` are ignored here but still work with
`recall`. The decision value is the note text.
"""

from datetime import datetime, timezone


def _parse_moment(value):
    """Parse an ISO 8601 datetime or a YYYY-MM-DD date (midnight UTC)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip()
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            moment = datetime.fromisoformat(text + "T00:00:00")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _record_moment(record, field, fallback_field=None):
    """Moment stored under `field`, or under `fallback_field` when missing.

    Only `recorded_at` falls back to `timestamp` (old notes predate the
    field). Other fields have no fallback: a missing `valid_until` means
    the decision never expires.
    """
    raw = record.get(field)
    if raw is None and fallback_field is not None:
        raw = record.get(fallback_field)
    if raw is None:
        return None
    try:
        return _parse_moment(raw)
    except ValueError:
        return None


def resolve(records, policy_key, at=None, scope="all", as_of=None):
    """Resolve one decision at a point in time.

    Returns a dict with status `resolved`, `ambiguous`, or
    `insufficient_evidence`. `at` and `as_of` default to now; a missing
    scope means the universal (`all`) decisions only.
    """
    now = datetime.now(timezone.utc)
    at = _parse_moment(at) if at is not None else now
    as_of = _parse_moment(as_of) if as_of is not None else now
    scope = (scope or "all").strip().lower()

    applicable = []
    for record in records:
        if record.get("policy_key") != policy_key:
            continue
        note_scope = str(record.get("scope") or "all").strip().lower()
        if note_scope != scope and note_scope != "all":
            continue
        recorded_at = _record_moment(record, "recorded_at", "timestamp")
        if recorded_at is None or recorded_at > as_of:
            continue
        effective_from = _record_moment(record, "effective_from") or recorded_at
        if effective_from > at:
            continue
        valid_until = _record_moment(record, "valid_until")
        if valid_until is not None and at >= valid_until:
            continue
        applicable.append((effective_from, recorded_at, record))

    # A note superseded by another applicable note no longer applies.
    superseded_ids = {
        str(r.get("supersedes", "")).strip().lower()
        for _, _, r in applicable
        if r.get("supersedes")
    }
    applicable = [
        item
        for item in applicable
        if str(item[2].get("id", "")).strip().lower() not in superseded_ids
    ]

    base = {
        "policy_key": policy_key,
        "scope": scope,
        "at": at.isoformat(),
        "as_of": as_of.isoformat(),
    }
    if not applicable:
        return {**base, "status": "insufficient_evidence"}

    latest_effective = max(item[0] for item in applicable)
    newest = [item for item in applicable if item[0] == latest_effective]
    values = {item[2].get("text", "") for item in newest}
    if len(values) > 1:
        return {
            **base,
            "status": "ambiguous",
            "candidates": [item[2] for item in newest],
        }
    _, _, winner = max(newest, key=lambda item: item[1])
    return {
        **base,
        "status": "resolved",
        "value": winner.get("text", ""),
        "source_id": winner.get("id", ""),
    }
