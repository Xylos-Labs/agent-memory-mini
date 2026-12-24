"""Session hooks for Claude Code (and any agent with session hooks).

Three pieces, all read-only:

- `select_session_notes` + `render_session_start`: the notes a new
  session should start with, ranked exactly like `recall`, rendered as
  plain markdown so a SessionStart hook can drop it straight into the
  agent's context. An empty store renders a clear "no notes" line
  instead of failing, so the hook never blocks a session from starting.
- `session_end_handoff`: the brief a session ends with, in the same
  format as `export --format handoff`.
- `install_snippet`: the JSON to paste into the Claude Code hooks
  config (`.claude/settings.json`), wiring SessionStart to
  `hooks session-start` and SessionEnd to `hooks session-end`.
"""

import json
import os
import shlex
from pathlib import Path

from . import handoff as handoff_mod
from . import search as search_mod
from . import summary as summary_mod

DEFAULT_LIMIT = 10
DEFAULT_SESSION = "current"
DEFAULT_DAYS = 7


def select_session_notes(
    records: list,
    session: str | None = None,
    query: str = "",
    limit: int = DEFAULT_LIMIT,
) -> list:
    """Most relevant notes for *session*, best match first.

    Ranking is `recall`'s ranking: with a query, keyword hits plus the
    recency bonus decide; without one, the newest notes come first.
    When *session* is given, only that session's notes are considered;
    otherwise every note in the store counts.
    """
    pool = records
    if session:
        pool = [r for r in records if r.get("session") == session]
    return search_mod.recall(pool, query or "", limit=limit)


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _note_line(record: dict, *, show_session: bool) -> str:
    try:
        day = summary_mod._utc_day(summary_mod._record_timestamp(record))
    except (ValueError, TypeError):
        day = "unknown date"
    tags = record.get("tags", [])
    suffix = f" (tags: {', '.join(tags)})" if tags else ""
    where = f"session {record.get('session', 'default')}, " if show_session else ""
    return (
        f"- {day}: {_one_line(record.get('text', ''))}{suffix} [{where}id {record.get('id', '')}]"
    )


def render_session_start(notes: list, session: str | None = None, query: str = "") -> str:
    """Render selected notes as markdown context for a starting session."""
    lines = ["# Agent memory", ""]
    if not notes:
        if session and query:
            lines.append(f'No notes matching "{query}" recorded for session `{session}` yet.')
        elif session:
            lines.append(f"No notes recorded for session `{session}` yet.")
        elif query:
            lines.append(f'No notes matching "{query}" recorded yet.')
        else:
            lines.append("No notes recorded yet.")
        lines.append("")
        return "\n".join(lines)
    scope = f"for session `{session}`" if session else "from the memory store"
    matching = f' matching "{query}"' if query else ""
    lines.append(f"Most relevant notes {scope}{matching}, best match first:")
    lines.append("")
    lines.extend(_note_line(r, show_session=not session) for r in notes)
    lines.append("")
    return "\n".join(lines)


def session_end_handoff(
    records: list,
    session: str | None = None,
    days: int = DEFAULT_DAYS,
) -> str:
    """Handoff brief for *session*, same format as `export --format handoff`.

    Only the session's notes are included when *session* is given; the
    window is the last *days* days, exactly like the export brief.
    """
    pool = records
    if session:
        pool = [r for r in records if r.get("session") == session]
    return handoff_mod.render_handoff(pool, days=days)


def _hook_command(subcommand: str, session: str, store: str | None) -> str:
    parts = ["agent-memory"]
    if store:
        # --store is a global flag, so it goes before the subcommand.
        parts += ["--store", shlex.quote(store)]
    parts += ["hooks", subcommand, "--session", shlex.quote(session)]
    return " ".join(parts)


def install_snippet(session: str = DEFAULT_SESSION, store: str | None = None) -> dict:
    """Claude Code hooks config wiring session start/end to agent-memory.

    Paste the result into `.claude/settings.json` (project) or
    `~/.claude/settings.json` (every project), merging with any hooks
    already there. No matcher is set, so the hooks run on every
    SessionStart and SessionEnd.
    """
    return {
        "hooks": {
            "SessionStart": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": _hook_command("session-start", session, store),
                        }
                    ]
                }
            ],
            "SessionEnd": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": _hook_command("session-end", session, store),
                        }
                    ]
                }
            ],
        }
    }


# --- Auto-capture: save facts without being asked -------------------
#
# `hooks capture` is the SessionEnd/Stop hook target: the client pipes
# a JSON payload on stdin (Claude Code sends session_id,
# transcript_path, cwd, reason), the transcript is read, durable facts
# are extracted with the rule heuristic (fast, offline, no model) and
# saved tagged `auto-capture`. Facts already in the store are skipped,
# so a Stop hook firing every turn does not duplicate notes.
# `hooks capture-commit` is the git post-commit target.
# `install_auto_capture` wires both into a project safely: existing
# settings preserved, backups before changes, unparseable files and
# foreign git hooks left untouched.


GIT_HOOK_MARKER = "# agent-memory auto-capture"


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(p for p in parts if p)
    return ""


def transcript_text(path, max_lines: int = 400) -> str:
    """Readable text from a Claude Code transcript JSONL file."""
    try:
        lines = Path(path).expanduser().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    out = []
    for raw_line in lines[-max_lines:]:
        line = raw_line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        raw_message = record.get("message")
        message: dict = raw_message if isinstance(raw_message, dict) else record
        role = message.get("role") or record.get("type") or ""
        if role not in ("user", "assistant"):
            continue
        text = _content_text(message.get("content")).strip()
        if text:
            out.append(f"{role}: {text}")
    return "\n".join(out)


