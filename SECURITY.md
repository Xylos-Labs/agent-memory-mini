# Security Policy

## Supported Versions

agent-memory-mini maintains one release line on `main`. See the
[latest GitHub release](https://github.com/Xylos-Labs/agent-memory-mini/releases/latest) for the current version.
If you find a vulnerability in an older version, check whether it still affects
`main` before reporting.

## Reporting a Vulnerability

Do not open a public issue for a security problem. Report it privately through
GitHub's private vulnerability reporting: open the **Security** tab of this
repository and choose **Report a vulnerability**. If that is not available,
contact a project maintainer on GitHub and ask for a private channel.

Please include:

- What the problem is and what an attacker could do with it
- Steps to reproduce it, with the smallest example you can
- The version or commit you tested against
- Anything you already tried to fix or work around it

We will confirm receipt, assess the report, and fix it on `main`. Once a fix
is out, we will note it in CHANGELOG.md and, for anything serious, publish a
GitHub security advisory. Please do not disclose the issue publicly until a
fix is available.

## Scope

This project stores notes in a local JSONL file. It runs offline with no
server, no network calls, and no credentials of its own. Reports about the
local store file, the CLI, or its dependencies are in scope. Reports that need
a server or a hosted service to reproduce are out of scope, because there is
no server.
