"""Shadow-mode pilot metrics for sector packs, on synthetic data.

Shadow mode means the pack observes and records what it *would* have
done - allow, review or block - while the real system and the humans
running it keep making every actual decision. Nothing in this script
blocks a login, isolates a host, scores a customer or decides
anything. It only turns labelled shadow events into the numbers a
pilot review needs: how often the pack would have flagged, how often
that flag was right, what it missed, and how fast it answered.

Run it with invented data first:

    python examples/packs/pilot_metrics.py
    python examples/packs/pilot_metrics.py --json
    python examples/packs/pilot_metrics.py --input events.jsonl
    python examples/packs/pilot_metrics.py --checklist pilot.json

An input file is JSONL, one event per line:

    {"sector": "bank", "predicted": "review",
     "actual": "legitimate", "latency_ms": 12.5}

`predicted` is the would-have action: allow, review or block.
`actual` is the label a human or a confirmed outcome gave later:
legitimate, confirmed_bad or unknown. Unknown events count towards
coverage only - they are never guessed into the confusion matrix.
Optional `analyst_minutes` and `baseline_minutes` fields feed the
time-saved estimate. Never put passwords, secrets, card numbers or
other credentials in an event file; a pilot event needs a sector, a
prediction, a label and a latency, nothing more.

See docs/PILOT-PACK.md for the full pilot checklist, the metric
definitions and the go or no-go gate. No network, no API key, and no
compliance or production claim.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

PREDICTED = ("allow", "review", "block")
ACTUAL = ("legitimate", "confirmed_bad", "unknown")
CHECKLIST_PHASES = (
    "discovery",
    "data-and-security",
    "shadow-run",
    "review",
    "go-no-go",
)
DEFAULT_CHECKLIST = Path(__file__).resolve().with_name("pilot_checklist.example.json")

# Synthetic shadow events: invented labels, invented latencies. They
# exist so the metric maths can be seen and tested, not as evidence
# about any real deployment.
SYNTHETIC_EVENTS: tuple[dict[str, Any], ...] = (
    {"sector": "bank", "predicted": "allow", "actual": "legitimate", "latency_ms": 9.0},
    {"sector": "bank", "predicted": "allow", "actual": "legitimate", "latency_ms": 11.0},
    {"sector": "bank", "predicted": "allow", "actual": "legitimate", "latency_ms": 10.0},
    {"sector": "bank", "predicted": "review", "actual": "legitimate", "latency_ms": 14.0},
    {"sector": "bank", "predicted": "review", "actual": "confirmed_bad", "latency_ms": 13.0},
    {"sector": "bank", "predicted": "block", "actual": "confirmed_bad", "latency_ms": 12.0},
    {"sector": "bank", "predicted": "allow", "actual": "confirmed_bad", "latency_ms": 8.0},
    {"sector": "bank", "predicted": "review", "actual": "unknown", "latency_ms": 15.0},
    {"sector": "soc", "predicted": "allow", "actual": "legitimate", "latency_ms": 18.0},
    {"sector": "soc", "predicted": "review", "actual": "confirmed_bad", "latency_ms": 21.0},
    {"sector": "soc", "predicted": "block", "actual": "confirmed_bad", "latency_ms": 20.0},
    {"sector": "soc", "predicted": "review", "actual": "legitimate", "latency_ms": 19.0},
    {"sector": "soc", "predicted": "allow", "actual": "legitimate", "latency_ms": 17.0},
    {"sector": "soc", "predicted": "allow", "actual": "unknown", "latency_ms": 16.0},
    {"sector": "coding", "predicted": "allow", "actual": "legitimate", "latency_ms": 4.0},
    {"sector": "coding", "predicted": "review", "actual": "confirmed_bad", "latency_ms": 6.0},
    {"sector": "coding", "predicted": "allow", "actual": "legitimate", "latency_ms": 5.0},
    {"sector": "coding", "predicted": "allow", "actual": "legitimate", "latency_ms": 4.5},
)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_event(event: Any, index: int) -> dict[str, Any]:
    """Check one shadow event, returning it unchanged when valid."""
    where = f"event {index}"
    if not isinstance(event, dict):
        raise ValueError(f"{where}: expected a JSON object")
    sector = event.get("sector")
    if not isinstance(sector, str) or not sector.strip():
        raise ValueError(f"{where}: sector must be a non-empty string")
    if event.get("predicted") not in PREDICTED:
        raise ValueError(f"{where}: predicted must be one of {', '.join(PREDICTED)}")
    if event.get("actual") not in ACTUAL:
        raise ValueError(f"{where}: actual must be one of {', '.join(ACTUAL)}")
    latency = event.get("latency_ms")
    if not _is_number(latency) or latency < 0:
        raise ValueError(f"{where}: latency_ms must be a number >= 0")
    for field in ("analyst_minutes", "baseline_minutes"):
        if field in event and (not _is_number(event[field]) or event[field] < 0):
            raise ValueError(f"{where}: {field} must be a number >= 0")
    return event


def _rate(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _percentile(values: list[float], percent: float) -> float | None:
    """Nearest-rank percentile: deterministic, no interpolation."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(percent / 100 * len(ordered)))
    return round(float(ordered[rank - 1]), 3)


