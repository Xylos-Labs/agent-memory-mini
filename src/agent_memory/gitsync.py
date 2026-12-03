"""Git-backed sync for the store.

Model, kept deliberately small:

- The git repo lives in the store file's directory (for the default store
  that is `.agent-memory/`). `init --git` runs `git init` there, commits
  the store file, and optionally sets the `origin` remote with
  `--remote URL`. A store is "git-backed" exactly when that directory
  contains a `.git` entry, so a plain `git clone` of a synced store is
  git-backed too, with no extra setup.
- Every write commits. `remember`, `forget` and `init --force --yes`
  commit the store file after changing it, one commit per write, and the
  MCP `remember` tool does the same. If a commit fails (for example git
  was removed after setup) the note is still saved and the CLI prints a
  warning; only `init --git` and `sync` fail outright on git errors.
- `sync` commits any uncommitted store change, fetches `origin`,
  fast-forwards when one side is ahead, and when both sides diverged it
  merges with a three-way union of the store lines (see
  `merge_store_lines`). The same note edited differently on both sides
  is a conflict: sync aborts the merge, reports it, and leaves the local
  notes untouched. Nothing is ever silently overwritten.

Commits need an identity. If `user.name` / `user.email` are not set at
any level, the repo-local config is set to `agent-memory` /
`agent-memory@localhost` so auto-commits work out of the box.

Stdlib only, no new dependency. Git itself must be installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

DEFAULT_USER_NAME = "agent-memory"
DEFAULT_USER_EMAIL = "agent-memory@localhost"


class GitError(Exception):
    """A git-backed sync step failed; the message is safe to show to the user."""


class StoreConflictError(GitError):
    """The same note was changed differently on both sides of a sync."""


def _require_git() -> str:
    git = shutil.which("git")
    if git is None:
        raise GitError(
            "git is not installed; install git to use git-backed sync "
            "(see https://git-scm.com/downloads)"
        )
    return git


def repo_root(store_path: Path) -> Path:
    """The git repo for a store is the directory holding the store file."""
    return Path(store_path).parent.resolve()


def store_name(store_path: Path) -> str:
    return Path(store_path).name


def is_git_backed(store_path: Path) -> bool:
    """True when the store's directory is (or is inside) a git work tree.

    Only a `.git` entry in the store's own directory counts: a store that
    merely sits inside a larger project repo is not git-backed, so plain
    writes never commit into the user's project repo by surprise.
    """
    return (repo_root(store_path) / ".git").exists()


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    _require_git()
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitError(f"git {' '.join(args)} failed: {detail}" if detail else "git failed")
    return result


def _ensure_identity(repo: Path) -> None:
    """Set a repo-local commit identity only when none is configured."""
    name = _git(repo, "config", "user.name", check=False).stdout.strip()
    if not name:
        _git(repo, "config", "--local", "user.name", DEFAULT_USER_NAME)
    email = _git(repo, "config", "user.email", check=False).stdout.strip()
    if not email:
        _git(repo, "config", "--local", "user.email", DEFAULT_USER_EMAIL)


def _has_remote(repo: Path, name: str = "origin") -> bool:
    return _git(repo, "remote", "get-url", name, check=False).returncode == 0


def _current_branch(repo: Path) -> str:
    branch = _git(repo, "branch", "--show-current").stdout.strip()
    if branch:
        return branch
    return _git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()


def _ref_exists(repo: Path, ref: str) -> bool:
    return _git(repo, "show-ref", "--quiet", "--verify", ref, check=False).returncode == 0


def _is_ancestor(repo: Path, maybe_ancestor: str, descendant: str) -> bool:
    return (
        _git(
            repo,
            "merge-base",
            "--is-ancestor",
            maybe_ancestor,
            descendant,
            check=False,
        ).returncode
        == 0
    )


def _show_file(repo: Path, ref: str, name: str) -> str:
    """Contents of *name* at *ref*, or "" when the file is absent there."""
    result = _git(repo, "show", f"{ref}:{name}", check=False)
    return result.stdout if result.returncode == 0 else ""


def init_git(
    store_path: Path, remote: str | None = None, message: str = "Initial memory store"
) -> bool:
    """Set up git backing for a store; returns True when a commit was made.

    Creates the repo in the store's directory when needed, sets the
    `origin` remote when one is given, and commits the store file.
    """
    from . import store as store_mod

    _require_git()
    store_mod.initialize(store_path)
    repo = repo_root(store_path)
    if not (repo / ".git").exists():
        _git(repo, "init")
    _ensure_identity(repo)
    if remote:
        if _has_remote(repo):
            _git(repo, "remote", "set-url", "origin", remote)
        else:
            _git(repo, "remote", "add", "origin", remote)
    return commit_store(store_path, message)


def commit_store(store_path: Path, message: str) -> bool:
    """Commit the store file when git-backed and changed; else do nothing.

    Returns True when a commit was created. Raises GitError when the
    store is git-backed but git fails.
    """
    if not is_git_backed(store_path):
        return False
    _require_git()
    repo = repo_root(store_path)
    name = store_name(store_path)
    _ensure_identity(repo)
    status = _git(repo, "status", "--porcelain", "--", name).stdout.strip()
    if not status:
        return False
    _git(repo, "add", "--", name)
    _git(repo, "commit", "-m", message)
    return True


def _parse_store_lines(text: str) -> tuple[dict[str, str], list[str]]:
    """Map each store line by note id (or by the line itself when it has none)."""
    by_key: dict[str, str] = {}
    order: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            key = str(json.loads(line).get("id", line))
        except (ValueError, AttributeError):
            key = line
        if key not in by_key:
            order.append(key)
        by_key[key] = line
    return by_key, order


def merge_store_lines(base_text: str, local_text: str, remote_text: str) -> str:
    """Three-way union merge of store lines, keyed by note id.

    A note added on either side is kept; a note deleted on one side
    (present in base, absent there) stays deleted; a note changed on one
    side takes that side's version. Changing the same note differently
    on both sides raises StoreConflictError with the conflicting ids.
    Local order is kept, remote-only notes are appended in remote order.
    """
    base, _ = _parse_store_lines(base_text)
    local, local_order = _parse_store_lines(local_text)
    remote, remote_order = _parse_store_lines(remote_text)
    merged: dict[str, str] = {}
    order: list[str] = []
    conflicts: list[str] = []
    for key in local_order + [k for k in remote_order if k not in local_order]:
        local_line = local.get(key)
        remote_line = remote.get(key)
        base_line = base.get(key)
        if local_line is not None and remote_line is not None:
            if local_line == remote_line:
                chosen = local_line
            elif local_line == base_line:
                chosen = remote_line
            elif remote_line == base_line:
                chosen = local_line
            else:
                conflicts.append(key)
                continue
        elif local_line is not None:
            if base_line is not None and remote_line is None:
                continue  # deleted on the remote side
            chosen = local_line
        elif remote_line is not None:
            if base_line is not None and local_line is None:
                continue  # deleted on the local side
            chosen = remote_line
        else:  # pragma: no cover - key comes from local or remote by construction
            continue
        merged[key] = chosen
        order.append(key)
    if conflicts:
        raise StoreConflictError(
            "sync conflict: note(s) changed differently on both sides: "
            + ", ".join(conflicts)
            + "; resolve it by hand with git, keeping one version of each note"
        )
    lines = [merged[key] for key in order]
    return "".join(line + "\n" for line in lines)


def sync_store(store_path: Path) -> str:
    """Pull then push a git-backed store; returns a short summary.

    Raises GitError on any failure. A conflict aborts the merge and
    leaves the local store exactly as it was, so no note is lost.
    """
    _require_git()
    if not is_git_backed(store_path):
        raise GitError(
            "store is not git-backed; run `agent-memory init --git` first "
            "(optionally with `--remote <url>`)"
        )
    repo = repo_root(store_path)
    name = store_name(store_path)
    _ensure_identity(repo)
    if not _has_remote(repo):
        raise GitError(
            "no remote configured; set one with "
            "`agent-memory init --git --remote <url>` or "
            "`git remote add origin <url>` in the store directory"
        )
    commit_store(store_path, "Update memory store")
    fetch = _git(repo, "fetch", "origin", check=False)
    if fetch.returncode != 0:
        detail = (fetch.stderr or fetch.stdout or "").strip()
        raise GitError(f"could not fetch from origin: {detail}" if detail else "fetch failed")
    branch = _current_branch(repo)
    remote_ref = f"refs/remotes/origin/{branch}"
    if not _ref_exists(repo, remote_ref):
        _git(repo, "push", "-u", "origin", branch)
        return f"Pushed {branch} to origin (no remote branch existed yet)."
    local = _git(repo, "rev-parse", "HEAD").stdout.strip()
    remote = _git(repo, "rev-parse", remote_ref).stdout.strip()
    if local == remote:
        return f"Already up to date on {branch}."
    if _is_ancestor(repo, remote, local):
        _git(repo, "push", "origin", branch)
        return f"Pushed local commits on {branch} to origin."
    if _is_ancestor(repo, local, remote):
        _git(repo, "merge", "--ff-only", f"origin/{branch}")
        return f"Pulled remote commits on {branch}; local store is up to date."
    base = ""
    merge_base = _git(repo, "merge-base", "HEAD", f"origin/{branch}", check=False)
    if merge_base.returncode == 0:
        base = _show_file(repo, merge_base.stdout.strip(), name)
    merge = _git(
        repo,
        "merge",
        "--no-ff",
        "--no-commit",
        "--allow-unrelated-histories",
        f"origin/{branch}",
        check=False,
    )
    if merge.returncode == 0:
        _git(repo, "commit", "--no-edit")
    else:
        conflicted = _git(repo, "diff", "--name-only", "--diff-filter=U").stdout.split()
        if conflicted == [name]:
            local_text = _show_file(repo, "HEAD", name)
            remote_text = _show_file(repo, f"origin/{branch}", name)
            try:
                merged = merge_store_lines(base, local_text, remote_text)
            except StoreConflictError:
                _git(repo, "merge", "--abort", check=False)
                raise
            store_path.write_text(merged, encoding="utf-8")
            _git(repo, "add", "--", name)
            _git(repo, "commit", "-m", "Merge remote memory changes")
        else:
            _git(repo, "merge", "--abort", check=False)
            detail = ", ".join(conflicted) if conflicted else (merge.stderr or "").strip()
            raise GitError(
                "sync conflict: could not merge the remote store "
                f"({detail}); local notes are unchanged - "
                "resolve it by hand with git in the store directory, "
                "then run `agent-memory sync` again"
            )
    push = _git(repo, "push", "origin", branch, check=False)
    if push.returncode != 0:
        detail = (push.stderr or push.stdout or "").strip()
        raise GitError(
            "could not push to origin: " + detail
            if detail
            else "could not push to origin; run `agent-memory sync` again"
        )
    return f"Merged remote changes on {branch} and pushed to origin."
