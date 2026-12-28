"""Locks on files next to the database. The system drops them when a process ends, however."""

import fcntl
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Busy(Exception):
    """Another process holds the lock."""


def serve_lock_path(database: Path) -> Path:
    """The lock that serve holds for as long as it lives."""
    return _beside(database, ".serve-lock")


def run_lock_path(database: Path) -> Path:
    """The lock that each sync, import and map holds while it works."""
    return _beside(database, ".run-lock")


def _beside(database: Path, suffix: str) -> Path:
    # Resolved, so that two paths to one database share a lock.
    real = database.resolve()
    return real.with_name(real.name + suffix)


@contextmanager
def locked(path: Path, *, patience: float = 0) -> Iterator[int]:
    """Hold a lock and yield its open file. Raise Busy if it stays taken for that many seconds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + patience
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Busy from None
                time.sleep(0.05)
        yield handle
    finally:
        os.close(handle)


def holder(path: Path) -> str | None:
    """Return what the lock's holder wrote in its file, or nothing if no process holds it."""
    try:
        file = path.open(encoding="utf-8")
    except FileNotFoundError:
        return None
    with file:
        try:
            # Shared, so that two of these checks don't see each other.
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return file.read()
        return None