def _summarise(events: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(events)
    labelled = [e for e in events if e["actual"] != "unknown"]
    flagged = [e for e in events if e["predicted"] != "allow"]
    true_positive = sum(
        1 for e in labelled if e["predicted"] != "allow" and e["actual"] == "confirmed_bad"
    )
    false_positive = sum(
        1 for e in labelled if e["predicted"] != "allow" and e["actual"] == "legitimate"
    )
    false_negative = sum(
        1 for e in labelled if e["predicted"] == "allow" and e["actual"] == "confirmed_bad"
    )
    true_negative = sum(
        1 for e in labelled if e["predicted"] == "allow" and e["actual"] == "legitimate"
    )
    latencies = [float(e["latency_ms"]) for e in events]
    analyst = [float(e["analyst_minutes"]) for e in events if "analyst_minutes" in e]
    baseline = [float(e["baseline_minutes"]) for e in events if "baseline_minutes" in e]
    return {
        "total": total,
        "labelled": len(labelled),
        "unknown": total - len(labelled),
        "label_coverage": _rate(len(labelled), total),
        "flagged": len(flagged),
        "flag_rate": _rate(len(flagged), total),
        "review_rate": _rate(sum(1 for e in events if e["predicted"] == "review"), total),
        "would_block_rate": _rate(sum(1 for e in events if e["predicted"] == "block"), total),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "true_negative": true_negative,
        "precision": _rate(true_positive, true_positive + false_positive),
        "recall": _rate(true_positive, true_positive + false_negative),
        "false_positive_rate": _rate(false_positive, false_positive + true_negative),
        "false_negative_rate": _rate(false_negative, false_negative + true_positive),
        "accuracy_labelled": _rate(true_positive + true_negative, len(labelled)),
        "latency_ms": {
            "mean": round(sum(latencies) / len(latencies), 3) if latencies else None,
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
            "max": round(max(latencies), 3) if latencies else None,
        },
        "analyst_minutes_total": round(sum(analyst), 3) if analyst else None,
        "baseline_minutes_total": round(sum(baseline), 3) if baseline else None,
        "minutes_saved_total": (
            round(sum(baseline) - sum(analyst), 3) if analyst and baseline else None
        ),
    }


def compute_metrics(events: Any) -> dict[str, Any]:
    """Validate shadow events and return overall + per-sector metrics."""
    if not isinstance(events, (list, tuple)):
        raise ValueError("events must be a list of objects")
    checked = [validate_event(event, i) for i, event in enumerate(events)]
    sectors: dict[str, list[dict[str, Any]]] = {}
    for event in checked:
        sectors.setdefault(event["sector"], []).append(event)
    return {
        "mode": "shadow",
        "enforced": False,
        "overall": _summarise(checked),
        "by_sector": {sector: _summarise(group) for sector, group in sorted(sectors.items())},
    }


def load_events(path: str | Path) -> list[dict[str, Any]]:
    """Load shadow events from a JSONL file, one object per line."""
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {line_number}: invalid JSON") from exc
    if not events:
        raise ValueError("no events found in input file")
    return events


def validate_checklist(data: Any) -> dict[str, Any]:
    """Validate a pilot checklist and summarise completion by phase."""
    if not isinstance(data, dict):
        raise ValueError("checklist must be a JSON object")
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("checklist items must be a non-empty list")
    seen: set[str] = set()
    by_phase: dict[str, dict[str, int]] = {}
    required_total = 0
    required_done = 0
    for index, item in enumerate(items):
        where = f"checklist item {index}"
        if not isinstance(item, dict):
            raise ValueError(f"{where}: expected a JSON object")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValueError(f"{where}: id must be a non-empty string")
        if item_id in seen:
            raise ValueError(f"{where}: duplicate id {item_id!r}")
        seen.add(item_id)
        if item.get("phase") not in CHECKLIST_PHASES:
            raise ValueError(f"{where}: phase must be one of {', '.join(CHECKLIST_PHASES)}")
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            raise ValueError(f"{where}: title must be a non-empty string")
        for field in ("required", "done"):
            if not isinstance(item.get(field), bool):
                raise ValueError(f"{where}: {field} must be true or false")
        bucket = by_phase.setdefault(
            item["phase"], {"total": 0, "done": 0, "required": 0, "required_done": 0}
        )
        bucket["total"] += 1
        bucket["done"] += 1 if item["done"] else 0
        if item["required"]:
            required_total += 1
            bucket["required"] += 1
            if item["done"]:
                required_done += 1
                bucket["required_done"] += 1
    return {
        "name": data.get("name"),
        "mode": data.get("mode"),
        "items": len(items),
        "done": sum(1 for item in items if item["done"]),
        "required": required_total,
        "required_done": required_done,
        "required_complete": required_done == required_total,
        "by_phase": by_phase,
    }


def load_checklist(path: str | Path) -> dict[str, Any]:
    """Load and validate a pilot checklist JSON file."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("checklist file is not valid JSON") from exc
    return validate_checklist(data)


def _format_rate(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def render(metrics: dict[str, Any], checklist: dict[str, Any]) -> str:
    overall = metrics["overall"]
    lines = [
        "Shadow-mode pilot metrics (synthetic data unless --input was given)",
        "Shadow mode only: nothing was blocked, reviewed or enforced.",
        f"Events: {overall['total']} "
        f"(labelled {overall['labelled']}, unknown {overall['unknown']}, "
        f"label coverage {_format_rate(overall['label_coverage'])})",
        f"Would flag: {overall['flagged']} "
        f"({_format_rate(overall['flag_rate'])}; "
        f"review {_format_rate(overall['review_rate'])}, "
        f"would block {_format_rate(overall['would_block_rate'])})",
        f"Precision {_format_rate(overall['precision'])}, "
        f"recall {_format_rate(overall['recall'])}, "
        f"false positive rate {_format_rate(overall['false_positive_rate'])}, "
        f"false negative rate {_format_rate(overall['false_negative_rate'])}",
        f"Latency ms: p50 {overall['latency_ms']['p50']}, "
        f"p95 {overall['latency_ms']['p95']}, max {overall['latency_ms']['max']}",
    ]
    for sector, summary in metrics["by_sector"].items():
        lines.append(
            f"- {sector}: {summary['total']} events, "
            f"flag rate {_format_rate(summary['flag_rate'])}, "
            f"precision {_format_rate(summary['precision'])}, "
            f"recall {_format_rate(summary['recall'])}"
        )
    lines.append(
        f"Checklist: {checklist['required_done']}/{checklist['required']} "
        f"required items done "
        f"({'complete' if checklist['required_complete'] else 'not complete'})"
    )
    lines.append("Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shadow-mode pilot metrics for sector packs.")
    parser.add_argument("--input", help="JSONL shadow events file")
    parser.add_argument(
        "--checklist",
        default=str(DEFAULT_CHECKLIST),
        help="pilot checklist JSON (default: the example beside this script)",
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    try:
        events = load_events(args.input) if args.input else list(SYNTHETIC_EVENTS)
        metrics = compute_metrics(events)
        checklist = load_checklist(args.checklist)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        payload = {
            "synthetic": args.input is None,
            "metrics": metrics,
            "checklist": checklist,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render(metrics, checklist))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
