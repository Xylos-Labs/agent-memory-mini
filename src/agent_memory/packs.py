"""Sector pack SDK: declarative packs on top of the memory core.

A pack is data, not a fork. It describes one sector's note shapes
(templates and record schemas), its guardrails (policies and hard
limits) and the connectors it expects, so the same local-first core
can serve coding, SOC, university, bank, hospital, government and
law deployments without sector code leaking into the core.

The SDK deliberately does three things only:

- describe a pack as a versioned manifest (Python objects or JSON),
- validate that manifest strictly before anything is saved, and
- apply it to a :class:`~agent_memory.api.Memory` handle so records
  are schema-checked, tagged and session-scoped consistently.

It does not run connectors, make network calls, or claim any
compliance. A connector entry is a declaration a deployment wires up
itself. Policies and hard limits are recorded and enforced where the
core can enforce them (for example forbidden field names); the rest
is documentation a human operator and reviewer must honour.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .api import Memory

SDK_VERSION = 1
ENTRY_POINT_GROUP = "agent_memory.packs"

#: Sectors named in the all-sector plan. Custom slug sectors are also
#: accepted, so a country or company pack is not blocked by this list.
KNOWN_SECTORS = (
    "coding",
    "soc",
    "university",
    "bank",
    "hospital",
    "government",
    "law",
)

CONNECTOR_KINDS = ("rest", "webhook", "siem", "ticketing", "identity", "file", "mcp")
CONNECTOR_DIRECTIONS = ("in", "out", "both")

_SLUG = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_FIELD = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")

#: Field names a pack record must never carry. The core already
#: redacts secret-shaped values before save; the SDK refuses the
#: field outright so a pack cannot normalise storing credentials.
DEFAULT_FORBIDDEN_FIELDS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "private_key",
    "access_key",
    "otp",
    "pin",
)
_FORBIDDEN_SUBSTRINGS = ("password", "secret", "private_key", "api_key", "token")


class PackValidationError(ValueError):
    """A pack manifest or record failed validation."""


@dataclass(frozen=True)
class PackTemplate:
    """A note shape: a body with one ``{text}`` slot and default tags."""

    name: str
    description: str
    body: str
    tags: tuple[str, ...] = ()

    def render(self, text: str) -> str:
        return self.body.format(text=text.strip())


@dataclass(frozen=True)
class RecordSchema:
    """One structured record type a pack can save.

    ``required_fields`` must be present and non-empty on every
    record; ``optional_fields`` may be present. Unknown fields are
    rejected, so a typo cannot silently become stored data.
    """

    name: str
    description: str
    required_fields: tuple[str, ...] = ()
    optional_fields: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    template: str | None = None
    policy: str | None = None


@dataclass(frozen=True)
class PackPolicy:
    """Guardrails for records saved under this policy.

    ``retention_days`` is declarative: the core retention commands
    enforce deletion, the pack only states the intended period.
    ``require_human_decision`` records that pack output supports a
    human decision and must never act on its own.
    """

    name: str
    description: str
    retention_days: int | None = None
    require_human_decision: bool = False
    forbidden_fields: tuple[str, ...] = DEFAULT_FORBIDDEN_FIELDS


@dataclass(frozen=True)
class ConnectorSpec:
    """A connector a deployment is expected to wire up.

    Declaration only. The SDK never opens a socket for a pack.
    """

    name: str
    kind: str
    direction: str
    description: str


@dataclass(frozen=True)
class SectorPack:
    """A versioned sector pack manifest."""

    name: str
    sector: str
    version: str
    description: str
    templates: tuple[PackTemplate, ...] = ()
    schemas: tuple[RecordSchema, ...] = ()
    policies: tuple[PackPolicy, ...] = ()
    connectors: tuple[ConnectorSpec, ...] = ()
    tags: tuple[str, ...] = ()
    hard_limits: tuple[str, ...] = ()
    requires_core: str = ">=0.14"

    def template(self, name: str) -> PackTemplate:
        for item in self.templates:
            if item.name == name:
                return item
        raise PackValidationError(
            f"unknown template {name!r} in pack {self.name!r}; "
            f"valid templates: {', '.join(t.name for t in self.templates) or 'none'}"
        )

    def schema(self, name: str) -> RecordSchema:
        for item in self.schemas:
            if item.name == name:
                return item
        raise PackValidationError(
            f"unknown schema {name!r} in pack {self.name!r}; "
            f"valid schemas: {', '.join(s.name for s in self.schemas) or 'none'}"
        )

    def policy(self, name: str) -> PackPolicy:
        for item in self.policies:
            if item.name == name:
                return item
        raise PackValidationError(f"unknown policy {name!r} in pack {self.name!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sdk_version": SDK_VERSION,
            "name": self.name,
            "sector": self.sector,
            "version": self.version,
            "description": self.description,
            "requires_core": self.requires_core,
            "tags": list(self.tags),
            "hard_limits": list(self.hard_limits),
            "templates": [
                {
                    "name": t.name,
                    "description": t.description,
                    "body": t.body,
                    "tags": list(t.tags),
                }
                for t in self.templates
            ],
            "schemas": [
                {
                    "name": s.name,
                    "description": s.description,
                    "required_fields": list(s.required_fields),
                    "optional_fields": list(s.optional_fields),
                    "tags": list(s.tags),
                    "template": s.template,
                    "policy": s.policy,
                }
                for s in self.schemas
            ],
            "policies": [
                {
                    "name": p.name,
                    "description": p.description,
                    "retention_days": p.retention_days,
                    "require_human_decision": p.require_human_decision,
                    "forbidden_fields": list(p.forbidden_fields),
                }
                for p in self.policies
            ],
            "connectors": [
                {
                    "name": c.name,
                    "kind": c.kind,
                    "direction": c.direction,
                    "description": c.description,
                }
                for c in self.connectors
            ],
        }

    @classmethod
    def from_dict(cls, data: Any) -> SectorPack:
        if not isinstance(data, dict):
            raise PackValidationError("pack manifest must be a JSON object")
        allowed = {
            "sdk_version",
            "name",
            "sector",
            "version",
            "description",
            "requires_core",
            "tags",
            "hard_limits",
            "templates",
            "schemas",
            "policies",
            "connectors",
        }
        unknown = sorted(set(data) - allowed)
        if unknown:
            raise PackValidationError(f"unknown manifest keys: {', '.join(unknown)}")
        sdk_version = data.get("sdk_version", SDK_VERSION)
        if sdk_version != SDK_VERSION:
            raise PackValidationError(
                f"unsupported sdk_version {sdk_version!r}; this SDK speaks {SDK_VERSION}"
            )
        try:
            pack = cls(
                name=_str(data, "name"),
                sector=_str(data, "sector"),
                version=_str(data, "version"),
                description=_str(data, "description"),
                requires_core=_str(data, "requires_core", ">=0.14"),
                tags=_str_tuple(data, "tags"),
                hard_limits=_str_tuple(data, "hard_limits"),
                templates=tuple(
                    PackTemplate(
                        name=_str(item, "name"),
                        description=_str(item, "description"),
                        body=_str(item, "body"),
                        tags=_str_tuple(item, "tags"),
                    )
                    for item in _items(data, "templates")
                ),
                schemas=tuple(
                    RecordSchema(
                        name=_str(item, "name"),
                        description=_str(item, "description"),
                        required_fields=_str_tuple(item, "required_fields"),
                        optional_fields=_str_tuple(item, "optional_fields"),
                        tags=_str_tuple(item, "tags"),
                        template=_opt_str(item, "template"),
                        policy=_opt_str(item, "policy"),
                    )
                    for item in _items(data, "schemas")
                ),
                policies=tuple(
                    PackPolicy(
                        name=_str(item, "name"),
                        description=_str(item, "description"),
                        retention_days=item.get("retention_days"),
                        require_human_decision=bool(item.get("require_human_decision", False)),
                        forbidden_fields=_str_tuple(
                            item, "forbidden_fields", DEFAULT_FORBIDDEN_FIELDS
                        ),
                    )
                    for item in _items(data, "policies")
                ),
                connectors=tuple(
                    ConnectorSpec(
                        name=_str(item, "name"),
                        kind=_str(item, "kind"),
                        direction=_str(item, "direction"),
                        description=_str(item, "description"),
                    )
                    for item in _items(data, "connectors")
                ),
            )
        except PackValidationError:
            raise
        except (AttributeError, TypeError, ValueError) as exc:
            raise PackValidationError(f"invalid pack manifest: {exc}") from exc
        assert_valid(pack)
        return pack


def _str(data: dict, key: str, default: str | None = None) -> str:
    value = data.get(key, default)
    if not isinstance(value, str):
        raise PackValidationError(f"manifest field {key!r} must be a string")
    return value


def _opt_str(data: dict, key: str) -> str | None:
    value = data.get(key)
    if value is not None and not isinstance(value, str):
        raise PackValidationError(f"manifest field {key!r} must be a string or null")
    return value


def _str_tuple(data: dict, key: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    value = data.get(key, list(default))
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        raise PackValidationError(f"manifest field {key!r} must be a list of strings")
    return tuple(value)


def _items(data: dict, key: str) -> list[dict]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise PackValidationError(f"manifest field {key!r} must be a list of objects")
    return value


def _duplicates(names: list[str]) -> list[str]:
    seen: set[str] = set()
    dupes: list[str] = []
    for name in names:
        if name in seen and name not in dupes:
            dupes.append(name)
        seen.add(name)
    return dupes


def validate_pack(pack: SectorPack) -> tuple[str, ...]:
    """Return every validation error in ``pack`` (empty means valid)."""
    errors: list[str] = []
    if not _SLUG.match(pack.name or ""):
        errors.append(f"pack name {pack.name!r} must be a lowercase slug")
    if not _SLUG.match(pack.sector or ""):
        errors.append(f"sector {pack.sector!r} must be a lowercase slug")
    if not _VERSION.match(pack.version or ""):
        errors.append(f"version {pack.version!r} must look like 1.2.3")
    if not pack.description.strip():
        errors.append("description must not be empty")
    if not pack.requires_core.strip():
        errors.append("requires_core must not be empty")
    for label, names in (
        ("template", [t.name for t in pack.templates]),
        ("schema", [s.name for s in pack.schemas]),
        ("policy", [p.name for p in pack.policies]),
        ("connector", [c.name for c in pack.connectors]),
    ):
        for name in names:
            if not _SLUG.match(name or ""):
                errors.append(f"{label} name {name!r} must be a lowercase slug")
        for dupe in _duplicates(names):
            errors.append(f"duplicate {label} name {dupe!r}")
    for template in pack.templates:
        if not template.description.strip():
            errors.append(f"template {template.name!r} needs a description")
        if template.body.count("{text}") != 1:
            errors.append(f"template {template.name!r} body must contain exactly one {{text}} slot")
        else:
            try:
                template.render("probe")
            except (KeyError, IndexError, ValueError) as exc:
                errors.append(f"template {template.name!r} body does not render: {exc}")
    template_names = {t.name for t in pack.templates}
    policy_names = {p.name for p in pack.policies}
    for schema in pack.schemas:
        if not schema.description.strip():
            errors.append(f"schema {schema.name!r} needs a description")
        fields = list(schema.required_fields) + list(schema.optional_fields)
        for field_name in fields:
            if not _FIELD.match(field_name or ""):
                errors.append(f"schema {schema.name!r} field {field_name!r} must be snake_case")
        for dupe in _duplicates(fields):
            errors.append(f"schema {schema.name!r} repeats field {dupe!r}")
        if schema.template is not None and schema.template not in template_names:
            errors.append(f"schema {schema.name!r} references unknown template {schema.template!r}")
        if schema.policy is not None and schema.policy not in policy_names:
            errors.append(f"schema {schema.name!r} references unknown policy {schema.policy!r}")
    for policy in pack.policies:
        if not policy.description.strip():
            errors.append(f"policy {policy.name!r} needs a description")
        if policy.retention_days is not None and (
            isinstance(policy.retention_days, bool)
            or not isinstance(policy.retention_days, int)
            or policy.retention_days <= 0
        ):
            errors.append(f"policy {policy.name!r} retention_days must be a positive integer")
        for field_name in policy.forbidden_fields:
            if not _FIELD.match(field_name or ""):
                errors.append(
                    f"policy {policy.name!r} forbidden field {field_name!r} must be snake_case"
                )
    for connector in pack.connectors:
        if connector.kind not in CONNECTOR_KINDS:
            errors.append(
                f"connector {connector.name!r} kind {connector.kind!r} must be one of "
                f"{', '.join(CONNECTOR_KINDS)}"
            )
        if connector.direction not in CONNECTOR_DIRECTIONS:
            errors.append(
                f"connector {connector.name!r} direction {connector.direction!r} "
                f"must be one of {', '.join(CONNECTOR_DIRECTIONS)}"
            )
        if not connector.description.strip():
            errors.append(f"connector {connector.name!r} needs a description")
    for limit in pack.hard_limits:
        if not limit.strip():
            errors.append("hard_limits entries must not be empty")
    return tuple(errors)


def assert_valid(pack: SectorPack) -> SectorPack:
    """Return ``pack`` if valid, else raise with every error listed."""
    errors = validate_pack(pack)
    if errors:
        raise PackValidationError(f"invalid pack {pack.name!r}: " + "; ".join(errors))
    return pack


def load_pack_file(path: str | Path) -> SectorPack:
    """Load and validate a pack manifest JSON file."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise PackValidationError(f"{path} is not valid JSON: {exc}") from exc
    return SectorPack.from_dict(data)