def capture_text_from_payload(raw: str) -> str:
    """Conversation text from a hook payload (JSON) or plain stdin."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    if not isinstance(payload, dict):
        return raw
    transcript = payload.get("transcript_path") or payload.get("transcriptPath")
    if transcript:
        text = transcript_text(transcript)
        if text:
            return text
    for key in ("text", "message", "prompt", "summary"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _capture_command(session: str, store: str | None) -> str:
    parts = ["agent-memory"]
    if store:
        parts += ["--store", shlex.quote(store)]
    parts += ["hooks", "capture", "--session", shlex.quote(session)]
    return " ".join(parts)


def auto_capture_snippet(
    session: str = DEFAULT_SESSION, store: str | None = None, stop: bool = False
) -> dict:
    """Claude Code settings: recall on start, auto-capture on end.

    With *stop*, capture also runs on every Stop (each turn); dedupe
    in `hooks capture` keeps that from duplicating notes.
    """
    snippet = install_snippet(session=session, store=store)
    capture = {"hooks": [{"type": "command", "command": _capture_command(session, store)}]}
    snippet["hooks"]["SessionEnd"] = [capture]
    if stop:
        snippet["hooks"]["Stop"] = [capture]
    return snippet


def cursor_hooks_snippet(session: str = DEFAULT_SESSION, store: str | None = None) -> dict:
    """Cursor `.cursor/hooks.json` template: capture when a chat stops."""
    return {
        "version": 1,
        "hooks": {"stop": [{"command": _capture_command(session, store)}]},
    }


def git_post_commit_script(store: str | None = None) -> str:
    """post-commit hook script body (never blocks the commit)."""
    parts = ["agent-memory"]
    if store:
        parts += ["--store", shlex.quote(store)]
    parts += ["hooks", "capture-commit"]
    return f"#!/bin/sh\n{GIT_HOOK_MARKER}\n{' '.join(parts)} >/dev/null 2>&1 || true\n"


def _merge_claude_settings(path: Path, snippet: dict) -> dict:
    """Merge hook groups into .claude/settings.json; plan-style result."""
    from . import setup as setup_mod

    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return {
                "path": path,
                "action": "skip",
                "reason": f"cannot parse existing settings ({exc}); left untouched",
            }
        if not isinstance(data, dict):
            return {
                "path": path,
                "action": "skip",
                "reason": "existing settings are not a JSON object; left untouched",
            }
    else:
        data = {}
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        return {
            "path": path,
            "action": "skip",
            "reason": '"hooks" is not an object; left untouched',
        }
    changed = False
    for event, groups in snippet["hooks"].items():
        existing = hooks.setdefault(event, [])
        commands = {
            hook.get("command")
            for group in existing
            if isinstance(group, dict)
            for hook in group.get("hooks", [])
            if isinstance(hook, dict)
        }
        for group in groups:
            wanted = {hook["command"] for hook in group["hooks"]}
            if not wanted <= commands:
                existing.append(group)
                changed = True
    if not changed:
        return {"path": path, "action": "unchanged"}
    result = {"path": path, "action": "update" if path.exists() else "create"}
    if path.exists():
        result["backup"] = setup_mod._backup(path)
    setup_mod._atomic_write(path, json.dumps(data, indent=2) + "\n")
    return result


def install_auto_capture(
    project: Path,
    session: str = DEFAULT_SESSION,
    store: str | None = None,
    stop: bool = False,
    dry_run: bool = False,
) -> list:
    """Wire auto-capture into *project*; returns result dicts.

    Claude Code settings (.claude/settings.json) plus a git
    post-commit hook when the project is a git repo. A foreign
    post-commit hook is never overwritten.
    """
    project = Path(project)
    results = []
    settings = project / ".claude" / "settings.json"
    if dry_run:
        results.append({"path": settings, "action": "would-merge", "what": "Claude Code hooks"})
    else:
        result = _merge_claude_settings(
            settings, auto_capture_snippet(session=session, store=store, stop=stop)
        )
        result["what"] = "Claude Code hooks"
        results.append(result)
    git_dir = project / ".git"
    hook_path = git_dir / "hooks" / "post-commit"
    if not git_dir.is_dir():
        results.append(
            {
                "path": hook_path,
                "action": "skip",
                "what": "git post-commit",
                "reason": "not a git repo",
            }
        )
    elif dry_run:
        results.append({"path": hook_path, "action": "would-write", "what": "git post-commit"})
    elif hook_path.exists() and GIT_HOOK_MARKER not in hook_path.read_text(
        encoding="utf-8", errors="replace"
    ):
        results.append(
            {
                "path": hook_path,
                "action": "skip",
                "what": "git post-commit",
                "reason": "existing hook left untouched",
            }
        )
    else:
        from . import setup as setup_mod

        action = "update" if hook_path.exists() else "create"
        setup_mod._atomic_write(hook_path, git_post_commit_script(store))
        os.chmod(hook_path, 0o755)
        results.append({"path": hook_path, "action": action, "what": "git post-commit"})
    return results


def render_capture_results(results: list) -> str:
    lines = []
    for result in results:
        what = result.get("what", "hooks")
        action = result["action"]
        if action == "skip":
            lines.append(f"- {what}: skipped {result['path']} - {result.get('reason')}")
        elif action == "unchanged":
            lines.append(f"- {what}: already configured in {result['path']}")
        elif action.startswith("would"):
            lines.append(f"- {what}: {action.replace('-', ' ')} {result['path']} (dry run)")
        else:
            backup = result.get("backup")
            suffix = f" (backup: {backup})" if backup else ""
            lines.append(f"- {what}: {action}d {result['path']}{suffix}")
    return "\n".join(lines)
