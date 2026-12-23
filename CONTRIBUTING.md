# Contributing to agent-memory-mini

Thanks for helping improve this project. It is a small, CPU-only, offline project, so contributions that keep it simple and honest are the most welcome.

## Setup

Use Python 3.10 or newer for the development environment. Check `python --version` before creating the virtual environment below.

```bash
git clone https://github.com/Xylos-Labs/agent-memory-mini.git
cd agent-memory-mini
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

No server, API key, or GPU is needed.

## Workflow

1. Fork the repo and create a branch from `main` (for example `fix/short-description`).
2. Make one focused change per pull request.
   For every user-facing change, add an entry under `Unreleased` in [CHANGELOG.md](CHANGELOG.md).
3. Run the checks before opening the PR:

   ```bash
   python -m pytest -q --cov=agent_memory --cov-report=term-missing
   python -m ruff check src tests
   python -m ruff format src tests
   python -m mypy src
   ```

   Coverage must stay at or above 90% (`fail_under = 90` in `pyproject.toml`).
   The coverage run measures the CLI subprocesses too, via `tests/conftest.py`.

4. Open the PR against `main`. Describe what changed, why, and the measured results.

## Rules

- Keep it offline and dependency-free: no new runtime dependency without a clear reason.
- Never report a result you did not measure by running the code.
- Add or update tests for every behaviour change. The suite must stay green.
- Keep functions small and pure where possible; put I/O at the edges (CLI, store).

## Code of conduct

Be kind and direct.

If agent-memory-mini is useful to you, starring the repo helps other developers discover it - thank you.
