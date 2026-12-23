"""Named workspaces: one store per project.

The config is a small JSON file (default ``~/.config/agent-memory/workspaces.json``,
override with ``AGENT_MEMORY_WORKSPACES``):

  {"current": "myproject",
   "workspaces": {"myproject": {"store": "/home/user/myproject/memory.jsonl"}}}

The ``default`` workspace is implicit: with no entry of its own it uses the
normal store resolution (``--store``, ``AGENT_MEMORY_STORE``,
``.agent-memory/memory.jsonl``). An explicit ``workspace add default --store PATH``
entry overrides that.
"""

import json
import os
from pathlib import Path

DEFAULT_WORKSPACE = "default"
CONFIG_ENV_VAR = "AGENT_MEMORY_WORKSPACES"


def config_path() -> Path:
    """Path of the workspace config file."""
    override = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "agent-memory" / "workspaces.json"


def default_config() -> dict:
    return {"current": DEFAULT_WORKSPACE, "workspaces": {}}


def load_config(path: Path) -> dict:
    """Load the config, or the default when the file does not exist yet.

    Raises ValueError when the file exists but is not valid workspace JSON.
    """
    if not path.exists():
        return default_config()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"workspace config {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"workspace config {path} must contain a JSON object")
    current = data.get("current", DEFAULT_WORKSPACE)
    workspaces = data.get("workspaces", {})
    if not isinstance(current, str) or not current:
        raise ValueError(f"workspace config {path} has an invalid current workspace")
    if not isinstance(workspaces, dict) or any(
        not isinstance(name, str)
        or not isinstance(entry, dict)
        or not isinstance(entry.get("store"), str)
        for name, entry in workspaces.items()
    ):
        raise ValueError(f"workspace config {path} has invalid workspaces")
    return {"current": current, "workspaces": dict(workspaces)}


def save_config(path: Path, config: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def validate_name(name: str) -> str:
    """Return the stripped name, or raise ValueError for an unusable one."""
    name = (name or "").strip()
    if not name:
        raise ValueError("workspace name must not be empty")
    if any(ch.isspace() for ch in name) or "/" in name or "\\" in name:
        raise ValueError(f"workspace name {name!r} must not contain spaces or path separators")
    return name


def _normalise_store(store: str) -> str:
    return str(Path(store).expanduser().absolute())


def add_workspace(path: Path, name: str, store: str) -> tuple[bool, str]:
    """Add a workspace, or update its store when it already exists.

    Returns (created, store path). Raises ValueError for a bad name or store.
    """
    name = validate_name(name)
    if not (store or "").strip():
        raise ValueError("workspace add needs --store PATH")
    store_path = _normalise_store(store)
    config = load_config(path)
    created = name not in config["workspaces"]
    config["workspaces"][name] = {"store": store_path}
    save_config(path, config)
    return created, store_path


def use_workspace(path: Path, name: str) -> str | None:
    """Switch the current workspace. Returns its store path, or None for the
    implicit default workspace. Raises KeyError for an unknown workspace."""
    name = validate_name(name)
    config = load_config(path)
    if name != DEFAULT_WORKSPACE and name not in config["workspaces"]:
        raise KeyError(name)
    config["current"] = name
    save_config(path, config)
    entry = config["workspaces"].get(name)
    return entry["store"] if entry else None


def current_store(path: Path) -> Path | None:
    """Store path of the current workspace, or None for the implicit default."""
    config = load_config(path)
    entry = config["workspaces"].get(config["current"])
    return Path(entry["store"]) if entry else None


def current_workspace(path: Path) -> tuple[str, str] | None:
    """(name, store path) of the configured current workspace.

    None when no workspace is configured as current, which is the
    implicit ``default`` workspace with no entry of its own. Raises
    ValueError when the config names a current workspace that has no
    entry, so a dangling selection is reported instead of guessed at.
    """
    config = load_config(path)
    name = config["current"]
    entry = config["workspaces"].get(name)
    if entry is not None:
        return name, entry["store"]
    if name == DEFAULT_WORKSPACE:
        return None
    raise ValueError(f"current workspace {name!r} is not configured")


def remove_workspace(path: Path, name: str) -> None:
    """Remove a workspace entry from the config.

    Raises ValueError when attempting to remove the active workspace, and
    KeyError when the workspace does not exist in config['workspaces'].
    """
    name = validate_name(name)
    config = load_config(path)
    if name == config["current"]:
        raise ValueError("cannot remove the current workspace, switch first")
    if name not in config["workspaces"]:
        raise KeyError(name)
    del config["workspaces"][name]
    save_config(path, config)


def rename_workspace(path: Path, old: str, new: str) -> str:
    """Rename a workspace, keeping its store path. Returns the store path.

    The current-workspace pointer follows when the renamed workspace is
    current. Raises KeyError for an unknown old name and ValueError when
    the new name is already used (the implicit ``default`` counts as
    used, so a rename can never silently take over the default store);
    nothing is written in either case.
    """
    old = validate_name(old)
    new = validate_name(new)
    config = load_config(path)
    if old not in config["workspaces"]:
        raise KeyError(old)
    if new in config["workspaces"] or new == DEFAULT_WORKSPACE:
        raise ValueError(f"workspace {new!r} already exists")
    config["workspaces"] = {
        (new if name == old else name): entry for name, entry in config["workspaces"].items()
    }
    if config["current"] == old:
        config["current"] = new
    save_config(path, config)
    return config["workspaces"][new]["store"]