@dataclass
class PackRegistry:
    """A named collection of validated packs."""

    _packs: dict[str, SectorPack] = field(default_factory=dict)

    def register(self, pack: SectorPack, *, replace: bool = False) -> SectorPack:
        assert_valid(pack)
        if pack.name in self._packs and not replace:
            raise PackValidationError(f"pack {pack.name!r} is already registered")
        self._packs[pack.name] = pack
        return pack

    def get(self, name: str) -> SectorPack:
        try:
            return self._packs[name]
        except KeyError:
            raise PackValidationError(
                f"unknown pack {name!r}; registered: {', '.join(sorted(self._packs)) or 'none'}"
            ) from None

    def names(self) -> list[str]:
        return sorted(self._packs)

    def list(self) -> list[SectorPack]:
        return [self._packs[name] for name in self.names()]

    def __contains__(self, name: object) -> bool:
        return name in self._packs

    def __len__(self) -> int:
        return len(self._packs)


def _is_forbidden(field_name: str, policy: PackPolicy | None) -> bool:
    lowered = field_name.lower()
    forbidden = set(DEFAULT_FORBIDDEN_FIELDS)
    if policy is not None:
        forbidden.update(item.lower() for item in policy.forbidden_fields)
    return lowered in forbidden or any(part in lowered for part in _FORBIDDEN_SUBSTRINGS)


