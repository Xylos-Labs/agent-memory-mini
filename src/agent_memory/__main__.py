"""CLI: remember / recall / list / summary / sessions / forget.

Usage:
  python -m agent_memory remember "fixed login bug" --tags bug,auth
  python -m agent_memory recall "login bug"
  python -m agent_memory list --limit 10
  python -m agent_memory summary --days 7
  python -m agent_memory sessions
  python -m agent_memory forget a1b2c3d4

Store: JSONL, default .agent-memory/memory.jsonl in the current directory.
Override with --store PATH or AGENT_MEMORY_STORE.
"""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

from . import __version__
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


def cmd_remember(args) -> int:
    try:
        record = store_mod.append(
            _store_path(args), args.text,
            tags=args.tags.split(",") if args.tags else [],
            session=args.session,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print_json(record)
    return 0


def cmd_init(args) -> int:
    store_path = _store_path(args)
    store_mod.initialize(store_path)
    print(f"Store ready at {store_path}")
    return 0


def _validate_limit(limit: int) -> bool:
    return isinstance(limit, int) and limit >= 1


def cmd_recall(args) -> int:
    if not _validate_limit(args.limit):
        print("error: --limit must be a positive integer", file=sys.stderr)
        return 2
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
    _print_json(search_mod.recall(records, args.query, limit=args.limit))
    return 0


def cmd_list(args) -> int:
    if not _validate_limit(args.limit):
        print("error: --limit must be a positive integer", file=sys.stderr)
        return 2
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    if args.tag:
        records = [r for r in records if args.tag.lower() in r.get("tags", [])]
    if args.days is not None:
        records = summary_mod.recent_records(records, args.days)
    selected = records[-args.limit:]
    _print_json(selected if args.reverse else selected[::-1])
    return 0


def cmd_summary(args) -> int:
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    _print_json(summary_mod.summarise(records, days=args.days))
    return 0


def cmd_tags(args) -> int:
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    _print_json(summary_mod.count_tags(records))
    return 0


def cmd_sessions(args) -> int:
    records = store_mod.load_all(_store_path(args))
    _print_json(summary_mod.count_sessions(records))
    return 0


def cmd_export(args) -> int:
    records = store_mod.load_all(_store_path(args))
    if args.session:
        records = [r for r in records if r.get("session") == args.session]
    out = open(args.out, "w", newline="", encoding="utf-8") if args.out else sys.stdout
    try:
        if args.format == "jsonl":
            for record in records:
                print(json.dumps(record, ensure_ascii=False), file=out)
            return 0
        writer = csv.writer(out)
        writer.writerow(["id", "timestamp", "session", "text", "tags"])
        for r in records:
            writer.writerow([r.get("id", ""), r.get("timestamp", ""),
                             r.get("session", ""), r.get("text", ""),
                             ";".join(r.get("tags", []))])
    finally:
        if args.out:
            out.close()
    return 0


def cmd_forget(args) -> int:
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
    parser.add_argument("--store", default=None,
                        help="Path to the JSONL store (default .agent-memory/memory.jsonl)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Create the memory store.")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("remember", help="Save a note.")
    p.add_argument("text")
    p.add_argument("--tags", default="")
    p.add_argument("--session", default="default")
    p.set_defaults(func=cmd_remember)

    p = sub.add_parser("recall", help="Search notes by keyword.")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--session", default=None)
    p.add_argument("--tag", default=None)
    p.add_argument("--days", type=int, help="Only search notes from the last N days.")
    p.set_defaults(func=cmd_recall)

    p = sub.add_parser("list", help="List newest notes.")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--session", default=None)
    p.add_argument("--tag", default=None)
    p.add_argument("--days", type=int, help="Only list notes from the last N days.")
    p.add_argument("--reverse", action="store_true", help="Show the selected notes oldest first.")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("summary", help="Counts by tag and session.")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--session", default=None)
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("tags", help="List tags and their note counts.")
    p.add_argument("--session", default=None)
    p.set_defaults(func=cmd_tags)

    p = sub.add_parser("sessions", help="List sessions and their note counts.")
    p.set_defaults(func=cmd_sessions)

    p = sub.add_parser("export", help="Export notes as CSV or JSONL.")
    p.add_argument("--format", choices=("csv", "jsonl"), default="csv")
    p.add_argument("--out", default=None, help="Write to this file (default: stdout)")
    p.add_argument("--session", default=None)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("forget", help="Delete a note by id.")
    p.add_argument("record_id")
    p.set_defaults(func=cmd_forget)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
