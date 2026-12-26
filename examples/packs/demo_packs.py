"""Runnable sector pack demo: bank, SOC and coding on synthetic data.

One local-first core, three sector packs, no network and no API key.
Every record below is invented for this demo. There are no real
customers, accounts, credentials, card numbers or incidents here, and
nothing in this script blocks a login, isolates a host or decides
anything: it saves schema-checked memory records and recalls them,
which is the layer a human analyst or developer then works from.

Run from a checkout (pack SDK included) or an install that has it:

    python examples/packs/demo_packs.py
    python examples/packs/demo_packs.py --sector bank
    python examples/packs/demo_packs.py --json
    python examples/packs/demo_packs.py --store /tmp/demo.jsonl

By default the demo writes to a fresh temporary store and deletes it
on exit, so running it never touches a real store. Pass --store to
keep the records and inspect them with the CLI afterwards, for
example: agent-memory --store /tmp/demo.jsonl list

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from agent_memory import Memory, PackValidationError, apply_pack, builtin_registry
from agent_memory.packs import PackHandle, load_pack_file

BANK_MANIFEST = Path(__file__).resolve().with_name("bank_pack.example.json")

# Synthetic seed data. Each entry is (schema, text, fields). Field
# names and required fields come from the pack schemas, so a typo in
# this table fails loudly instead of saving a malformed record.
BANK_RECORDS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    (
        "incident",
        "Synthetic credential stuffing wave against the example bank "
        "portal login page, many failed logins from rotating addresses",
        {
            "severity": "high",
            "status": "investigating",
            "source": "siem",
            "channel": "web",
        },
    ),
    (
        "incident",
        "Synthetic phishing messages imitating the example bank, "
        "reported by staff, lookalike domain taken down",
        {
            "severity": "medium",
            "status": "contained",
            "source": "staff-report",
            "channel": "email",
        },
    ),
    (
        "incident",
        "Synthetic card testing pattern on the example checkout, "
        "small repeated authorisation attempts, gateway rules tightened",
        {
            "severity": "medium",
            "status": "monitoring",
            "source": "gateway",
            "channel": "checkout",
        },
    ),
    (
        "login-risk-decision",
        "Synthetic login from a new device in a new country at an "
        "unusual hour, analyst approved step-up MFA and it passed",
        {
            "risk_band": "high",
            "decision": "step-up-mfa",
            "channel": "mobile",
            "reason_code": "new-device-new-country",
        },
    ),
    (
        "login-risk-decision",
        "Synthetic login from the usual device and city, analyst "
        "reviewed the low risk score and allowed it without friction",
        {
            "risk_band": "low",
            "decision": "allow",
            "channel": "web",
            "reason_code": "known-device",
        },
    ),
)

SOC_RECORDS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    (
        "incident",
        "Synthetic phishing campaign targeting finance staff, "
        "malicious attachment quarantined before delivery",
        {
            "severity": "high",
            "status": "contained",
            "source": "email-gateway",
            "asset": "mail",
        },
    ),
    (
        "incident",
        "Synthetic brute force attempts against the VPN gateway, "
        "source addresses blocked at the edge by the network team",
        {
            "severity": "medium",
            "status": "monitoring",
            "source": "vpn-logs",
            "asset": "vpn-gateway",
        },
    ),
    (
        "incident",
        "Synthetic endpoint alert for a suspicious script on a "
        "workstation, analyst isolated the host and opened a ticket",
        {
            "severity": "high",
            "status": "investigating",
            "source": "edr",
            "asset": "workstation",
        },
    ),
    (
        "indicator",
        "Synthetic lookalike domain used in the phishing campaign, "
        "seen in gateway logs, no credentials were entered",
        {
            "indicator_type": "domain",
            "source": "email-gateway",
            "confidence": "high",
        },
    ),
    (
        "indicator",
        "Synthetic sending address range behind the VPN brute force, "
        "seen across two nights of gateway logs",
        {
            "indicator_type": "ip-range",
            "source": "vpn-logs",
            "confidence": "medium",
        },
    ),
)

CODING_RECORDS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    (
        "decision",
        "Keep the memory store as one JSONL file by default so users "
        "can read, grep and back it up like any other file",
        {"project": "agent-memory-mini", "scope": "storage", "owner": "maintainer"},
    ),
    (
        "decision",
        "Sector packs are declarative manifests on the core, not "
        "forks, so bank and SOC records share one engine",
        {"project": "agent-memory-mini", "scope": "pack-sdk", "owner": "maintainer"},
    ),
    (
        "bug",
        "Recall returned a superseded note when the replacement had "
        "the same tags, fixed by excluding superseded notes by default",
        {"project": "agent-memory-mini", "severity": "medium", "component": "search"},
    ),
    (
        "bug",
        "Dashboard graph node click opened the wrong note after a "
        "filter change, fixed by keying nodes on note id",
        {"project": "agent-memory-mini", "severity": "low", "component": "dashboard"},
    ),
)

# One recall question per sector, with the schema it should search.
# These are the questions a demo audience actually asks: have we seen
# this before, and what did we decide last time?
QUESTIONS: dict[str, tuple[str, str]] = {
    "bank": ("credential stuffing portal login", "incident"),
    "soc": ("phishing finance staff attachment", "incident"),
    "coding": ("JSONL store file default decision", "decision"),
}

SECTORS = ("bank", "soc", "coding")


def build_handles(memory: Memory) -> dict[str, PackHandle]:
    """Bind the three demo packs to one shared store.

    Bank comes from the JSON manifest beside this script, the same
    file `agent-memory packs validate` checks. SOC and coding are
    the reference packs that ship built in. All three write through
    the normal core path into the same store, separated by pack
    session and tags.
    """
    registry = builtin_registry()
    return {
        "bank": apply_pack(memory, load_pack_file(BANK_MANIFEST)),
        "soc": apply_pack(memory, registry.get("soc")),
        "coding": apply_pack(memory, registry.get("coding")),
    }


def seed(
    handle: PackHandle, records: tuple[tuple[str, str, dict[str, Any]], ...]
) -> int:
    """Save every synthetic record through the schema-checked path."""
    for schema_name, text, fields in records:
        handle.remember(schema_name, text, fields=fields)
    return len(records)


def guardrail_probe(handle: PackHandle) -> str:
    """Show the pack refusing a credential-shaped field.

    The bank incident schema does not allow a password field, so the
    record is rejected before anything is saved. Returns the error
    message so the demo and the tests can show it.
    """
    try:
        handle.remember(
            "incident",
            "Synthetic record that must never be saved",
            fields={
                "severity": "low",
                "status": "open",
                "password": "not-a-real-secret",
            },
        )
    except PackValidationError as exc:
        return str(exc)
    raise AssertionError("pack accepted a password field; the guardrail is broken")


def run_sector(name: str, handle: PackHandle) -> dict[str, Any]:
    records = {"bank": BANK_RECORDS, "soc": SOC_RECORDS, "coding": CODING_RECORDS}[name]
    saved = seed(handle, records)
    query, schema_name = QUESTIONS[name]
    hits = handle.recall(query, limit=3, schema_name=schema_name)
    return {
        "sector": name,
        "pack": handle.pack.name,
        "session": handle.session,
        "saved": saved,
        "count": handle.count(),
        "question": query,
        "schema": schema_name,
        "hits": [hit["text"].splitlines()[0] for hit in hits],
    }


def demo(store: str | Path, sectors: tuple[str, ...] = SECTORS) -> dict[str, Any]:
    """Seed the chosen sectors into ``store`` and recall from each.

    Returns plain data so tests and --json share one code path with
    the printed demo. The guardrail probe runs against the bank pack
    whenever bank is included, and its rejection is part of the
    result: a demo that only shows the happy path proves little.
    """
    unknown = [name for name in sectors if name not in SECTORS]
    if unknown:
        raise ValueError(
            f"unknown sector(s): {', '.join(unknown)}; valid: {', '.join(SECTORS)}"
        )
    memory = Memory(store=store)
    handles = build_handles(memory)
    results = [run_sector(name, handles[name]) for name in sectors]
    guardrail = guardrail_probe(handles["bank"]) if "bank" in sectors else None
    return {
        "synthetic": True,
        "store": str(store),
        "sectors": results,
        "guardrail": guardrail,
        "total_records": sum(item["count"] for item in results),
    }


def print_demo(result: dict[str, Any]) -> None:
    print("Sector pack demo - synthetic data only, no network, no API key")
    print(f"Store: {result['store']}")
    for item in result["sectors"]:
        print()
        print(f"[{item['sector']}] pack={item['pack']} session={item['session']}")
        print(f"  saved {item['saved']} synthetic records, count now {item['count']}")
        print(f"  question ({item['schema']}): {item['question']}")
        for hit in item["hits"]:
            print(f"    - {hit}")
        if not item["hits"]:
            print("    - (no hits)")
    if result["guardrail"]:
        print()
        print(f"Guardrail: password field refused before save: {result['guardrail']}")
    print()
    print(f"Total pack records in store: {result['total_records']}")
    print("Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bank, SOC and coding sector pack demo on synthetic data."
    )
    parser.add_argument(
        "--sector",
        choices=[*SECTORS, "all"],
        default="all",
        help="which sector to demo (default: all)",
    )
    parser.add_argument(
        "--store",
        default=None,
        help="keep records in this store file instead of a temporary one",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    sectors = SECTORS if args.sector == "all" else (args.sector,)

    if args.store:
        result = demo(args.store, sectors)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print_demo(result)
        return 0

    with tempfile.TemporaryDirectory(prefix="pack-demo-") as tmp:
        result = demo(Path(tmp) / "demo.jsonl", sectors)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print_demo(result)
            print("Temporary store deleted. Pass --store PATH to keep the records.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