class PackHandle:
    """A validated pack bound to one Memory store.

    Records are saved through the normal core write path, so secret
    redaction, encryption and dedupe behave exactly as they do for
    plain notes. The pack layer adds schema checks, deterministic
    field rendering, pack tags and a pack session.
    """

    def __init__(self, memory: Memory, pack: SectorPack) -> None:
        self.memory = memory
        self.pack = assert_valid(pack)

    @property
    def session(self) -> str:
        return f"pack-{self.pack.name}"

    def _tags(self, schema: RecordSchema | None, extra: list[str] | None) -> list[str]:
        tags = [f"pack-{self.pack.name}", f"sector-{self.pack.sector}"]
        tags.extend(self.pack.tags)
        if schema is not None:
            tags.append(f"schema-{schema.name}")
            tags.extend(schema.tags)
        tags.extend(extra or [])
        cleaned: list[str] = []
        for tag in tags:
            value = str(tag).strip().lower()
            if value and value not in cleaned:
                cleaned.append(value)
        return cleaned

    def validate_fields(self, schema_name: str, fields: dict[str, Any] | None) -> dict[str, Any]:
        """Check ``fields`` against a schema; return the cleaned mapping."""
        schema = self.pack.schema(schema_name)
        policy = self.pack.policy(schema.policy) if schema.policy else None
        values = dict(fields or {})
        allowed = set(schema.required_fields) | set(schema.optional_fields)
        unknown = sorted(set(values) - allowed)
        if unknown:
            raise PackValidationError(
                f"schema {schema.name!r} does not allow fields: {', '.join(unknown)}"
            )
        for name in values:
            if _is_forbidden(name, policy):
                raise PackValidationError(
                    f"field {name!r} is forbidden: packs never store credentials"
                )
        cleaned: dict[str, Any] = {}
        for name in schema.required_fields + schema.optional_fields:
            if name not in values:
                if name in schema.required_fields:
                    raise PackValidationError(f"schema {schema.name!r} requires field {name!r}")
                continue
            value = values[name]
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise PackValidationError(f"field {name!r} must be a string or number")
            if isinstance(value, str):
                value = " ".join(value.split())
                if not value and name in schema.required_fields:
                    raise PackValidationError(
                        f"schema {schema.name!r} requires a non-empty {name!r}"
                    )
                if not value:
                    continue
            cleaned[name] = value
        return cleaned

    def remember(
        self,
        schema_name: str,
        text: str,
        *,
        fields: dict[str, Any] | None = None,
        tags: list[str] | None = None,
    ) -> dict:
        """Save one schema-checked record and return the stored note."""
        if not text or not text.strip():
            raise PackValidationError("record text must not be empty")
        schema = self.pack.schema(schema_name)
        cleaned = self.validate_fields(schema_name, fields)
        body = text.strip()
        if schema.template:
            body = self.pack.template(schema.template).render(body)
        if cleaned:
            lines = [body, ""]
            lines.extend(f"{name}: {cleaned[name]}" for name in cleaned)
            body = "\n".join(lines)
        return self.memory.remember(body, tags=self._tags(schema, tags), session=self.session)

    def remember_template(
        self, template_name: str, text: str, *, tags: list[str] | None = None
    ) -> dict:
        """Save a free-text note shaped by a pack template."""
        if not text or not text.strip():
            raise PackValidationError("record text must not be empty")
        template = self.pack.template(template_name)
        extra = list(template.tags) + list(tags or [])
        return self.memory.remember(
            template.render(text),
            tags=self._tags(None, extra),
            session=self.session,
        )

    def recall(self, query: str, *, limit: int = 5, schema_name: str | None = None) -> list:
        """Recall pack records only, optionally one schema."""
        tag = f"schema-{schema_name}" if schema_name else f"pack-{self.pack.name}"
        if schema_name:
            self.pack.schema(schema_name)
        return self.memory.recall(query, limit=limit, session=self.session, tag=tag)

    def count(self, *, schema_name: str | None = None) -> int:
        tag = f"schema-{schema_name}" if schema_name else f"pack-{self.pack.name}"
        if schema_name:
            self.pack.schema(schema_name)
        return self.memory.count(session=self.session, tag=tag)


