"""Zero-friction setup: wire agent-memory into installed MCP clients.

`agent-memory init --setup` looks for the coding agents a developer is
likely to have - Claude Code, Cursor, VS Code and Codex - and adds the
agent-memory MCP server to each config it finds, so the first run is
one command instead of four hand-edited JSON files.

Safety rules, in order:

- Detection only: a client is configured when its config file, its
  config directory, or its binary on PATH says it is installed.
  Nothing is created for clients that are not there (unless the user
  names them explicitly with --clients).
- Existing config is preserved: other servers and settings stay,
  the file is backed up next to itself (``<name>.bak``) before any
  change, and the write is atomic.
- A config that does not parse (hand-edited JSONC with comments, a
  broken TOML) is skipped with a clear message, never overwritten.
- ``--dry-run`` prints the whole plan and writes nothing.
- Running setup twice is a no-op the second time.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

SERVER_NAME = "agent-memory"

# client key -> (display name, binary names for PATH detection)
CLIENTS = {
    "claude": ("Claude Code", ("claude",)),
    "cursor": ("Cursor", ("cursor",)),
    "vscode": ("VS Code", ("code", "code-insiders")),
    "codex": ("Codex", ("codex",)),
}


def mcp_entry(store: str | None = None) -> dict:
    """The MCP server entry every client gets (command plus args)."""
    args = []
    if store:
        # --store is a global flag, so it goes before the subcommand.
        args += ["--store", store]
    args.append("mcp")
    return {"command": "agent-memory", "args": args}


def _config_targets(client: str, home: Path, project: Path) -> list:
    """(path, json_key) pairs for *client*; json_key None means TOML.

    Project-level configs come first where the client supports them
    (they travel with the repo), then the user-level config.
    """
    if client == "claude":
        return [(project / ".mcp.json", "mcpServers"), (home / ".claude.json", "mcpServers")]
    if client == "cursor":
        return [
            (project / ".cursor" / "mcp.json", "mcpServers"),
            (home / ".cursor" / "mcp.json", "mcpServers"),
        ]
    if client == "vscode":
        return [(project / ".vscode" / "mcp.json", "servers")]
    if client == "codex":
        return [(home / ".codex" / "config.toml", None)]
    return []


def _detect_markers(client: str, home: Path, project: Path) -> list:
    """Paths whose existence means *client* is installed.

    Home and project directories always exist, so they never count;
    only client-specific files and directories do.
    """
    if client == "claude":
        return [project / ".mcp.json", home / ".claude.json", home / ".claude"]
    if client == "cursor":
        return [project / ".cursor", home / ".cursor"]
    if client == "vscode":
        return [project / ".vscode"]
    if client == "codex":
        return [home / ".codex"]
    return []


def _detected(client: str, home: Path, project: Path, which=shutil.which) -> bool:
    """True when *client* looks installed on this machine."""
    if any(marker.exists() for marker in _detect_markers(client, home, project)):
        return True
    _name, binaries = CLIENTS[client]
    return any(which(binary) for binary in binaries)


def _backup(path: Path) -> Path:
    """Copy *path* to ``<name>.bak`` (numbered if taken); return it."""
    candidate = path.with_name(path.name + ".bak")
    counter = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.bak.{counter}")
        counter += 1
    shutil.copy2(path, candidate)
    return candidate


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _plan_json(path: Path, key: str, entry: dict) -> dict:
    """Plan one JSON config: create, update, unchanged or skip."""
    if not path.exists():
        return {"path": path, "action": "create", "data": {key: {SERVER_NAME: entry}}}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {
            "path": path,
            "action": "skip",
            "reason": f"cannot parse existing config ({exc}); left untouched",
        }
    if not isinstance(data, dict):
        return {
            "path": path,
            "action": "skip",
            "reason": "existing config is not a JSON object; left untouched",
        }
    servers = data.get(key)
    if servers is not None and not isinstance(servers, dict):
        return {
            "path": path,
            "action": "skip",
            "reason": f'"{key}" is not an object; left untouched',
        }
    if servers and servers.get(SERVER_NAME) == entry:
        return {"path": path, "action": "unchanged"}
    data.setdefault(key, {})[SERVER_NAME] = entry
    return {"path": path, "action": "update", "data": data}


_BARE_VALUE = re.compile(
    r"^(true|false|nan|inf|[+-]?(\d[\d_]*(\.\d[\d_]*)?([eE][+-]?\d+)?"
    r"|0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+)"
    r"|\d{4}-\d{2}-\d{2}([Tt ]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})?)?"
    r"|\d{2}:\d{2}:\d{2}(\.\d+)?)$"
)
_KEY_PART = r'(?:[A-Za-z0-9_-]+|"")'
_KEY = re.compile(rf"^{_KEY_PART}(?:\s*\.\s*{_KEY_PART})*$")


def _toml_structure(text: str) -> str:
    """*text* with strings blanked to ``""`` and comments removed.

    Raises ValueError on an unterminated string. Newlines are kept so
    line numbers in later errors still match the original file.
    """
    out = []
    i = 0
    while i < len(text):
        char = text[i]
        if char == "#":
            while i < len(text) and text[i] != "\n":
                i += 1
        elif text.startswith(('"""', "'''"), i):
            quote = text[i : i + 3]
            end = text.find(quote, i + 3)
            if end == -1:
                raise ValueError("unterminated multiline string")
            out.append('""')
            out.append("\n" * text.count("\n", i, end))
            i = end + 3
        elif char in "\"'":
            j = i + 1
            while j < len(text) and text[j] not in (char, "\n"):
                j += 2 if char == '"' and text[j] == "\\" else 1
            if j >= len(text) or text[j] == "\n":
                raise ValueError("unterminated string")
            out.append('""')
            i = j + 1
        else:
            out.append(char)
            i += 1
    return "".join(out)


