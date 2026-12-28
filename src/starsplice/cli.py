"""The starsplice command."""

import argparse
import os
import sqlite3
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from starsplice.letterboxd import NotAnExport, read_ratings
from starsplice.plex import Library, PlexError
from starsplice.store import open_store
from starsplice.sync import OUTCOMES, sync


class SettingError(Exception):
    """A required setting is missing."""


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
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "import":
            return _import(arguments.path)
        if arguments.command == "check":
            return _check()
        return _sync(apply=arguments.apply)
    except (SettingError, NotAnExport, PlexError, OSError, UnicodeError, sqlite3.Error) as error:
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


def _library() -> Library:
    return Library(_setting("PLEX_URL"), _setting("PLEX_TOKEN"), _setting("PLEX_LIBRARY"))


def _sync(*, apply: bool) -> int:
    library = _library()
    print(f"account: {library.account_name}")
    with open_store(_database()) as store:
        counts = sync(store.ratings(), library, apply=apply)
    if not apply:
        print("Preview only. Nothing was written to Plex. Use --apply to write.")
    for outcome in OUTCOMES:
        if outcome != ("to write" if apply else "written"):
            print(f"{outcome}: {counts[outcome]}")
    return 1 if counts["failed"] else 0


def _setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SettingError(f"set {name}")
    return value


def _database() -> Path:
    return Path(os.environ.get("STARSPLICE_DB") or "data/starsplice.db")