def apply_pack(memory: Memory, pack: SectorPack) -> PackHandle:
    """Bind a validated pack to a Memory handle."""
    return PackHandle(memory, pack)


def discover_entry_point_packs(
    registry: PackRegistry | None = None, *, group: str = ENTRY_POINT_GROUP
) -> PackRegistry:
    """Load packs other packages advertise via entry points.

    Explicit only, never automatic: loading an entry point executes
    that package's code, so call this only for packages the operator
    trusts. Each entry point must resolve to a SectorPack or to a
    zero-argument callable returning one.
    """
    from importlib import metadata

    target = registry if registry is not None else PackRegistry()
    entry_points = metadata.entry_points(group=group)
    for entry_point in entry_points:
        loaded = entry_point.load()
        pack = loaded() if callable(loaded) and not isinstance(loaded, SectorPack) else loaded
        if not isinstance(pack, SectorPack):
            raise PackValidationError(
                f"entry point {entry_point.name!r} did not provide a SectorPack"
            )
        target.register(pack)
    return target


_CODING = SectorPack(
    name="coding",
    sector="coding",
    version="0.1.0",
    description="Reference pack for coding agents: decisions, bugs and handovers.",
    tags=("coding",),
    templates=(
        PackTemplate(
            name="decision",
            description="A project decision and why it was made.",
            body="Decision: {text}\nContext:\nRationale:",
            tags=("decision",),
        ),
        PackTemplate(
            name="handover",
            description="A session handover for the next agent or developer.",
            body="Handover: {text}\nDone:\nNext:\nWatch out:",
            tags=("handover",),
        ),
    ),
    schemas=(
        RecordSchema(
            name="decision",
            description="One project decision with its scope.",
            required_fields=("project", "scope"),
            optional_fields=("owner",),
            tags=("decision",),
            template="decision",
            policy="standard",
        ),
        RecordSchema(
            name="bug",
            description="One bug with reproduction context.",
            required_fields=("project", "severity"),
            optional_fields=("component",),
            tags=("bug",),
            policy="standard",
        ),
    ),
    policies=(
        PackPolicy(
            name="standard",
            description="Local-first project memory; secrets are never stored.",
        ),
    ),
    connectors=(
        ConnectorSpec(
            name="mcp",
            kind="mcp",
            direction="both",
            description="Coding agents read and write through the MCP server.",
        ),
    ),
    hard_limits=("Never store credentials, tokens or private keys in a note.",),
)