def _validate_toml_fallback(text: str) -> None:
    """Reject clearly broken TOML when no TOML parser is available.

    Python 3.10 has no tomllib and the core stays dependency-free, so
    this conservative check stands in: balanced brackets, terminated
    strings, one ``key = value`` or table header per top-level line,
    no duplicate tables or keys, and plausible bare values. It is not
    a full parser, but a config it rejects is one we must not append
    to, and ordinary Codex configs pass it unchanged.
    """
    structure = _toml_structure(text)
    depth = 0
    table = ""
    tables: set[str] = set()
    keys: set[tuple[str, str]] = set()
    for lineno, raw in enumerate(structure.splitlines(), 1):
        line = raw.strip()
        if depth == 0 and line:
            if line.startswith("[[") and line.endswith("]]"):
                name = line[2:-2].strip()
                if not _KEY.match(name):
                    raise ValueError(f"invalid table header on line {lineno}")
                table = name + "[]"
                keys = set()
            elif line.startswith("[") and line.endswith("]"):
                name = line[1:-1].strip()
                if not _KEY.match(name):
                    raise ValueError(f"invalid table header on line {lineno}")
                if name in tables:
                    raise ValueError(f"duplicate table on line {lineno}")
                tables.add(name)
                table = name
                keys = set()
            else:
                key, sep, value = line.partition("=")
                key = key.strip()
                value = value.strip()
                if not sep or not _KEY.match(key) or not value:
                    raise ValueError(f"expected key = value on line {lineno}")
                if (table, key) in keys:
                    raise ValueError(f"duplicate key on line {lineno}")
                keys.add((table, key))
                if value[0] not in "\"'[{" and not _BARE_VALUE.match(value):
                    raise ValueError(f"invalid value on line {lineno}")
        for char in line:
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
                if depth < 0:
                    raise ValueError(f"unbalanced brackets on line {lineno}")
    if depth != 0:
        raise ValueError("unclosed array or inline table")


