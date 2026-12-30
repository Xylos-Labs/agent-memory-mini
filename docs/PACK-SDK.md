# Pack SDK - sector packs on the agent-memory-mini core

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

One open-source core for everyone. Sector packs on top, as data, not
as forks. A pack describes one sector's note shapes, guardrails and
expected connectors, so coding, SOC, university, bank, hospital,
government and law deployments share the same local-first engine:
remember, recall, point-in-time resolve, secret redaction,
encryption, auth roles, audit log, dashboard, MCP and plugins.

A pack is a memory and evidence layer. It does not replace a bank
core, a hospital record system, a court system, a SIEM or a coding
agent, and shipping a manifest makes no compliance claim for any
sector. Compliance is earned per deployment, with evidence.

## Quickstart

```python
from agent_memory import Memory, apply_pack, builtin_registry

memory = Memory()  # same store resolution as the CLI
soc = apply_pack(memory, builtin_registry().get("soc"))

soc.remember(
    "incident",
    "Credential stuffing wave against the customer portal",
    fields={"severity": "high", "status": "investigating", "source": "siem"},
)
hits = soc.recall("credential stuffing portal", schema_name="incident")
```

Records go through the normal core write path, so secret redaction,
encryption and dedupe behave exactly as for plain notes. The pack
layer adds schema checks, deterministic field rendering, pack tags
(`pack-soc`, `sector-soc`, `schema-incident`) and a pack session
(`pack-soc`), so pack records stay separable in a shared store and
visible to the CLI, dashboard and MCP server.

Command line:

```bash
agent-memory packs list
agent-memory packs show soc
agent-memory packs validate examples/packs/bank_pack.example.json
agent-memory packs list --json
# Same JSON manifests with --format json
agent-memory packs list --format json
```

## Concepts

- **SectorPack** - the versioned manifest: name, sector, version,
  description, templates, schemas, policies, connectors, tags,
  hard limits and the core version it requires.
- **PackTemplate** - a note shape with exactly one `{text}` slot and
  default tags, for free-text records that should stay consistent.
- **RecordSchema** - one structured record type. Required fields
  must be present and non-empty, optional fields may be present,
  unknown fields are rejected, and values must be strings or
  numbers. A schema may name a template and a policy.
- **PackPolicy** - guardrails: an intended retention period in days
  (declarative; the core retention commands enforce deletion),
  whether a human must decide, and forbidden field names.
- **ConnectorSpec** - a connector a deployment is expected to wire
  up (rest, webhook, siem, ticketing, identity, file, mcp; in, out
  or both). Declaration only: the SDK never opens a socket.
- **Hard limits** - plain-language lines a reviewer reads first,
  for example "support tool only, never diagnosis or treatment
  advice" for a hospital pack. They are part of the manifest so
  they travel with the pack and show in `packs show`.

## Safety rules built into the SDK

- Credential-shaped field names are refused outright, before save:
  password, secret, token, api_key, private_key, otp, pin and
  anything containing password, secret, private_key or api_key.
  A pack cannot normalise storing credentials. The core secret
  redaction still runs on note text as a second line of defence.
- Manifests are validated strictly: slug names, a `1.2.3` style
  version, no duplicate template, schema, policy or connector
  names, snake_case fields, template and policy references that
  exist, positive retention, known connector kinds and directions,
  and no unknown manifest keys, so a typo fails loudly.
- A manifest carries `sdk_version`. This SDK speaks version 1 and
  refuses anything else instead of guessing.
- Entry-point discovery is explicit, never automatic. Loading an
  entry point executes that package's code, so
  `discover_entry_point_packs()` is a deliberate operator choice
  for trusted packages only:

```python
from agent_memory.packs import discover_entry_point_packs

registry = discover_entry_point_packs()  # group: agent_memory.packs
```

  A pack package advertises itself in its own `pyproject.toml`:

```toml
[project.entry-points."agent_memory.packs"]
my-pack = "my_package.packs:build_pack"
```

  The entry point resolves to a `SectorPack`, or to a
  zero-argument callable returning one. It is validated on load.

## Defining a pack

In Python, as in `examples/packs/custom_pack.py`, or as JSON, as in
`examples/packs/bank_pack.example.json`. Both forms are the same
manifest: `pack.to_dict()` writes JSON-ready data and
`SectorPack.from_dict(data)` and `load_pack_file(path)` read it back
with full validation.

Sector order from the all-sector plan, easiest proof first: coding,
university, SOC, fintech and bank, law, hospital, government. The
SDK ships three reference packs - `coding`, `soc` and `university`.
They are starting points a deployment adapts, not finished sector
products. Bank, hospital, government and law packs are built the
same way, privately, with sector legal and compliance review
before any production claim.

## What the SDK does not do

- It does not run connectors or make network calls.
- It does not decide anything in a regulated workflow. Where a
  policy sets `require_human_decision`, the pack remembers and the
  human decides.
- It does not grant compliance, certification or regulatory
  approval. Those come from the deployment, its controls and its
  reviewers, in writing.
- It does not change core behaviour for plain notes. Packs are
  opt-in; existing stores, CLI commands and plugins are unchanged.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
