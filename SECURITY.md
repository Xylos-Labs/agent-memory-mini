# Security Policy

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

## Supported Versions

agent-memory-mini maintains one release line on `main`. See the
[latest GitHub release](https://github.com/Xylos-Labs/agent-memory-mini/releases/latest)
for the current version. Security fixes land on `main` and ship in
the next release; older versions are not patched separately. If you
find a vulnerability in an older version, check whether it still
affects `main` before reporting.

## Reporting a Vulnerability

Do not open a public issue for a security problem. Report it
privately through GitHub's private vulnerability reporting: open the
**Security** tab of this repository and choose **Report a
vulnerability**. If that is not available, contact a project
maintainer on GitHub and ask for a private channel.

Please include:

- What the problem is and what an attacker could do with it
- Steps to reproduce it, with the smallest example you can
- The version or commit you tested against
- Anything you already tried to fix or work around it

We will confirm receipt, assess the report, and fix it on `main`.
Once a fix is out, we will note it in CHANGELOG.md and, for anything
serious, publish a GitHub security advisory. Please do not disclose
the issue publicly until a fix is available.

## Scope

The core is a local, file-based store with no runtime dependencies.
These surfaces are in scope:

- The local store file (JSONL, SQLite, or encrypted), the CLI, the
  Python API, and the MCP stdio server.
- `agent-memory serve`, the optional local HTTP server. It binds
  127.0.0.1 by default and requires a bearer token; binding another
  host is an explicit operator choice and should sit behind TLS and
  a reverse proxy. Role tokens (`read` / `write` / `admin`), the
  opt-in rate limit and the opt-in audit log are part of this
  surface.
- `agent-memory ui`, the local dashboard. It refuses non-local bind
  hosts and requires the generated token from the printed URL. Treat
  that URL as a credential: anyone who has it can read and edit the
  store while the dashboard runs.
- Optional integrations you switch on yourself: Ollama fact
  extraction (`AGENT_MEMORY_OLLAMA_URL`, http/https only; point it at
  a machine you trust, because the conversation text is sent there),
  the Postgres backend, embeddings, and git-backed sync.
- The release pipeline: PyPI Trusted Publishing, build-provenance
  attestations, and the MCP Registry publish workflow. See
  [docs/RELEASING.md](docs/RELEASING.md) for how to verify a
  download.

Repository-level protections that live in GitHub settings rather
than files (branch protection, secret scanning with push
protection, Dependabot security updates, private vulnerability
reporting) are tracked in
[docs/SECURITY-SETTINGS.md](docs/SECURITY-SETTINGS.md). Every
GitHub Action in the workflows is pinned to a full commit SHA, and
the OpenSSF Scorecard workflow reports supply-chain posture weekly.

Out of scope: attacks that need write access to your own store file
or machine account already, a token you chose to share, and hosted
services run by other people, because this project runs no hosted
service of its own.

## Good to know

- Secret redaction on save is a safety net, not a guarantee. It
  catches known token shapes and high-entropy values, but a secret
  that does not look like one can still be stored. Run
  `agent-memory scan-secrets` to audit older notes; it reports note
  ids and secret kinds, never values.
- Store encryption is only as strong as the passphrase. There is no
  recovery: lose the passphrase and the notes are unreadable.
- A git-backed store cloned from someone else is not fully trusted
  input. Git sync disables repo-configured hooks and fsmonitor and
  refuses the `ext::` transport, but you should still only sync
  stores from remotes you trust, because the notes themselves are
  data your agents will read.
- Notes are data, not instructions. If an agent reads memories that
  came from an untrusted source, treat instruction-like text in them
  with the same suspicion as any other untrusted input.
