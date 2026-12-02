"""CLI: remember / recall / list / summary / sessions / forget.

Usage:
  python -m agent_memory remember "fixed login bug" --tags bug,auth
  python -m agent_memory recall "login bug"
  python -m agent_memory list --limit 10
  python -m agent_memory summary --days 7
  python -m agent_memory count
  python -m agent_memory sessions
  python -m agent_memory forget a1b2c3d4
  python -m agent_memory resolve login.rate_limit --at 2026-12-12 --scope mobile

Store: JSONL, default .agent-memory/memory.jsonl in the current directory.
Override with --store PATH or AGENT_MEMORY_STORE.
"""

import argparse
import csv
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from . import __version__
from . import resolve as resolve_mod
from . import search as search_mod
from . import store as store_mod
from . import summary as summary_mod

DEFAULT_STORE = Path(".agent-memory") / "memory.jsonl"


def _store_path(args) -> Path:
    env = os.environ.get("AGENT_MEMORY_STORE", "").strip()
    if getattr(args, "store", None):
        return Path(args.store)
    if env:
        return Path(env)
    return DEFAULT_STORE


def _print_json(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _parse_moment(value: str, flag: str) -> str | None:
    """Parse an ISO 8601 datetime or YYYY-MM-DD date (midnight UTC).

    Returns a normalised ISO 8601 string, or None after printing an error.
    """
    try:
        moment = resolve_mod._parse_moment(value)
    except ValueError:
        print(
            f"error: {flag} must be an ISO 8601 datetime or YYYY-MM-DD date, got {value!r}",
            file=sys.stderr,
        )
        return None
    return moment.isoformat()


def cmd_remember(args) -> int:
    if args.stdin and args.text is not None:
        print("error: --stdin cannot be used with a text argument", file=sys.stderr)
        return 2
    text = sys.stdin.read().strip() if args.stdin else args.text
    if text is None:
        print("error: remember requires text or --stdin", file=sys.stderr)
        return 2
    timestamp = None
    if args.date:
        try:
            parsed = datetime.fromisoformat(args.date)
        except ValueError:
            print(
                f"error: --date must be an ISO 8601 timestamp, got {args.date!r}", file=sys.stderr
            )
            return 2
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        timestamp = parsed.isoformat()
    decision = any(
        [args.policy_key, args.scope, args.effective_from, args.valid_until, args.supersedes]
    )
    if decision and not args.policy_key:
        print(
            "error: --scope, --effective-from, --valid-until and --supersedes need --policy-key",
            file=sys.stderr,
        )
        return 2
    effective_from = valid_until = None
    if args.effective_from:
        effective_from = _parse_moment(args.effective_from, "--effective-from")
        if effective_from is None:
            return 2
    if args.valid_until:
        valid_until = _parse_moment(args.valid_until, "--valid-until")
        if valid_until is None:
            return 2
    supersedes = None
    if args.supersedes:
        target = store_mod.find(_store_path(args), args.supersedes)
        if target is None:
            print(f"error: no unique note with id {args.supersedes!r}", file=sys.stderr)
            return 2
        supersedes = target["id"]
    try:
        record = store_mod.append(
            _store_path(args),
            text,
            tags=args.tags.split(",") if args.tags else [],
            session=args.session,
            timestamp=timestamp,
            policy_key=args.policy_key,
            scope=args.scope,
            effective_from=effective_from,
            valid_until=valid_until,
            supersedes=supersedes,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print_json(record)
    return 0


def cmd_resolve(args) -> int:
    at = as_of = None
    if args.at:
        at = _parse_moment(args.at, "--at")
        if at is None:
            return 2
    if args.as_of:
        as_of = _parse_moment(args.as_of, "--as-of")
        if as_of is None:
            return 2
    records = store_mod.load_all(_store_path(args))
    _print_json(resolve_mod.resolve(records, args.policy_key, at=at, scope=args.scope, as_of=as_of))
    return 0


def cmd_init(args) -> int:
    store_path = _store_path(args)
    store_mod.initialize(store_path)
    print(f"Store ready at {store_path}")
    return 0


def _validate_limit(limit: int) -> bool:
    return isinstance(limit, int) and limit >= 1


def _parse_date(value: str, flag: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        print(f"error: {flag} must be a YYYY-MM-DD date, got {value!r}", file=sys.stderr)
        return None


def _filter_by_date(records: list, after: date | None, before: date | None) -> list:
    if after is None and before is None:
        return records

    def _in_range(record):
        day = date.fromisoformat(summary_mod._utc_day(summary_mod._record_timestamp(record)))
        return (after is None or day >= after) and (before is None or day <= before)

    return [r for r in records if _in_range(r)]


def _filter_by_tags(records: list, tags_arg) -> list:
    """Keep only records having every listed tag (case-insensitive)."""
    wanted = {t.strip().lower() for t in (tags_arg or "").split(",") if t.strip()}
    if not wanted:
        return records
    return [r for r in records if wanted <= {t.lower() for t in r.get("tags", [])}]


def cmd_recall(args) -> int:
    if not _validate_limit(args.limit):
        print("error: --limit must be a positive integer", file=sys.stderr)
        return 2
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    after = before = None
    if args.after:
        after = _parse_date(args.after, "--after")
        if after is None:
            return 2
    if args.before:
        before = _parse_date(args.before, "--before")
        if before is None:
            return 2
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    if args.tag:
        records = [r for r in records if args.tag.lower() in r.get("tags", [])]
    records = _filter_by_tags(records, args.tags)
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    records = _filter_by_date(records, after, before)
    _print_json(
        search_mod.recall(records, args.query, limit=args.limit, sort=args.sort, exact=args.exact)
    )
    return 0


def cmd_list(args) -> int:
    if not _validate_limit(args.limit):
        print("error: --limit must be a positive integer", file=sys.stderr)
        return 2
    after = before = None
    if args.after:
        after = _parse_date(args.after, "--after")
        if after is None:
            return 2
    if args.before:
        before = _parse_date(args.before, "--before")
        if before is None:
            return 2
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    if args.tag:
        records = [r for r in records if args.tag.lower() in r.get("tags", [])]
    records = _filter_by_tags(records, args.tags)
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    records = _filter_by_date(records, after, before)
    selected = records[-args.limit :]
    _print_json(selected if args.reverse else selected[::-1])
    return 0


def cmd_summary(args) -> int:
    if args.top is not None and args.top < 1:
        print("error: --top must be a positive integer", file=sys.stderr)
        return 2
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    _print_json(summary_mod.summarise(records, days=args.days, top=args.top))
    return 0


def cmd_count(args) -> int:
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    if args.tag:
        tag = args.tag.lower()
        records = [r for r in records if tag in {t.lower() for t in r.get("tags", [])}]
    print(json.dumps({"count": len(records)}, ensure_ascii=False))
    return 0


def cmd_sessions(args) -> int:
    records = store_mod.load_all(_store_path(args))
    _print_json(summary_mod.count_sessions(records))
    return 0


def cmd_tags(args) -> int:
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    counts = summary_mod.count_tags(records)
    if args.sort == "count":
        counts = dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
    elif args.sort == "name":
        counts = dict(sorted(counts.items(), key=lambda item: item[0]))
    _print_json(counts)
    return 0


def cmd_export(args) -> int:
    if args.days is not None and args.days < 1:
        print("error: --days must be a positive integer", file=sys.stderr)
        return 2
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    if args.tag:
        records = [r for r in records if args.tag.lower() in r.get("tags", [])]
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as out:
            return _export_records(args, records, out)
    return _export_records(args, records, sys.stdout)


def _export_records(args, records, out) -> int:
    if args.format == "jsonl":
        for record in records:
            print(json.dumps(record, ensure_ascii=False), file=out)
        return 0
    if args.format == "json":
        print(json.dumps(records, ensure_ascii=False, indent=2), file=out)
        return 0
    writer = csv.writer(out)
    writer.writerow(["id", "timestamp", "session", "text", "tags"])
    for r in records:
        writer.writerow(
            [
                r.get("id", ""),
                r.get("timestamp", ""),
                r.get("session", ""),
                r.get("text", ""),
                ";".join(r.get("tags", [])),
            ]
        )
    return 0


def cmd_show(args) -> int:
    record = store_mod.find(_store_path(args), args.record_id)
    if record is None:
        print(f"error: no unique note with id {args.record_id!r}", file=sys.stderr)
        return 2
    _print_json(record)
    return 0


def cmd_forget(args) -> int:
    if args.record_id and args.before:
        print("error: provide either a record_id or --before, not both", file=sys.stderr)
        return 2
    if args.before:
        cutoff = _parse_date(args.before, "--before")
        if cutoff is None:
            return 2
        store_path = _store_path(args)
        records = store_mod.load_all(store_path)
        keep = []
        matches = 0
        for r in records:
            day = date.fromisoformat(summary_mod._utc_day(summary_mod._record_timestamp(r)))
            if day <= cutoff:
                matches += 1
            else:
                keep.append(r)
        if not args.yes or args.dry_run:
            noun = "note" if matches == 1 else "notes"
            print(
                f"Would delete {matches} {noun} dated on or before {cutoff.isoformat()}. "
                "Re-run with --yes to delete."
            )
            return 0
        store_mod.write_all(store_path, keep)
        noun = "note" if matches == 1 else "notes"
        print(f"Deleted {matches} {noun}.")
        return 0
    if not args.record_id:
        print("error: forget requires a record_id or --before", file=sys.stderr)
        return 2
    if args.dry_run:
        records = store_mod.load_all(_store_path(args))
        record = next((r for r in records if r.get("id") == args.record_id), None)
        if record is None:
            print(f"error: no record with id {args.record_id}", file=sys.stderr)
            return 2
        _print_json(record)
        return 0
    if store_mod.delete(_store_path(args), args.record_id):
        print(f"forgot {args.record_id}")
        return 0
    print(f"error: no record with id {args.record_id}", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-memory",
        description="Tiny file-based session memory for coding agents.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--store", default=None, help="Path to the JSONL store (default .agent-memory/memory.jsonl)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Create the memory store.")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("remember", help="Save a note.")
    p.add_argument("text", nargs="?", default=None)
    p.add_argument("--tags", default="")
    p.add_argument("--session", default="default")
    p.add_argument(
        "--stdin", action="store_true", help="Read the note text from stdin instead of an argument."
    )
    p.add_argument(
        "--date", default=None, help="Backdate the note, ISO 8601 timestamp (default: now)."
    )
    p.add_argument(
        "--policy-key", default=None, help="Mark the note as a decision, e.g. login.rate_limit."
    )
    p.add_argument(
        "--scope", default=None, help="Which app the decision applies to, e.g. mobile, web, all."
    )
    p.add_argument(
        "--effective-from",
        default=None,
        help="When the decision takes effect, ISO 8601 datetime or date.",
    )
    p.add_argument(
        "--valid-until",
        default=None,
        help="When the decision stops applying, ISO 8601 datetime or date.",
    )
    p.add_argument(
        "--supersedes", default=None, help="ID or unique prefix of the note this decision replaces."
    )
    p.set_defaults(func=cmd_remember)

    p = sub.add_parser("resolve", help="Look up one decision at a point in time.")
    p.add_argument("policy_key", help="Decision to look up, e.g. login.rate_limit.")
    p.add_argument(
        "--at", default=None, help="Time the question is about, ISO 8601 datetime or date."
    )
    p.add_argument("--scope", default="all", help="Which app the question is about (default: all).")
    p.add_argument(
        "--as-of",
        default=None,
        help="Knowledge cutoff: only evidence recorded by this time counts.",
    )
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("recall", help="Search notes by keyword or exact phrase.")
    p.add_argument("query")
    p.add_argument(
        "--exact",
        action="store_true",
        help="Match the query as a case-insensitive phrase in note text only.",
    )
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--session", default=None)
    p.add_argument("--tag", default=None)
    p.add_argument("--tags", default=None, help="Only search notes having all of these tags.")
    p.add_argument("--days", type=int, help="Only search notes from the last N days.")
    p.add_argument("--after", default=None, help="Only search notes on or after YYYY-MM-DD.")
    p.add_argument("--before", default=None, help="Only search notes on or before YYYY-MM-DD.")
    p.add_argument(
        "--sort",
        choices=("score", "recency"),
        default="score",
        help="Order results by score (default) or recency.",
    )
    p.set_defaults(func=cmd_recall)

    p = sub.add_parser("list", help="List newest notes.")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--session", default=None)
    p.add_argument("--after", default=None, help="Only list notes on or after YYYY-MM-DD.")
    p.add_argument("--before", default=None, help="Only list notes on or before YYYY-MM-DD.")
    p.add_argument("--tag", default=None)
    p.add_argument("--tags", default=None, help="Only list notes having all of these tags.")
    p.add_argument("--days", type=int, help="Only list notes from the last N days.")
    p.add_argument("--reverse", action="store_true", help="Show the selected notes oldest first.")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("summary", help="Counts by tag and session.")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--session", default=None)
    p.add_argument(
        "--top", type=int, default=None, help="Limit by_tag and by_session to the top N entries."
    )
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("count", help="Print the number of notes as JSON.")
    p.add_argument("--session", default=None)
    p.add_argument("--tag", default=None, help="Only count notes having this tag.")
    p.set_defaults(func=cmd_count)

    p = sub.add_parser("sessions", help="List sessions and their note counts.")
    p.set_defaults(func=cmd_sessions)

    p = sub.add_parser("tags", help="List tags and their note counts.")
    p.add_argument("--session", default=None)
    p.add_argument(
        "--sort",
        choices=("count", "name"),
        default=None,
        help="Order tags by count (highest first) or name.",
    )
    p.set_defaults(func=cmd_tags)

    p = sub.add_parser("export", help="Export notes as CSV or JSONL.")
    p.add_argument("--format", choices=("csv", "jsonl", "json"), default="csv")
    p.add_argument("--out", default=None, help="Write to this file (default: stdout)")
    p.add_argument("--session", default=None)
    p.add_argument("--tag", default=None, help="Only export notes having this tag.")
    p.add_argument("--days", type=int, help="Only export notes from the last N days.")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("show", help="Print one note as JSON.")
    p.add_argument("record_id", help="Note ID or unique ID prefix.")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("forget", help="Delete a note by id or bulk-delete with --before.")
    p.add_argument("record_id", nargs="?", default=None)
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the record that would be deleted, without deleting it.",
    )
    p.add_argument("--before", default=None, help="Delete notes dated on or before YYYY-MM-DD.")
    p.add_argument("--yes", action="store_true", help="Confirm bulk deletion without prompting.")
    p.set_defaults(func=cmd_forget)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
