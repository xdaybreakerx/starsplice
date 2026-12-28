"""Say how serve and the last runs are doing, from the files alone."""

import time
from pathlib import Path

from starsplice.lock import holder, serve_lock_path
from starsplice.run import summary
from starsplice.schedule import ago, healthy, utc
from starsplice.store import read_history


class Unhealthy(Exception):
    """What a health check reports."""


class NoDatabase(Exception):
    """There is nothing to report on."""


def show(database: Path) -> None:
    if not database.is_file():
        raise NoDatabase("there is no database yet: check STARSPLICE_DB, or run a sync first")
    history = read_history(database)
    now = int(time.time())
    serving = _serving(database, now)

    def when(moment: int) -> str:
        return f"{utc(moment)} ({ago(now - moment)})"

    def mode(applied: bool | None) -> str:
        return "applied" if applied else "preview"

    print(f"serve: running, started {when(serving[0])}" if serving else "serve: not running")
    if last := history.get("run"):
        outcome = "succeeded" if last.succeeded else "failed"
        print(f"last run: {when(last.at)}, {mode(last.applied)}, {outcome}")
        print(f"counts: {'none' if last.counts is None else summary(last.counts)}")
    else:
        print("last run: none")
    success = history.get("success")
    described = f"{when(success.at)}, {mode(success.applied)}" if success else "none"
    print(f"last successful sync: {described}")
    poll = history.get("poll")
    print(f"last successful feed poll: {when(poll.at) if poll else 'none'}")


def check(database: Path) -> None:
    """Fail unless serve runs and has lately succeeded, or has only just started."""
    now = int(time.time())
    serving = _serving(database, now)
    if serving is None:
        raise Unhealthy("serve isn't running")
    started, interval = serving
    success = read_history(database).get("success") if database.is_file() else None
    succeeded = success.at if success else None
    if not healthy(now, started=started, succeeded=succeeded, interval=interval):
        raise Unhealthy("no run has succeeded within three intervals")
    print("healthy")


def _serving(database: Path, now: int) -> tuple[int, int] | None:
    """Return when the running serve started and its interval."""
    text = holder(serve_lock_path(database))
    if text is None:
        return None
    fields = text.split()
    # Empty for a moment while serve starts.
    if len(fields) != 2:
        return now, 3600
    return int(fields[0]), int(fields[1])
