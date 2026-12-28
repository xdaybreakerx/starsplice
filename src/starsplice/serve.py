"""Sync on an interval until told to stop."""

import os
import signal
import sqlite3
import sys
import threading
import time
from contextlib import suppress
from typing import NoReturn, TextIO

from starsplice.lock import Busy, locked, run_lock_path, serve_lock_path
from starsplice.plex import PlexError, Unreachable
from starsplice.run import Run, Settings, recorded, run_sync, summary
from starsplice.schedule import after_run, utc
from starsplice.store import BindingError

STOP = {signal.SIGTERM, signal.SIGINT}


def log(message: str, stream: TextIO | None = None) -> None:
    """Print one timestamped line at once, to stderr unless told otherwise."""
    # A closed pipe mustn't end serve.
    with suppress(OSError):
        print(f"{utc(int(time.time()))} {message}", file=stream or sys.stderr, flush=True)


def problem(message: str) -> None:
    log(f"starsplice: {message}")


def hold_signals() -> None:
    """Keep the stop signals waiting until serve asks for one, in every thread."""
    for number in STOP:
        # A signal that's ignored could be thrown away instead of kept.
        signal.signal(number, lambda *_: None)
    signal.pthread_sigmask(signal.SIG_BLOCK, STOP)


def serve(settings: Settings, *, apply: bool, interval: int) -> NoReturn:
    """Run until SIGTERM or SIGINT. The caller must have called hold_signals."""
    # status takes this lock for a moment to see whether serve runs, so wait that out.
    with locked(serve_lock_path(settings.database), patience=1) as lock:
        os.ftruncate(lock, 0)
        os.write(lock, f"{int(time.time())} {interval}\n".encode())
        threading.Thread(target=_work, args=(settings, apply, interval), daemon=True).start()
        signal.sigwait(STOP)
        # At once, whatever the other thread is waiting for. The record of writes is made to
        # survive this, and every line has been flushed.
        os._exit(0)


def _work(settings: Settings, apply: bool, interval: int) -> None:
    try:
        retries = 0
        while True:
            run = _attempt(settings, apply)
            delay, retries = (
                (interval, retries)
                if run is None
                else after_run(
                    interval, retries, succeeded=run.succeeded, unreachable=run.unreachable
                )
            )
            time.sleep(delay)
    except BaseException as error:
        problem(f"serve can't go on: {type(error).__name__}")
    finally:
        # Only a fault outside a run gets here. A process that stays alive but idle is worse.
        os._exit(1)


def _attempt(settings: Settings, apply: bool) -> Run | None:
    """Do one run and log it. Return nothing if it was skipped."""
    run = Run(apply)
    mode = "applied" if apply else "preview"
    try:
        with locked(run_lock_path(settings.database)), recorded(settings.database, run, problem):
            run_sync(
                settings,
                run,
                report=None,
                warn=problem,
                account=lambda name: None,
                show=lambda counts: log(f"{mode}: {summary(counts)}", sys.stdout),
            )
    except Busy:
        problem("skipped a run: another starsplice command is using the database")
        return None
    except (PlexError, BindingError) as error:
        run.unreachable = isinstance(error, Unreachable)
        problem(str(error))
    # Any other message could hold a path, a title or a name, so only the type is logged.
    except sqlite3.Error as error:
        problem(f"the database couldn't be used: {type(error).__name__}")
    except Exception as error:
        problem(f"the run failed: {type(error).__name__}")
    if run.counts is None:
        log(f"{mode}: the run failed before any rating was compared", sys.stdout)
    return run
