# Pack SDK examples

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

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
