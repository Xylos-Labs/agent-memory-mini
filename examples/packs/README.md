# Pack SDK examples

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

- `demo_packs.py` is the runnable sector demo: bank (from the JSON
  manifest below), SOC and coding (built-in reference packs) seeded
  with synthetic records into one store, one recall question per
  sector, plus a guardrail probe that shows a `password` field being
  refused. Offline, no API key, temporary store by default. See
  `docs/DEMO-PACKS.md`.

```bash
python examples/packs/demo_packs.py
python examples/packs/demo_packs.py --sector bank
python examples/packs/demo_packs.py --json
```

- `custom_pack.py` defines a research-lab pack in Python, saves one
  schema-checked record and recalls it. Offline, no API key.
- `bank_pack.example.json` is a synthetic example manifest for a bank
  SOC pack. Validate it with:

```bash
agent-memory packs validate examples/packs/bank_pack.example.json
agent-memory packs list
agent-memory packs show soc
```

The bank file is an example of the manifest shape only. It is not a
bank product and makes no compliance claim. See `docs/PACK-SDK.md`.