_SOC = SectorPack(
    name="soc",
    sector="soc",
    version="0.1.0",
    description="Reference pack for security operations incident memory.",
    tags=("soc", "incident"),
    templates=(
        PackTemplate(
            name="incident",
            description="One security incident and its current state.",
            body="Incident: {text}\nImpact:\nEvidence:\nDecision:\nNext:",
            tags=("incident",),
        ),
        PackTemplate(
            name="handover",
            description="A shift handover between analysts.",
            body="Shift handover: {text}\nOpen incidents:\nWatch list:",
            tags=("handover",),
        ),
    ),
    schemas=(
        RecordSchema(
            name="incident",
            description="One incident with severity and status.",
            required_fields=("severity", "status"),
            optional_fields=("source", "asset"),
            tags=("incident",),
            template="incident",
            policy="evidence",
        ),
        RecordSchema(
            name="indicator",
            description="One observed indicator and where it was seen.",
            required_fields=("indicator_type", "source"),
            optional_fields=("confidence",),
            tags=("indicator",),
            policy="evidence",
        ),
    ),
    policies=(
        PackPolicy(
            name="evidence",
            description="Incident evidence is kept for audit; analysts decide, "
            "the pack only remembers.",
            retention_days=365,
            require_human_decision=True,
        ),
    ),
    connectors=(
        ConnectorSpec(
            name="siem-export",
            kind="siem",
            direction="in",
            description="Deployment feeds selected SIEM alerts in as incidents.",
        ),
        ConnectorSpec(
            name="ticketing",
            kind="ticketing",
            direction="both",
            description="Deployment links incidents to tickets it already runs.",
        ),
    ),
    hard_limits=(
        "Support tool only: it never blocks, isolates or accuses on its own.",
        "Never store credentials or raw secrets as indicators.",
    ),
)

