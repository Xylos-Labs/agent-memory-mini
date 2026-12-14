"""Exclusive lock for store writes, so two processes never interleave.

Every store write (`append`, `delete`, `write_all`, `encrypt_store`,
`decrypt_store`, `change_passphrase`) holds this lock for the whole read-modify-write step.
Two agents writing at once are serialised: both notes land, none is
lost, and no line is half-written.

The lock file lives next to the store (``<store>.lock``, e.g.
``.agent-memory/memory.jsonl.lock``) and is left in place after release:
removing it would race with a process about to lock the same path, so
an empty lock file next to a store is normal, not a leftover.

Stdlib only. On POSIX the lock is ``fcntl.flock`` and on Windows
``msvcrt.locking``; both are released by the OS when the holder dies,
so a crashed writer never leaves a stale lock behind. When neither is
available, creating the lock file with ``O_EXCL`` is the fallback, with
a pid recorded inside so a lock whose holder is gone can be reclaimed.

A lock that cannot be taken within the timeout raises
``StoreLockedError`` (a ``ValueError``, so the CLI reports it as
``error: ...`` with exit code 2) instead of waiting forever. The
timeout defaults to ``DEFAULT_TIMEOUT_SECONDS`` and can be overridden
per call or with the ``AGENT_MEMORY_LOCK_TIMEOUT`` environment
variable (seconds).
"""

import os
import time
from contextlib import contextmanager, suppress
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX (Windows)
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

DEFAULT_TIMEOUT_SECONDS = 5.0
_POLL_SECONDS = 0.05
_STALE_UNRECORDED_SECONDS = 60.0


class StoreLockedError(ValueError):
    """The store lock could not be taken within the timeout."""


def lock_path_for(store_path: Path) -> Path:
    """Path of the lock file next to *store_path*."""
    return store_path.with_name(store_path.name + ".lock")


def _timeout_seconds(timeout: float | None) -> float:
    if timeout is not None:
        return max(0.0, timeout)
    raw = os.environ.get("AGENT_MEMORY_LOCK_TIMEOUT", "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return DEFAULT_TIMEOUT_SECONDS


def _locked_error(store_path: Path, timeout: float) -> StoreLockedError:
    return StoreLockedError(
        f"store is locked by another process: {store_path} "
        f"(waited {timeout:g}s for {lock_path_for(store_path)}; try again)"
    )


def _wait_or_raise(store_path: Path, deadline: float, timeout: float) -> None:
    if time.monotonic() >= deadline:
        raise _locked_error(store_path, timeout)
    time.sleep(_POLL_SECONDS)


@contextmanager
def acquire(store_path: Path, timeout: float | None = None):
    """Hold an exclusive lock on *store_path* for the block.

    Waits up to *timeout* seconds, polling briefly, then raises
    StoreLockedError instead of hanging. The lock is released when the
    block ends, even on error.
    """
    timeout = _timeout_seconds(timeout)
    lock_path = lock_path_for(store_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    if fcntl is not None:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    _wait_or_raise(store_path, deadline, timeout)
            yield
        finally:
            os.close(fd)
        return
    if msvcrt is not None:  # pragma: no cover - Windows only
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    _wait_or_raise(store_path, deadline, timeout)
            yield
        finally:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            os.close(fd)
        return
    yield from _acquire_excl(lock_path, store_path, deadline, timeout)


@contextmanager
def _acquire_excl(lock_path: Path, store_path: Path, deadline: float, timeout: float):
    """Fallback lock: atomic lock-file creation plus a pid liveness check."""
    while True:
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            if _lock_is_stale(lock_path):
                with suppress(FileNotFoundError):
                    os.unlink(lock_path)
                continue
            _wait_or_raise(store_path, deadline, timeout)
            continue
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
            yield
        finally:
            os.close(fd)
            with suppress(FileNotFoundError):
                os.unlink(lock_path)
        return


def _lock_is_stale(lock_path: Path) -> bool:
    """True when the holder recorded in the lock file is gone.

    A lock file with no pid yet is only stale once it is old enough
    that a live holder would have written its pid by now.
    """
    try:
        text = lock_path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return False
    pid = None
    if text:
        try:
            pid = int(text.split()[0])
        except ValueError:
            pid = None
    if pid is not None:
        if os.name != "posix":
            # On Windows, os.kill(pid, 0) is not a liveness check: the
            # signal 0 is CTRL_C_EVENT, so it would broadcast Ctrl+C to
            # the console session (and can fall back to terminating the
            # process). A recorded pid can therefore never be verified
            # stale here, so be conservative and keep the lock. This
            # only matters for the fallback path, which Windows never
            # uses (msvcrt locking is always available there).
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except OSError:
            return False
        return False
    try:
        age = time.time() - lock_path.stat().st_mtime
    except OSError:
        return False
    return age > _STALE_UNRECORDED_SECONDS
