# Releasing agent-memory-mini

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

Releases are published from GitHub Actions with short-lived OIDC
credentials. There is no long-lived PyPI token in this repository, and
none should be added.

## How a release is published

1. Bump `__version__` in `src/agent_memory/__init__.py`, both version
   fields in `server.json`, and move the CHANGELOG Unreleased section
   to the new version with the release date. Land that as a normal PR
   with green CI.
2. Create the GitHub release `vX.Y.Z` from `main`, marked Latest.
3. The release triggers two workflows:
   - `publish.yml` builds the sdist and wheel, creates a signed
     GitHub build-provenance attestation for `dist/*`, then publishes
     to PyPI through Trusted Publishing (OIDC). PyPI records its own
     PEP 740 attestation for the uploaded files.
   - `publish-mcp-registry.yml` checks `server.json` matches the tag,
     installs a pinned `mcp-publisher` version over HTTPS, and
     publishes to the MCP Registry with GitHub OIDC.
4. Verify all three places before announcing: the GitHub release is
   Latest, PyPI shows the new version as the latest release, and the
   MCP Registry lists the new version with `isLatest` true.

## Verifying a downloaded release

Anyone can check that a wheel or sdist really came from this
repository's release workflow:

```bash
pip download agent-memory-mini==X.Y.Z --no-deps -d dist-check
gh attestation verify dist-check/agent_memory_mini-X.Y.Z-py3-none-any.whl \
  --repo Xylos-Labs/agent-memory-mini
sha256sum dist-check/*
```

Compare the SHA-256 hashes with the file hashes PyPI shows for that
release. PyPI's own attestation for each file is linked from the
release page on pypi.org and can be checked with the
`pypi-attestations` tool:

```bash
pip install pypi-attestations
pypi-attestations verify pypi \
  --repository https://github.com/Xylos-Labs/agent-memory-mini \
  dist-check/agent_memory_mini-X.Y.Z-py3-none-any.whl
```

If verification fails, do not install the file. Report it privately
through the process in [SECURITY.md](../SECURITY.md).

## Maintainer notes

- The PyPI Trusted Publisher is bound to this repository, the
  `publish.yml` workflow and the `pypi` environment. Changing the
  workflow filename or environment requires updating the publisher
  on PyPI first, or publishing will fail.
- `mcp-publisher` is pinned to one version in
  `publish-mcp-registry.yml` instead of tracking `latest`, so a
  release run is reproducible. Bump the pin deliberately in a PR and
  watch the next release run.
- Never publish from a laptop with a personal token as a shortcut.
  If a workflow fails, fix the workflow; the OIDC path is the audit
  trail.
