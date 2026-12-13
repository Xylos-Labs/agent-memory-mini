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

import shlex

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