def _parse_toml(text: str) -> None:
    """Raise if *text* is not parseable TOML (parser if present)."""
    try:
        import tomllib  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        try:
            import tomli as tomllib  # type: ignore[import-not-found,no-redef]
        except ModuleNotFoundError:
            _validate_toml_fallback(text)
            return
    tomllib.loads(text)


def _plan_toml(path: Path, entry: dict) -> dict:
    """Plan the Codex TOML config (append a table, never rewrite)."""
    table = f"[mcp_servers.{SERVER_NAME}]"
    args = ", ".join(json.dumps(arg) for arg in entry["args"])
    block = f"\n{table}\ncommand = {json.dumps(entry['command'])}\nargs = [{args}]\n"
    if not path.exists():
        return {"path": path, "action": "create", "text": block.lstrip("\n")}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "path": path,
            "action": "skip",
            "reason": f"cannot read existing config ({exc}); left untouched",
        }
    if table in text:
        return {"path": path, "action": "unchanged"}
    try:
        _parse_toml(text)
    except Exception as exc:  # tomllib.TOMLDecodeError or fallback
        return {
            "path": path,
            "action": "skip",
            "reason": f"cannot parse existing config ({exc}); left untouched",
        }
    return {"path": path, "action": "update", "text": text.rstrip("\n") + "\n" + block}


def plan_setup(
    home: Path,
    project: Path,
    store: str | None = None,
    clients: list | None = None,
    which=shutil.which,
) -> list:
    """Return the setup plan: one dict per client config considered.

    Each item: client, display name, path, action (create, update,
    unchanged, skip, not-detected) and the payload to write. With
    *clients* given, those clients are configured even when not
    detected (the user asked for them by name).
    """
    entry = mcp_entry(store)
    wanted = clients or list(CLIENTS)
    plan = []
    for client in wanted:
        display = CLIENTS[client][0]
        if clients is None and not _detected(client, home, project, which=which):
            plan.append(
                {"client": client, "display": display, "action": "not-detected", "path": None}
            )
            continue
        # Configure the first target that exists, else the first one.
        targets = _config_targets(client, home, project)
        chosen = next((t for t in targets if t[0].exists()), targets[0])
        path, key = chosen
        item = _plan_toml(path, entry) if key is None else _plan_json(path, key, entry)
        item.update({"client": client, "display": display})
        plan.append(item)
    return plan


def apply_plan(plan: list, dry_run: bool = False) -> list:
    """Execute *plan* (unless dry_run); returns result dicts.

    Every changed existing file gets a ``.bak`` backup first, named
    in the result so the user can undo by hand.
    """
    results = []
    for item in plan:
        result = {k: item.get(k) for k in ("client", "display", "path", "action", "reason")}
        if item["action"] in ("create", "update") and not dry_run:
            path = item["path"]
            if path.exists():
                result["backup"] = _backup(path)
            if "text" in item:
                _atomic_write(path, item["text"])
            else:
                _atomic_write(path, json.dumps(item["data"], indent=2) + "\n")
        results.append(result)
    return results


def render_results(results: list, dry_run: bool = False) -> str:
    """Human summary of a setup run (or dry-run plan)."""
    lines = []
    for result in results:
        display = result["display"]
        action = result["action"]
        path = result["path"]
        if action == "not-detected":
            lines.append(f"- {display}: not detected, skipped")
        elif action == "unchanged":
            lines.append(f"- {display}: already configured in {path}")
        elif action == "skip":
            lines.append(f"- {display}: skipped {path} - {result.get('reason')}")
        elif dry_run:
            lines.append(f"- {display}: would {action} {path}")
        else:
            backup = result.get("backup")
            suffix = f" (backup: {backup})" if backup else ""
            verb = "created" if action == "create" else "updated"
            lines.append(f"- {display}: {verb} {path}{suffix}")
    return "\n".join(lines)
