"""One run of a sync, as sync and serve do it, and the record of how it went."""

import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from starsplice.feed import FeedError, fetch_feed
from starsplice.plex import Library
from starsplice.ratings import combine
from starsplice.report import write_report
from starsplice.store import Store, open_store
from starsplice.sync import OUTCOMES, sync


@dataclass(frozen=True)
class Settings:
    url: str
    token: str
    library: str
    username: str
    letterboxd_wins: bool
    database: Path


@dataclass
class Run:
    apply: bool
    # The lines of the summary. None if the run ended before any rating was compared.
    counts: dict[str, int] | None = None
    succeeded: bool = False
    # The run stopped because Plex or plex.tv couldn't be reached.
    unreachable: bool = False


Say = Callable[[str], None]


def summary(counts: dict[str, int]) -> str:
    """Put a run's counts on one line."""
    return ", ".join(f"{name}: {count}" for name, count in counts.items())


@contextmanager
def recorded(database: Path, run: Run, warn: Say) -> Iterator[None]:
    """Store how the run went when it ends, however it ends."""
    try:
        yield
    finally:
        try:
            with open_store(database) as store:
                store.record_run(run.apply, run.succeeded, run.counts, int(time.time()))
        # Not worth hiding whatever else went wrong.
        except Exception as error:
            warn(f"couldn't record the run: {type(error).__name__}")


def run_sync(
    settings: Settings,
    run: Run,
    *,
    report: TextIO | None,
    warn: Say,
    account: Say,
    show: Callable[[dict[str, int]], None],
) -> None:
    """Read the feed, compare with Plex and apply if asked. The caller holds the run lock."""
    # Usernames don't depend on case.
    source = settings.username.lower()
    library = Library(settings.url, settings.token, settings.library)
    feed_failed = False
    with open_store(settings.database) as store:
        # Before Letterboxd is asked, and before the poll or any write is stored.
        store.check(library.identity | ({"username": source} if source else {}))
        account(library.account_name)
        if run.apply:
            store.bind(library.identity)
        changed = None
        if settings.username:
            try:
                changed = _poll(settings.username, store, warn)
            except FeedError as error:
                feed_failed = True
                warn(str(error))
        overrides = store.overrides()
        ratings = combine(store.ratings(), store.feed_ratings(), overrides)
        synced = sync(
            ratings,
            library,
            overrides,
            store,
            apply=run.apply,
            letterboxd_wins=settings.letterboxd_wins,
        )
    results = synced.results
    outcomes = Counter(result.outcome for result in results)
    absent = "to write" if run.apply else "written"
    run.counts = {outcome: outcomes[outcome] for outcome in OUTCOMES if outcome != absent}
    run.counts["matched with a year that differs by one"] = sum(r.year_differs for r in results)
    run.counts["replacing a differing or cleared Plex rating"] = sum(r.replaces for r in results)
    if changed is not None:
        run.counts["new or changed feed ratings"] = changed
    if synced.stopped:
        run.unreachable = True
        warn(synced.stopped)
    show(run.counts)
    if report:
        write_report(report, results)
    run.succeeded = not (outcomes["failed"] or feed_failed)


def _poll(username: str, store: Store, warn: Say) -> int:
    """Read the feed and store it. Return the number of new or changed ratings."""
    feed = fetch_feed(username)
    saved = store.save_poll(feed.viewings, feed.guids, int(time.time()), username.lower())
    if feed.malformed:
        entries = "entry that is" if feed.malformed == 1 else "entries that are"
        warn(f"skipped {feed.malformed} feed {entries} malformed")
    if saved.gap:
        warn(
            "some ratings may have been missed since the last poll:"
            " import a new CSV to fill the gap"
        )
    return saved.changed
