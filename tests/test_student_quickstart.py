"""Docs test: the student quickstart exists, is linked, and its commands work."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "STUDENT-QUICKSTART.md"


def _run(cwd, *args):
    return subprocess.run(
        [sys.executable, "-m", "agent_memory", *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        check=False,
    )


def test_student_quickstart_is_linked_and_commands_work(tmp_path):
    text = GUIDE.read_text(encoding="utf-8")
    assert "docs/STUDENT-QUICKSTART.md" in (ROOT / "README.md").read_text(encoding="utf-8")
    for command in (
        "agent-memory save",
        "agent-memory ask",
        "agent-memory list --limit 5",
        "agent-memory sessions",
        "agent-memory tags --sort count",
        "agent-memory summary --days 7",
        "agent-memory forget <note-id> --dry-run",
    ):
        assert command in text

    saved = _run(tmp_path, "save", "The history essay is due on Friday")
    assert saved.returncode == 0, saved.stderr
    tagged = _run(
        tmp_path, "save", "Chapter 4 covers the causes of the war", "--tags", "history,reading"
    )
    assert tagged.returncode == 0, tagged.stderr
    lab = _run(
        tmp_path,
        "save",
        "Lab group meets at 3pm in room 12",
        "--tags",
        "lab",
        "--session",
        "biology",
    )
    assert lab.returncode == 0, lab.stderr
    asked = _run(tmp_path, "ask", "when is the essay due")
    assert asked.returncode == 0, asked.stderr
    assert any("essay" in hit["text"] for hit in json.loads(asked.stdout))
    listed = _run(tmp_path, "list", "--limit", "5")
    assert listed.returncode == 0 and len(json.loads(listed.stdout)) == 3
    sessions = _run(tmp_path, "sessions")
    assert sessions.returncode == 0
    assert json.loads(sessions.stdout) == {"default": 2, "biology": 1}
    tags = _run(tmp_path, "tags", "--sort", "count")
    assert tags.returncode == 0 and "history" in json.loads(tags.stdout)
    summary = _run(tmp_path, "summary", "--days", "7")
    assert summary.returncode == 0
    note_id = json.loads(saved.stdout)["id"]
    preview = _run(tmp_path, "forget", note_id, "--dry-run")
    assert preview.returncode == 0, preview.stderr
    assert _run(tmp_path, "list").returncode == 0
