import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "examples" / "quickstart.py"


def run_example(tmp_path, *args):
    store = tmp_path / "personal.jsonl"
    store.write_text("leave this file alone\n", encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=tmp_path,
        check=False,
        env={**os.environ, "AGENT_MEMORY_STORE": str(store), "TMPDIR": str(scratch)},
        text=True,
        capture_output=True,
    )
    assert store.read_text(encoding="utf-8") == "leave this file alone\n"
    assert not list(scratch.iterdir())
    assert list(tmp_path.glob("*.jsonl")) == [store]
    return result


def test_quickstart_uses_an_isolated_store(tmp_path):
    result = run_example(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "2 notes" in result.stdout
    assert "Run the staging checks before deploying." in result.stdout
    assert "Friday" not in result.stdout


def test_quickstart_custom_query(tmp_path):
    result = run_example(tmp_path, "Friday")
    assert result.returncode == 0, result.stderr
    assert "Friday" in result.stdout


@pytest.mark.parametrize("query", ["", "  "])
def test_quickstart_rejects_empty_queries(tmp_path, query):
    result = run_example(tmp_path, query)
    assert result.returncode == 2
    assert "query must not be blank" in result.stderr
