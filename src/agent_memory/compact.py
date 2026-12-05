"""Compact old notes: one extractive summary note per session or tag.

Notes dated strictly before a cutoff date are grouped, summarised, and
copied to an archive file next to the store. The summary note records the
source note ids it covers, in its text and in a `compacted_from` field.
Originals stay in the live store unless the caller passes an explicit
delete flag; either way they are preserved in the archive file.
"""

import json
from collections import Counter
from datetime import date
from pathlib import Path

from . import store as store_mod
from . import summary as summary_mod

UNTAGGED_GROUP = "(untagged)"


def old_records(records: list, before: date) -> list:
    """Return records whose UTC day is strictly before `before`."""

    def _is_old(record):
        try:
            day = date.fromisoformat(summary_mod._utc_day(summary_mod._record_timestamp(record)))
        except ValueError:
            return False
        return day < before

    return [r for r in records if _is_old(r)]


def group_records(records: list, group_by: str) -> dict[str, list]:
    """Group records by session, or by tag (a note joins each of its tags).

    Notes with no tags form one "(untagged)" group when grouping by tag.
    Group order follows first appearance in `records`.
    """
    groups: dict[str, list] = {}
    for record in records:
        if group_by == "tag":
            # Normalize each tag (lowercase, strip) but keep the record's
            # own tag order, so group order still follows first appearance.
            tags = []
            for raw in record.get("tags", []) or []:
                tag = raw.strip().lower() if isinstance(raw, str) else ""
                if tag and tag not in tags:
                    tags.append(tag)
            tags = tags or [UNTAGGED_GROUP]
            for tag in tags:
                groups.setdefault(tag, []).append(record)
        else:
            session = record.get("session", "default") or "default"
            groups.setdefault(session, []).append(record)
    return groups


def group_session(notes: list) -> str:
    """Most common session among `notes` (ties keep first-seen order)."""
    counts = Counter(r.get("session", "default") or "default" for r in notes)
    return counts.most_common(1)[0][0]


def build_summary_text(group_name: str, group_by: str, notes: list, before: date) -> str:
    """Extractive summary text for one group, listing every source id."""
    noun = "tag" if group_by == "tag" else "session"
    source_ids = [str(r.get("id", "")) for r in notes]
    days = sorted({summary_mod._utc_day(summary_mod._record_timestamp(r)) for r in notes})
    span = days[0] if len(days) == 1 else f"{days[0]} to {days[-1]}"
    count = len(notes)
    noun_notes = "note" if count == 1 else "notes"
    lines = [
        f"Compacted summary for {noun} {group_name!r}: "
        f"{count} {noun_notes} from {span}, before {before.isoformat()}.",
        f"Sources: {', '.join(source_ids)}.",
    ]
    lines.extend(f"- {str(r.get('text', ''))}" for r in notes)
    return "\n".join(lines)


def plan_groups(records: list, before: date, group_by: str) -> list[dict]:
    """Plan one summary per group of old records.

    Each plan has the group name, the note count, the source ids, the
    summary text, and the session and tags for the summary note.
    """
    plans = []
    for name, notes in group_records(old_records(records, before), group_by).items():
        tags = sorted(
            {t for r in notes for t in store_mod.normalize_tags(r.get("tags", []))} | {"compacted"}
        )
        session = name if group_by == "session" else group_session(notes)
        plans.append(
            {
                "group": name,
                "count": len(notes),
                "source_ids": [str(r.get("id", "")) for r in notes],
                "text": build_summary_text(name, group_by, notes, before),
                "session": session,
                "tags": tags,
            }
        )
    return plans


def archive_path(store_path: Path) -> Path:
    """Archive file next to the store, e.g. memory.jsonl -> memory.archive.jsonl."""
    return store_path.with_name(store_path.stem + ".archive.jsonl")


def archive_records(archive_path: Path, records: list) -> int:
    """Append `records` to the archive, skipping ids already archived.

    Returns how many records were added.
    """
    existing = set()
    if archive_path.exists():
        for raw_line in archive_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line:
                existing.add(json.loads(line).get("id"))
    new = [r for r in records if r.get("id") not in existing]
    if new:
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        with archive_path.open("a", encoding="utf-8") as f:
            for r in new:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(new)
