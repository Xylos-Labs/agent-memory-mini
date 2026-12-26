"""Shadow-mode pilot metrics tests: synthetic events and checklist.

The pilot guide is documentation that runs, so its maths is tested
like code: unknown labels must never leak into the confusion matrix,
rates must match hand-computed values, and the example checklist
must stay valid against the validator the guide tells pilots to use.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_metrics():
    path = ROOT / "examples" / "packs" / "pilot_metrics.py"
    spec = importlib.util.spec_from_file_location("pilot_metrics", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _event(predicted, actual, latency=10.0, sector="bank", **extra):
    return {
        "sector": sector,
        "predicted": predicted,
        "actual": actual,
        "latency_ms": latency,
        **extra,
    }


def test_synthetic_metrics_match_hand_computed_values():
    module = _load_metrics()
    metrics = module.compute_metrics(list(module.SYNTHETIC_EVENTS))
    assert metrics["mode"] == "shadow"
    assert metrics["enforced"] is False
    overall = metrics["overall"]
    assert overall["total"] == 18
    assert overall["labelled"] == 16
    assert overall["unknown"] == 2
    assert overall["label_coverage"] == 0.8889
    assert overall["true_positive"] == 5
    assert overall["false_positive"] == 2
    assert overall["false_negative"] == 1
    assert overall["true_negative"] == 8
    assert overall["precision"] == round(5 / 7, 4)
    assert overall["recall"] == round(5 / 6, 4)
    assert overall["false_positive_rate"] == 0.2
    assert set(metrics["by_sector"]) == {"bank", "coding", "soc"}
    assert metrics["by_sector"]["bank"]["total"] == 8


def test_unknown_labels_never_enter_confusion_matrix():
    module = _load_metrics()
    metrics = module.compute_metrics(
        [
            _event("block", "unknown"),
            _event("allow", "unknown"),
            _event("review", "confirmed_bad"),
        ]
    )
    overall = metrics["overall"]
    assert overall["labelled"] == 1
    assert overall["true_positive"] == 1
    assert overall["false_positive"] == 0
    assert overall["precision"] == 1.0
    assert overall["flag_rate"] == round(2 / 3, 4)


def test_empty_and_unlabelled_rates_are_none_not_zero():
    module = _load_metrics()
    empty = module.compute_metrics([])["overall"]
    assert empty["total"] == 0
    assert empty["precision"] is None
    assert empty["latency_ms"]["p95"] is None
    unlabelled = module.compute_metrics([_event("allow", "unknown")])["overall"]
    assert unlabelled["recall"] is None
    assert unlabelled["accuracy_labelled"] is None


def test_latency_percentiles_and_minutes_saved():
    module = _load_metrics()
    events = [
        _event(
            "allow",
            "legitimate",
            latency=float(value),
            analyst_minutes=2.0,
            baseline_minutes=5.0,
        )
        for value in range(1, 21)
    ]
    overall = module.compute_metrics(events)["overall"]
    assert overall["latency_ms"]["p50"] == 10.0
    assert overall["latency_ms"]["p95"] == 19.0
    assert overall["latency_ms"]["max"] == 20.0
    assert overall["minutes_saved_total"] == 60.0


def test_invalid_events_raise_clear_errors():
    module = _load_metrics()
    with pytest.raises(ValueError, match="predicted"):
        module.compute_metrics([_event("deny", "legitimate")])
    with pytest.raises(ValueError, match="actual"):
        module.compute_metrics([_event("allow", "probably-fine")])
    with pytest.raises(ValueError, match="latency_ms"):
        module.compute_metrics([_event("allow", "legitimate", latency=-1)])
    with pytest.raises(ValueError, match="sector"):
        module.compute_metrics([_event("allow", "legitimate", sector=" ")])


def test_example_checklist_is_valid_and_incomplete():
    module = _load_metrics()
    summary = module.load_checklist(module.DEFAULT_CHECKLIST)
    assert summary["mode"] == "shadow"
    assert summary["items"] == 22
    assert summary["required"] == 19
    assert summary["required_done"] == 0
    assert summary["required_complete"] is False
    assert set(summary["by_phase"]) == set(module.CHECKLIST_PHASES)


def test_checklist_rejects_duplicates_and_bad_phases():
    module = _load_metrics()
    item = {
        "id": "a",
        "phase": "discovery",
        "title": "Owner named",
        "required": True,
        "done": True,
    }
    with pytest.raises(ValueError, match="duplicate"):
        module.validate_checklist({"items": [item, dict(item)]})
    bad = dict(item, phase="launch")
    with pytest.raises(ValueError, match="phase"):
        module.validate_checklist({"items": [bad]})


def test_cli_synthetic_json_and_input_file(tmp_path, capsys):
    module = _load_metrics()
    assert module.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["synthetic"] is True
    assert payload["metrics"]["enforced"] is False
    assert payload["checklist"]["items"] == 22

    events_file = tmp_path / "events.jsonl"
    events_file.write_text(
        json.dumps(_event("review", "confirmed_bad"))
        + "\n\n"
        + json.dumps(_event("allow", "legitimate"))
        + "\n",
        encoding="utf-8",
    )
    assert module.main(["--input", str(events_file)]) == 0
    out = capsys.readouterr().out
    assert "Shadow mode only" in out
    assert "Histic and Xylos Labs" in out

    bad_file = tmp_path / "bad.jsonl"
    bad_file.write_text("not json\n", encoding="utf-8")
    assert module.main(["--input", str(bad_file)]) == 2
