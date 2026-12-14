"""Retention policy: expire notes older than a cutoff age.

`retention` is the repeatable age policy a user runs on a schedule,
where `compact` is a one-off manual summarisation. A note expires when
its `timestamp` is strictly older than the cutoff age, so a note
exactly that old is kept. The age comes from `timestamp`, the same
field `compact` and `forget --before` use, not `recorded_at`.

Two kinds of note are never expired, however old they are:

- a decision note whose `valid_until` is still in the future (it is
  still in force, so expiring it would change what `resolve` answers);
- a note whose age or `valid_until` cannot be parsed, because its
  expiry cannot be proven and retention must fail safe.
"""

from datetime import datetime, timedelta, timezone

from . import resolve as resolve_mod


def _parse_moment(value) -> datetime | None:
    """Parse an ISO 8601 datetime or date, or None when unusable.

    Accepts a trailing `Z` for UTC, which `datetime.fromisoformat`
    only handles from Python 3.11.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return resolve_mod._parse_moment(text)
    except ValueError:
        return None


def expired_records(records: list, older_than_days: int, now: datetime | None = None) -> list:
    """Return records older than `older_than_days` days, in file order.

    A record expires when its `timestamp` is strictly before
    `now - older_than_days`, unless it carries a `valid_until` in the
    future. Records with a missing or unparseable `timestamp`, or an
    unparseable `valid_until`, are kept. `now` defaults to the current
    UTC time; a naive `now` is read as UTC.
    """
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    cutoff = moment - timedelta(days=older_than_days)
    expired = []
    for record in records:
        if "valid_until" in record:
            valid_until = _parse_moment(record.get("valid_until"))
            if valid_until is None or valid_until > moment:
                continue
        timestamp = _parse_moment(record.get("timestamp"))
        if timestamp is not None and timestamp < cutoff:
            expired.append(record)
    return expired
