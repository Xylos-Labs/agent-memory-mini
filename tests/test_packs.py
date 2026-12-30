"""Pack SDK tests: manifest validation, registry, handle, CLI, examples."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from agent_memory import Memory
from agent_memory.__main__ import main
from agent_memory.packs import (
    BUILTIN_PACKS,
    ConnectorSpec,
    PackPolicy,
    PackRegistry,
    PackTemplate,
    PackValidationError,
    RecordSchema,
    SectorPack,
    apply_pack,
    builtin_registry,
    discover_entry_point_packs,
    load_pack_file,
    validate_pack,
)

ROOT = Path(__file__).resolve().parent.parent


def _pack(**overrides):
    data = {
        "name": "demo",
        "sector": "coding",
        "version": "0.1.0",
        "description": "Demo pack.",
        "templates": (PackTemplate(name="note", description="A note.", body="Note: {text}"),),
        "schemas": (
            RecordSchema(
                name="item",
                description="One item.",
                required_fields=("project",),
                optional_fields=("owner", "count"),
                template="note",
                policy="standard",
            ),
        ),
        "policies": (PackPolicy(name="standard", description="Standard."),),
    }
    data.update(overrides)
    return SectorPack(**data)


def test_builtin_packs_are_valid_reference_packs():
    assert sorted(BUILTIN_PACKS) == ["coding", "soc", "university"]
    for pack in BUILTIN_PACKS.values():
        assert validate_pack(pack) == ()
        assert pack.hard_limits
    registry = builtin_registry()
    assert registry.names() == ["coding", "soc", "university"]
    assert len(registry) == 3
    assert "soc" in registry
    assert registry.get("soc").sector == "soc"
    assert [pack.name for pack in registry.list()] == registry.names()


def test_registry_rejects_duplicates_and_unknown():
    registry = PackRegistry()
    registry.register(_pack())
    with pytest.raises(PackValidationError, match="already registered"):
        registry.register(_pack())
    registry.register(_pack(version="0.2.0"), replace=True)
    assert registry.get("demo").version == "0.2.0"
    with pytest.raises(PackValidationError, match="unknown pack"):
        registry.get("nope")


def test_validation_collects_errors():
    bad = _pack(
        name="Bad Name",
        sector="Bad Sector",
        version="v1",
        description=" ",
        templates=(
            PackTemplate(name="note", description="", body="no slot"),
            PackTemplate(name="note", description="dupe", body="{text} {text}"),
        ),
        schemas=(
            RecordSchema(
                name="item",
                description="",
                required_fields=("Bad-Field", "project", "project"),
                template="missing",
                policy="missing",
            ),
        ),
        policies=(PackPolicy(name="standard", description="", retention_days=0),),
        connectors=(
            ConnectorSpec(name="x", kind="carrier-pigeon", direction="sideways", description=""),
        ),
        hard_limits=("",),
    )
    errors = validate_pack(bad)
    joined = "; ".join(errors)
    for fragment in (
        "lowercase slug",
        "must look like 1.2.3",
        "description must not be empty",
        "duplicate template",
        "exactly one",
        "snake_case",
        "repeats field",
        "unknown template",
        "unknown policy",
        "retention_days",
        "carrier-pigeon",
        "sideways",
        "hard_limits",
    ):
        assert fragment in joined


def test_manifest_round_trip_and_strict_keys(tmp_path):
    pack = BUILTIN_PACKS["soc"]
    data = pack.to_dict()
    assert SectorPack.from_dict(json.loads(json.dumps(data))) == pack
    path = tmp_path / "soc.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_pack_file(path) == pack

    broken = dict(data, surprise=True)
    with pytest.raises(PackValidationError, match="unknown manifest keys"):
        SectorPack.from_dict(broken)
    with pytest.raises(PackValidationError, match="sdk_version"):
        SectorPack.from_dict(dict(data, sdk_version=99))
    with pytest.raises(PackValidationError, match="JSON object"):
        SectorPack.from_dict(["not", "a", "dict"])
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{nope", encoding="utf-8")
    with pytest.raises(PackValidationError, match="not valid JSON"):
        load_pack_file(bad_json)
    with pytest.raises(PackValidationError, match="must be a string"):
        SectorPack.from_dict(dict(data, name=3))
    with pytest.raises(PackValidationError, match="list of strings"):
        SectorPack.from_dict(dict(data, tags="soc"))
    with pytest.raises(PackValidationError, match="list of objects"):
        SectorPack.from_dict(dict(data, schemas=["item"]))


def test_handle_saves_schema_checked_tagged_records(tmp_path):
    memory = Memory(store=tmp_path / "memory.jsonl")
    handle = apply_pack(memory, _pack())
    saved = handle.remember("item", "Deploy gate decision", fields={"project": "core", "count": 2})
    assert saved["session"] == "pack-demo"
    assert "pack-demo" in saved["tags"]
    assert "sector-coding" in saved["tags"]
    assert "schema-item" in saved["tags"]
    assert "Note: Deploy gate decision" in saved["text"]
    assert "project: core" in saved["text"]
    assert handle.count() == 1
    assert handle.count(schema_name="item") == 1
    hits = handle.recall("deploy gate", schema_name="item")
    assert hits and hits[0]["id"] == saved["id"]
    # Pack records stay visible through the plain API and CLI store.
    assert memory.count(session="pack-demo") == 1

    templated = handle.remember_template("note", "Free text handover")
    assert templated["text"].startswith("Note: Free text")
    assert handle.count() == 2


def test_handle_rejects_bad_records_and_saves_nothing(tmp_path):
    memory = Memory(store=tmp_path / "memory.jsonl")
    handle = apply_pack(memory, _pack())
    cases = [
        ("missing", "text", {"project": "x"}),
        ("item", "  ", {"project": "x"}),
        ("item", "text", {}),
        ("item", "text", {"project": "  "}),
        ("item", "text", {"project": "x", "surprise": "y"}),
        ("item", "text", {"project": ["x"]}),
        ("item", "text", {"project": True}),
    ]
    for schema, text, fields in cases:
        with pytest.raises(PackValidationError):
            handle.remember(schema, text, fields=fields)
    with pytest.raises(PackValidationError, match="unknown template"):
        handle.remember_template("nope", "text")
    with pytest.raises(PackValidationError, match="unknown schema"):
        handle.recall("text", schema_name="nope")
    assert memory.count() == 0


def test_forbidden_fields_are_refused(tmp_path):
    pack = _pack(
        schemas=(
            RecordSchema(
                name="item",
                description="One item.",
                required_fields=("project",),
                optional_fields=("user_password", "api_token_hint"),
                policy="standard",
            ),
        )
    )
    handle = apply_pack(Memory(store=tmp_path / "m.jsonl"), pack)
    for field_name in ("user_password", "api_token_hint"):
        with pytest.raises(PackValidationError, match="forbidden"):
            handle.remember("item", "text", fields={"project": "x", field_name: "value"})


def test_entry_point_discovery_is_explicit(monkeypatch):
    class FakeEntryPoint:
        def __init__(self, name, value):
            self.name = name
            self._value = value

        def load(self):
            return self._value

    from agent_memory import packs as packs_mod

    fake = [
        FakeEntryPoint("demo", _pack()),
        FakeEntryPoint("made", lambda: _pack(name="made")),
    ]
    monkeypatch.setattr("importlib.metadata.entry_points", lambda group=None: fake)
    registry = discover_entry_point_packs()
    assert registry.names() == ["demo", "made"]
    assert packs_mod.ENTRY_POINT_GROUP == "agent_memory.packs"

    monkeypatch.setattr(
        "importlib.metadata.entry_points",
        lambda group=None: [FakeEntryPoint("bad", object())],
    )
    with pytest.raises(PackValidationError, match="did not provide"):
        discover_entry_point_packs()


def test_cli_packs_list_show_validate(tmp_path, capsys):
    assert main(["packs", "list"]) == 0
    out = capsys.readouterr().out
    assert "coding" in out and "soc" in out and "university" in out

    assert main(["packs", "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [item["name"] for item in listed] == ["coding", "soc", "university"]

    assert main(["packs", "list", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == listed

    with pytest.raises(SystemExit) as exc:
        main(["packs", "list", "--format", "xml"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err

    assert main(["packs", "show", "soc"]) == 0
    shown = capsys.readouterr().out
    assert "incident" in shown and "Hard limits" in shown

    assert main(["packs", "show", "soc", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "soc"

    assert main(["packs", "show", "nope"]) == 2
    assert "unknown pack" in capsys.readouterr().err

    manifest = tmp_path / "demo.json"
    manifest.write_text(json.dumps(_pack().to_dict()), encoding="utf-8")
    assert main(["packs", "validate", str(manifest)]) == 0
    assert "valid" in capsys.readouterr().out

    assert main(["packs", "validate", str(manifest), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True

    manifest.write_text(json.dumps({"name": "x"}), encoding="utf-8")
    assert main(["packs", "validate", str(manifest)]) == 2
    assert "error:" in capsys.readouterr().err

    assert main(["packs", "validate", str(tmp_path / "missing.json")]) == 2
    assert "error:" in capsys.readouterr().err


def _load_example(name):
    path = ROOT / "examples" / "packs" / name
    spec = importlib.util.spec_from_file_location(f"pack_example_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_custom_pack_example_round_trip(tmp_path):
    module = _load_example("custom_pack.py")
    pack = module.build_pack()
    assert validate_pack(pack) == ()
    result = module.demo(tmp_path / "memory.jsonl")
    assert result["count"] == 1
    assert result["hits"]


def test_bank_example_manifest_is_valid_and_honest():
    path = ROOT / "examples" / "packs" / "bank_pack.example.json"
    pack = load_pack_file(path)
    assert pack.sector == "bank"
    assert any("example" in limit.lower() for limit in pack.hard_limits)
    assert any(policy.require_human_decision for policy in pack.policies)
