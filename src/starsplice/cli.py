"""The starsplice command."""

import argparse
import os
import sqlite3
import sys
from collections import Counter
from collections.abc import Sequence
from contextlib import nullcontext
from importlib.metadata import version
from pathlib import Path

from starsplice.letterboxd import NotAnExport, read_ratings
from starsplice.plex import Library, PlexError
from starsplice.report import ReportError, open_report, write_report
from starsplice.store import open_store
from starsplice.sync import OUTCOMES, sync


class SettingError(Exception):
    """A required setting is missing."""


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
            return _import(arguments.path)
        if arguments.command == "check":
            return _check()
        if arguments.command == "map":
            return _map(arguments.link, arguments.tmdb_id, remove=arguments.remove)
        return _sync(apply=arguments.apply, report=arguments.report)
    except (
        SettingError,
        MappingError,
        NotAnExport,
        PlexError,
        ReportError,
        OSError,
        UnicodeError,
        sqlite3.Error,
    ) as error:
        print(f"starsplice: {error}", file=sys.stderr)
        return 1


def _import(path: Path) -> int:
    with path.open(encoding="utf-8-sig", newline="") as lines:
        ratings, rejected = read_ratings(lines)
    with open_store(_database()) as store:
        store.save(ratings)
    print(f"imported: {len(ratings)}")
    print(f"rejected: {len(rejected)}")
    for message in rejected:
        print(f"starsplice: {message}", file=sys.stderr)
    return 1 if rejected else 0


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
    library = _library()
    # The report is opened first, so that a bad path stops the run before any write.
    with open_report(report) if report else nullcontext() as file:
        print(f"account: {library.account_name}")
        with open_store(_database()) as store:
            results = sync(store.ratings(), library, store.overrides(), apply=apply)
        counts = Counter(result.outcome for result in results)
        if not apply:
            print("Preview only. Nothing was written to Plex. Use --apply to write.")
        for outcome in OUTCOMES:
            if outcome != ("to write" if apply else "written"):
                print(f"{outcome}: {counts[outcome]}")
        near = sum(result.year_differs for result in results)
        print(f"matched with a year that differs by one: {near}")
        if file:
            write_report(file, results)
    return 1 if counts["failed"] else 0


def _setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SettingError(f"set {name}")
    return value


def _database() -> Path:
    return Path(os.environ.get("STARSPLICE_DB") or "data/starsplice.db")
