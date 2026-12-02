# Changelog

Notable changes to agent-memory-mini are recorded here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- Filter exported notes to a rolling window with `export --days` (#76).
- Search note text for a case-insensitive exact phrase with `recall --exact` (#77).
- Filter `list` by an inclusive UTC date range with `--after` and `--before` (#75).
- Sort `tags` output by count or name with `--sort` (#79).
- Add `agent-memory count` to print `{"count": N}` with optional `--session` and `--tag` filters (#78).
- Create the store with `agent-memory init` and print its path (#60).
- Filter `recall` by session or tag before scoring matches (#23).
- Export notes to CSV (#24) or JSON Lines (#35).
- Filter `list` to a rolling window with `--days` (#26).
- Document a session-handoff example, recall filters, and export in the README (#25).

## [0.1.0] - 2026-11-29

### Added

- Initial CLI for remembering, recalling, listing, summarising, and forgetting notes in a local JSONL store.
- Validate that `recall --limit` and `list --limit` are positive integers (#21).
- Run the test suite in CI on Python 3.10, 3.11, and 3.12 (#22).

[Unreleased]: https://github.com/Xylos-Labs/agent-memory-mini/compare/v0.1.0...main
[0.1.0]: https://github.com/Xylos-Labs/agent-memory-mini/releases/tag/v0.1.0
