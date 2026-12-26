# Repository security settings checklist

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

Some protections live in GitHub repository settings, not in files, so
no pull request can switch them on. This checklist is the maintainer
runbook for those settings: what to enable, where, and what each one
costs the contributor workflow. Work through it once, then re-check
after any org or permission change. The OpenSSF Scorecard workflow
(`.github/workflows/scorecard.yml`) reports on several of these
weekly; a check it cannot read with the default workflow token shows
as inconclusive rather than failing.

## Already enforced from files in this repo

- Every GitHub Action is pinned to a full commit SHA with a version
  comment, and Dependabot proposes pin bumps weekly with a 7-day
  cooldown (`.github/dependabot.yml`). Review a pin bump like code:
  it changes what runs with the workflow token.
- Workflow tokens are read-only by default; jobs that need more
  (`security-events: write` for CodeQL and Scorecard, `id-token:
  write` and `attestations: write` for publishing) declare it per
  job. Checkouts use `persist-credentials: false`.
- CodeQL and pip-audit run weekly and on dependency or workflow
  changes (`.github/workflows/security.yml`).
- Releases publish through OIDC Trusted Publishing with build
  provenance attestations; there is no long-lived PyPI token. See
  [RELEASING.md](RELEASING.md).
- CODEOWNERS covers workflows, `pyproject.toml` and `SECURITY.md`.

## Enable in Settings (maintainer only)

Settings -> Code security and analysis:

- [ ] **Secret scanning** on, with **push protection** on. Push
  protection blocks a commit that contains a recognised credential
  before it lands, which matters more than the alert after. Expect
  an occasional false positive on test fixtures; use the bypass
  reason field honestly instead of disabling the check.
- [ ] **Dependabot alerts** and **Dependabot security updates** on.
  Security updates open fix PRs outside the weekly grouped schedule;
  merge them on green CI like any other dependency bump.
- [ ] **Private vulnerability reporting** on, so the process in
  [SECURITY.md](../SECURITY.md) works: Security tab -> Report a
  vulnerability. Test it once from a second account if possible.
- [ ] **Code scanning** default setup stays off while the advanced
  CodeQL workflow in `security.yml` is the source of truth; running
  both doubles alerts.

Settings -> Branches -> branch protection rule for `main`
(or a ruleset targeting `main`):

- [ ] Require a pull request before merging, with **required status
  checks**: the CI test matrix, ruff, mypy and CodeQL. Windows runs
  weekly only, so do not require it per PR or every merge waits on a
  job that never runs.
- [ ] Require branches to be up to date before merging only if merge
  conflicts become a problem; it serialises contributor PRs and each
  one needs a branch update plus a full CI rerun, which is real
  friction for first-time contributors. The current flow (merge one
  at a time, update the next branch) gets the same safety.
- [ ] Require conversation resolution before merging.
- [ ] Block force pushes and deletions on `main`.
- [ ] Do **not** require code-owner review while there is a single
  maintainer: GitHub does not let an author approve their own PR, so
  maintainer PRs would need an admin bypass every time. Revisit when
  a second maintainer exists.
- [ ] Signed commits: evaluate before requiring. Squash merges and
  web-editor commits are signed by GitHub, so the merge path stays
  working, but requiring signatures also blocks any direct push from
  a machine without a configured signing key. Turn it on only after
  the maintainer's own machines sign reliably; Scorecard credits it,
  but a locked-out maintainer is worse than the missing point.

Settings -> Actions -> General:

- [ ] Workflow permissions: **read repository contents** by default
  (the workflows already declare the exceptions they need).
- [ ] Require approval for workflows from first-time contributors,
  so a fork PR cannot spend CI or probe secrets before a maintainer
  looks at it. This is already the observed behaviour; confirm it
  stays set.
- [ ] Allow only actions from verified creators, or an allow-list
  naming the actions this repo uses (actions/*, github/codeql-action,
  ossf/scorecard-action, pypa/gh-action-pypi-publish). An allow-list
  is stronger but every new action then needs a settings change
  first; that is the point, but budget for it.

Settings -> General / org level:

- [ ] Two-factor authentication required for org members, and
  review who has write access to the Xylos-Labs org quarterly.
- [ ] Keep the PyPI Trusted Publisher and MCP Registry OIDC bindings
  scoped to this repository and workflow names exactly as documented
  in [RELEASING.md](RELEASING.md); renaming a workflow file without
  updating the binding breaks publishing, and widening the binding
  weakens it.

## After enabling

1. Open a throwaway PR and confirm the required checks are the ones
   that actually run, and that a merge is blocked while one is red.
2. Push a fake credential shape to a scratch branch in a fork and
   confirm push protection blocks it (never test with a real secret).
3. Check the Security tab shows CodeQL, Scorecard and Dependabot
   results, and triage anything already sitting there.
4. Note the date below when the checklist was last verified.

Last verified: not yet - maintainer to fill in after the first pass.
