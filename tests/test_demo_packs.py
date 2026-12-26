"""Sector pack demo tests: synthetic bank, SOC and coding records.

The demo is documentation that runs, so it is tested like code: the
seed data must pass the pack schemas, recall must find the record a
demo audience is shown, and the guardrail probe must keep refusing
credential-shaped fields.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_demo():
    path = ROOT / "examples" / "packs" / "demo_packs.py"
    spec = importlib.util.spec_from_file_location("pack_demo", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_all_sectors_seed_and_recall(tmp_path):
    module = _load_demo()
    result = module.demo(tmp_path / "demo.jsonl")
    assert result["synthetic"] is True
    assert [item["sector"] for item in result["sectors"]] == ["bank", "soc", "coding"]
    counts = {item["sector"]: item["count"] for item in result["sectors"]}
    assert counts == {"bank": 5, "soc": 5, "coding": 4}
    assert result["total_records"] == 14
    for item in result["sectors"]:
        assert item["saved"] == item["count"]
        assert item["hits"], item
        assert "Synthetic" in item["hits"][0] or item["sector"] == "coding"
    bank_hits = result["sectors"][0]["hits"]
    assert any("credential stuffing" in hit for hit in bank_hits)
    soc_hits = result["sectors"][1]["hits"]
    assert any("phishing" in hit for hit in soc_hits)
    coding_hits = result["sectors"][2]["hits"]
    assert any("JSONL" in hit for hit in coding_hits)


def test_demo_guardrail_refuses_password_field(tmp_path):
    module = _load_demo()
    result = module.demo(tmp_path / "demo.jsonl", sectors=("bank",))
    assert result["guardrail"] is not None
    assert "password" in result["guardrail"]
    # The refused record was not saved on top of the five seeds.
    assert result["total_records"] == 5


def test_demo_single_sector_and_unknown_sector(tmp_path):
    module = _load_demo()
    result = module.demo(tmp_path / "soc.jsonl", sectors=("soc",))
    assert [item["sector"] for item in result["sectors"]] == ["soc"]
    assert result["guardrail"] is None
    with pytest.raises(ValueError, match="unknown sector"):
        module.demo(tmp_path / "bad.jsonl", sectors=("hospital",))


def test_demo_cli_json_and_store(tmp_path, capsys):
    module = _load_demo()
    store = tmp_path / "kept.jsonl"
    assert module.main(["--sector", "coding", "--store", str(store), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total_records"] == 4
    assert store.exists()

    assert module.main(["--sector", "bank"]) == 0
    out = capsys.readouterr().out
    assert "synthetic data only" in out
    assert "Guardrail: password field refused" in out
    assert "Histic and Xylos Labs" in out