_UNIVERSITY = SectorPack(
    name="university",
    sector="university",
    version="0.1.0",
    description="Reference pack for research groups and student support memory.",
    tags=("university", "research"),
    templates=(
        PackTemplate(
            name="lab-note",
            description="One lab or research group note.",
            body="Lab note: {text}\nResult:\nNext step:",
            tags=("lab",),
        ),
    ),
    schemas=(
        RecordSchema(
            name="lab-note",
            description="One lab note tied to a project.",
            required_fields=("project",),
            optional_fields=("supervisor", "grant"),
            tags=("lab",),
            template="lab-note",
            policy="standard",
        ),
        RecordSchema(
            name="advising",
            description="One student advising note, minimised by design.",
            required_fields=("topic",),
            optional_fields=("course",),
            tags=("advising",),
            policy="standard",
        ),
    ),
    policies=(
        PackPolicy(
            name="standard",
            description="Minimise student data; keep research decisions auditable.",
            retention_days=730,
            require_human_decision=True,
        ),
    ),
    connectors=(
        ConnectorSpec(
            name="file-import",
            kind="file",
            direction="in",
            description="Deployment imports lab notes from files it controls.",
        ),
    ),
    hard_limits=("Advising notes support staff; they never grade or discipline a student.",),
)

#: Reference packs shipped with the SDK. They are starting points a
#: deployment adapts, not finished sector products, and they make no
#: compliance claim for any sector.
BUILTIN_PACKS: dict[str, SectorPack] = {pack.name: pack for pack in (_CODING, _SOC, _UNIVERSITY)}


def builtin_registry() -> PackRegistry:
    """A registry pre-loaded with the reference packs."""
    registry = PackRegistry()
    for pack in BUILTIN_PACKS.values():
        registry.register(pack)
    return registry


__all__ = [
    "BUILTIN_PACKS",
    "CONNECTOR_DIRECTIONS",
    "CONNECTOR_KINDS",
    "DEFAULT_FORBIDDEN_FIELDS",
    "ENTRY_POINT_GROUP",
    "KNOWN_SECTORS",
    "SDK_VERSION",
    "ConnectorSpec",
    "PackHandle",
    "PackPolicy",
    "PackRegistry",
    "PackTemplate",
    "PackValidationError",
    "RecordSchema",
    "SectorPack",
    "apply_pack",
    "assert_valid",
    "builtin_registry",
    "discover_entry_point_packs",
    "load_pack_file",
    "validate_pack",
]
