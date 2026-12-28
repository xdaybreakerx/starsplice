"""The starsplice command."""

import argparse
import os
import re
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Sequence
from contextlib import nullcontext
from importlib.metadata import version
from pathlib import Path

from starsplice.feed import FeedError, fetch_feed
from starsplice.letterboxd import NotAnExport, read_ratings
from starsplice.plex import Library, PlexError
from starsplice.ratings import combine, parse_export_time
from starsplice.report import ReportError, open_report, write_report
from starsplice.store import BindingError, Store, open_store
from starsplice.sync import OUTCOMES, sync


class SettingError(Exception):
    """A required setting is missing."""


class ExportTimeError(Exception):
    """The export time is missing or unusable."""


class MappingError(Exception):
    """The mapping asked for can't be made."""


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="starsplice", description="Copy your Letterboxd ratings to Plex."
    )
    parser.add_argument(
        "--version", action="version", version=f"starsplice {version('starsplice')}"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import", help="store the ratings from a Letterboxd export")
    importer.add_argument("path", type=Path, help="ratings.csv from the unzipped export")
    importer.add_argument(
        "--exported-at",
        metavar="TIME",
        help="when the export was made, from the zip file's name (required)",
    )
    commands.add_parser("check", help="show the Plex server, library and account, without writing")
    syncer = commands.add_parser("sync", help="preview the ratings Plex would get")
    syncer.add_argument("--apply", action="store_true", help="write the ratings to Plex")
    syncer.add_argument("--report", type=Path, help="write each result to this CSV file")
    mapper = commands.add_parser("map", help="say which TMDB ID a Letterboxd film is")
    mapper.add_argument("link", help="the film's Letterboxd link in ratings.csv")
    mapper.add_argument("tmdb_id", nargs="?", help="the film's TMDB ID")
    mapper.add_argument("--remove", action="store_true", help="forget the mapping")
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "import":
            return _import(arguments.path, arguments.exported_at)
        if arguments.command == "check":
            return _check()
        if arguments.command == "map":
            return _map(arguments.link, arguments.tmdb_id, remove=arguments.remove)
        return _sync(apply=arguments.apply, report=arguments.report)
    except (
        SettingError,
        ExportTimeError,
        MappingError,
        NotAnExport,
        PlexError,
        BindingError,
        ReportError,
        OSError,
        UnicodeError,
        sqlite3.Error,
    ) as error:
        print(f"starsplice: {error}", file=sys.stderr)
        return 1


def _import(path: Path, exported_at: str | None) -> int:
    exported = _exported_at(exported_at)
    with path.open(encoding="utf-8-sig", newline="") as lines:
        ratings, rejected = read_ratings(lines)
    with open_store(_database()) as store:
        store.save(ratings, exported)
    print(f"imported: {len(ratings)}")
    print(f"rejected: {len(rejected)}")
    for message in rejected:
        print(f"starsplice: {message}", file=sys.stderr)
    return 1 if rejected else 0


def _exported_at(text: str | None) -> int:
    where = (
        "it's in the name of the zip file from Letterboxd, such as"
        " --exported-at 2026-12-28-04-27-utc"
    )
    if text is None:
        raise ExportTimeError(f"give --exported-at, the time of the export: {where}")
    try:
        return parse_export_time(text, _now())
    except ValueError as error:
        raise ExportTimeError(f"--exported-at {error}: {where}") from error


def _check() -> int:
    library = _library()
    films = library.film_count()
    print(f"server: {library.server_name}")
    print(f"library: {library.name} ({films} films)")
    print(f"account: {library.account_name}")
    print(f"access: {'owner' if library.owned else 'shared'}")
    return 0


def _map(link: str, tmdb_id: str | None, *, remove: bool) -> int:
    if remove == (tmdb_id is not None):
        raise MappingError("give either a TMDB ID or --remove")
    number = None if tmdb_id is None else _tmdb_id(tmdb_id)
    with open_store(_database()) as store:
        if not store.has_rating(link):
            raise MappingError("no stored rating has that link: copy it from ratings.csv")
        if number is None:
            store.unmap(link)
            print("mapping removed")
        else:
            store.map(link, number)
            print("mapping saved")
    return 0


def _tmdb_id(text: str) -> int:
    # SQLite holds numbers below 2 to the power of 63, which is 19 digits.
    number = int(text) if text.isascii() and text.isdigit() and len(text) < 19 else 0
    if number < 1:
        raise MappingError("the TMDB ID must be a positive whole number")
    return number


def _library() -> Library:
    return Library(_setting("PLEX_URL"), _setting("PLEX_TOKEN"), _setting("PLEX_LIBRARY"))


def _sync(*, apply: bool, report: Path | None) -> int:
    username = _username()
    letterboxd_wins = _letterboxd_wins()
    # Usernames don't depend on case.
    source = username.lower()
    library = _library()
    feed_failed = False
    # The report is opened first, so that a bad path stops the run before any write.
    with open_report(report) if report else nullcontext() as file:
        with open_store(_database()) as store:
            # Before Letterboxd is asked, and before the poll or any write is stored.
            store.check(library.identity | ({"username": source} if source else {}))
            print(f"account: {library.account_name}")
            if apply:
                store.bind(library.identity)
            changed = None
            if username:
                try:
                    changed = _poll(username, store)
                except FeedError as error:
                    feed_failed = True
                    print(f"starsplice: {error}", file=sys.stderr)
            overrides = store.overrides()
            ratings = combine(store.ratings(), store.feed_ratings(), overrides)
            results = sync(
                ratings, library, overrides, store, apply=apply, letterboxd_wins=letterboxd_wins
            )
        counts = Counter(result.outcome for result in results)
        if not apply:
            print("Preview only. Nothing was written to Plex. Use --apply to write.")
        for outcome in OUTCOMES:
            if outcome != ("to write" if apply else "written"):
                print(f"{outcome}: {counts[outcome]}")
        near = sum(result.year_differs for result in results)
        print(f"matched with a year that differs by one: {near}")
        replacing = sum(result.replaces for result in results)
        print(f"replacing a differing or cleared Plex rating: {replacing}")
        if changed is not None:
            print(f"new or changed feed ratings: {changed}")
        if file:
            write_report(file, results)
    return 1 if counts["failed"] or feed_failed else 0


def _username() -> str:
    """Return the Letterboxd username, or nothing if the feed isn't wanted."""
    name = os.environ.get("LETTERBOXD_USERNAME", "").strip()
    if name and not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise SettingError("LETTERBOXD_USERNAME may hold only letters, digits and underscores")
    return name


def _letterboxd_wins() -> bool:
    policy = os.environ.get("CONFLICT_POLICY", "").strip() or "preserve"
    if policy not in ("preserve", "letterboxd_wins"):
        raise SettingError("CONFLICT_POLICY must be preserve or letterboxd_wins")
    return policy == "letterboxd_wins"


def _poll(username: str, store: Store) -> int:
    """Read the feed and store it. Return the number of new or changed ratings."""
    feed = fetch_feed(username)
    saved = store.save_poll(feed.viewings, feed.guids, _now(), username.lower())
    if feed.malformed:
        entries = "entry that is" if feed.malformed == 1 else "entries that are"
        print(f"starsplice: skipped {feed.malformed} feed {entries} malformed", file=sys.stderr)
    if saved.gap:
        print(
            "starsplice: some ratings may have been missed since the last poll:"
            " import a new CSV to fill the gap",
            file=sys.stderr,
        )
    return saved.changed


def _now() -> int:
    return int(time.time())


def _setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SettingError(f"set {name}")
    return value


def _database() -> Path:
    return Path(os.environ.get("STARSPLICE_DB") or "data/starsplice.db")
