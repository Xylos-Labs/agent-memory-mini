# Sector pack demo - bank, SOC and coding

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

A runnable demo of the pack SDK (`docs/PACK-SDK.md`): one
local-first core, three sector packs, synthetic data only, no
network and no API key. It shows the shape of the all-sector idea
without pretending to be a finished bank, SOC or coding product.

## Run it

From a checkout that includes the pack SDK:

```bash
python examples/packs/demo_packs.py
python examples/packs/demo_packs.py --sector bank
python examples/packs/demo_packs.py --sector soc
python examples/packs/demo_packs.py --sector coding
python examples/packs/demo_packs.py --json
```

By default the demo writes to a fresh temporary store and deletes
it on exit, so it never touches a real store. To keep the records
and inspect them with the normal CLI, dashboard or MCP server:

```bash
python examples/packs/demo_packs.py --store /tmp/demo.jsonl
agent-memory --store /tmp/demo.jsonl list
agent-memory --store /tmp/demo.jsonl recall "credential stuffing"
agent-memory packs list
agent-memory packs validate examples/packs/bank_pack.example.json
```

Running the demo twice against the same `--store` file saves the
synthetic records twice. Use a fresh store file for a clean run.

## What it shows

Each sector seeds schema-checked records into the same store,
separated by pack session (`pack-bank-example`, `pack-soc`,
`pack-coding`) and tags (`pack-...`, `sector-...`, `schema-...`),
then answers one recall question per sector:

- **Bank** - the pack is loaded from the JSON manifest
  `examples/packs/bank_pack.example.json`, exactly as a private
  bank pack would be delivered. Synthetic records: three SOC
  incidents (credential stuffing, phishing, card testing) and two
  human-reviewed login-risk decisions (step-up MFA for a new device
  in a new country, allow for a known device). Question: have we
  seen credential stuffing against the portal before?
- **SOC** - the built-in `soc` reference pack. Synthetic records:
  three incidents (phishing, VPN brute force, endpoint alert) and
  two indicators. Question: what happened in the phishing campaign
  against finance staff?
- **Coding** - the built-in `coding` reference pack. Synthetic
  records: two project decisions and two bugs. Question: why is
  the store one JSONL file by default?

The demo also runs one guardrail probe: it tries to save a bank
incident carrying a `password` field and shows the pack refusing
it before anything is written. A demo that only shows the happy
path proves little.

## Honest limits

- Every record is invented. There are no real customers, accounts,
  credentials, card numbers or incidents in the demo, and the seed
  data must never be replaced with real records in this file.
- The demo remembers and recalls. It does not block a login,
  isolate a host, score risk, call an identity system or decide
  anything. In a real deployment those actions stay with the
  bank, SOC or team systems and the humans who run them; the pack
  is the memory and evidence layer beside them.
- Connectors in the manifests are declarations a deployment wires
  up itself. The SDK and this demo make no network calls.
- No compliance claim is made for any sector. Bank, hospital,
  government and law packs are built the same way, privately,
  with sector legal and compliance review before any production
  claim, as `docs/PACK-SDK.md` states.
- Recall here is the core keyword and hybrid recall over fourteen
  synthetic records. It demonstrates the workflow, not a benchmark.

## Where to go next

- Define your own pack in Python: `examples/packs/custom_pack.py`.
- Define one as JSON and validate it:
  `agent-memory packs validate examples/packs/bank_pack.example.json`.
- Read the concepts, safety rules and entry-point packaging in
  `docs/PACK-SDK.md`.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
