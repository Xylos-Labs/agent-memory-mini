"""Conflict and update handling: superseded (outdated) notes.

A note can supersede older notes with the `supersedes` field (one id,
or a list of ids when one new note replaces several). The replaced
notes stay in the store - point-in-time `resolve` still needs them as
evidence for the past - but they are outdated: `recall` excludes them
by default and only returns them with `include_superseded=True`
(CLI: `recall --include-superseded`). When a superseding note is
saved through the store, each replaced note is also stamped with
`superseded_by` and `superseded_at`, so the outdated marking is
visible in the raw JSONL and in `list` / `show` output. Exclusion is
derived from the `supersedes` references themselves, so stores
written before the stamp existed behave the same.

`similar_notes` is the detection helper: given candidate text (for
example a fact about to be saved), it returns the active notes whose
wording overlaps most, so a caller can decide whether the new note
conflicts with an old one and should supersede it. It is a plain
token-overlap (Jaccard) score over note text, with a small boost for
shared tags; no model and no dependencies.
"""

from __future__ import annotations

import re

from . import search as search_mod


def supersedes_ids(record: dict) -> list:
    """Ids one record supersedes, as a list (field may be str or list)."""
    raw = record.get("supersedes")
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(item).strip().lower() for item in raw if str(item).strip()]
    return [str(raw).strip().lower()]


def superseded_by_map(records: list) -> dict:
    """Map of outdated note id (lowercase) to the record replacing it.

    When several notes supersede the same id, the last one stored
    wins, matching the order notes were recorded in.
    """
    mapping = {}
    for record in records:
        if not record.get("supersedes"):
            continue
        for target in supersedes_ids(record):
            mapping[target] = record
    return mapping


def superseded_ids(records: list) -> set:
    """Ids of every note replaced by another note in `records`."""
    return set(superseded_by_map(records))


def is_superseded(record: dict, records: list) -> bool:
    """True when some note in `records` supersedes `record`."""
    return str(record.get("id", "")).strip().lower() in superseded_ids(records)


def active_records(records: list, include_superseded: bool = False) -> list:
    """Records with outdated (superseded) notes removed.

    With `include_superseded=True` every record is returned, in
    stored order, exactly as given.
    """
    if include_superseded:
        return list(records)
    outdated = superseded_ids(records)
    return [r for r in records if str(r.get("id", "")).strip().lower() not in outdated]


def mark_outdated(records: list) -> list:
    """Copies of `records` with outdated notes stamped.

    Each superseded note gains `superseded_by` (the replacing note id)
    and, when the successor carries one, `superseded_at` (its
    `recorded_at`). Notes already stamped keep their stamp. The
    input records are not mutated.
    """
    mapping = superseded_by_map(records)
    marked = []
    for record in records:
        successor = mapping.get(str(record.get("id", "")).strip().lower())
        if successor is None or record.get("superseded_by"):
            marked.append(record)
            continue
        stamped = dict(record)
        stamped["superseded_by"] = successor.get("id", "")
        if successor.get("recorded_at"):
            stamped["superseded_at"] = successor["recorded_at"]
        marked.append(stamped)
    return marked


def similar_notes(
    records: list,
    text: str,
    *,
    limit: int = 5,
    threshold: float = 0.3,
    tags=None,
    include_superseded: bool = False,
    session: str | None = None,
) -> list:
    """Active notes whose wording overlaps `text`, most similar first.

    Similarity is the Jaccard overlap of the token sets of `text` and
    the note text, plus 0.05 per shared tag (capped at 1.0) when
    `tags` are given. Only notes at or above `threshold` are
    returned, each as `{"note", "similarity", "shared_tokens"}`.
    Superseded notes are skipped unless `include_superseded=True`:
    a conflict candidate should be a note that is still current.
    Resolve replacements across all sessions before filtering by `session`.
    An exact duplicate scores 1.0, so this also surfaces duplicates.
    """
    if session is not None and (not isinstance(session, str) or not session.strip()):
        raise ValueError("session must be a non-empty string")
    wanted = set(search_mod.tokens(text or ""))
    if not wanted or limit < 1:
        return []
    wanted_tags = {str(t).strip().lower() for t in tags or [] if str(t).strip()}
    pool = active_records(records, include_superseded=include_superseded)
    scored = []
    for i, record in enumerate(pool):
        if session is not None and record.get("session") != session:
            continue
        note_tokens = set(search_mod.tokens(record.get("text", "")))
        if not note_tokens:
            continue
        shared = wanted & note_tokens
        if not shared:
            continue
        similarity = len(shared) / len(wanted | note_tokens)
        if wanted_tags:
            shared_tags = wanted_tags & {str(t).lower() for t in record.get("tags", [])}
            similarity = min(1.0, similarity + 0.05 * len(shared_tags))
        if similarity >= threshold:
            scored.append(
                (
                    similarity,
                    i,
                    {
                        "note": record,
                        "similarity": round(similarity, 4),
                        "shared_tokens": sorted(shared),
                    },
                )
            )
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


# Detection alias: similar active notes are the conflict candidates a
# new note may need to supersede.
detect_conflicts = similar_notes


def normalized_text(text: str) -> str:
    """Case/punctuation/whitespace-insensitive text for duplicate checks."""
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").casefold()))


def plan_smart_update(
    records: list,
    text: str,
    *,
    session: str | None = None,
    tags=None,
    threshold: float = 0.85,
) -> dict:
    """Plan a dedupe/supersede save against active records.

    Returns ``{"duplicate": record or None, "supersedes": [ids]}``.
    An exact normalized duplicate in the same session (when given)
    wins and nothing should be saved. Otherwise active notes at or
    above `threshold` similarity in the same session, or sharing a
    tag, are supersede candidates. The high default threshold keeps
    merely related notes untouched.
    """
    wanted = normalized_text(text)
    if not wanted:
        return {"duplicate": None, "supersedes": []}
    active = active_records(records)
    for record in reversed(active):
        if session is not None and record.get("session") != session:
            continue
        if normalized_text(str(record.get("text", ""))) == wanted:
            return {"duplicate": record, "supersedes": []}
    wanted_tags = {str(t).strip().lower() for t in tags or [] if str(t).strip()}
    supersedes = []
    for item in similar_notes(active, text, limit=10, threshold=threshold, tags=tags):
        record = item["note"]
        same_session = session is None or record.get("session") == session
        shared_tag = bool(wanted_tags & {str(t).lower() for t in record.get("tags", [])})
        if (same_session or shared_tag) and record.get("id") not in supersedes:
            supersedes.append(record["id"])
    return {"duplicate": None, "supersedes": supersedes}
