"""The starsplice command."""

import argparse
import os
import re
import sqlite3
import sys
import time
from collections.abc import Sequence
from contextlib import nullcontext
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

from starsplice import status
from starsplice.letterboxd import NotAnExport, read_ratings
from starsplice.lock import Busy, locked, run_lock_path
from starsplice.plex import Library, PlexError, check_token
from starsplice.ratings import parse_export_time
from starsplice.report import ReportError, open_report
from starsplice.run import Run, Settings, recorded, run_sync
from starsplice.serve import hold_signals, problem, serve
from starsplice.store import BindingError, check_database, open_store

# Far longer than any token, so that the wrong file is noticed.
TOKEN_FILE_LIMIT = 4096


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
    commands.add_parser("serve", help="sync again and again until stopped")
    statuser = commands.add_parser("status", help="show how serve and the last runs are doing")
    statuser.add_argument("--check", action="store_true", help="fail unless serve is healthy")
    arguments = parser.parse_args(argv)
    if arguments.command == "serve":
        return _serve()
    try:
        if arguments.command == "import":
            return _import(arguments.path, arguments.exported_at)
        if arguments.command == "check":
            return _check()
        if arguments.command == "map":
            return _map(arguments.link, arguments.tmdb_id, remove=arguments.remove)
        if arguments.command == "status":
            (status.check if arguments.check else status.show)(_database())
            return 0
        return _sync(apply=arguments.apply, report=arguments.report)
    except Busy:
        print(
            "starsplice: another starsplice command is using the database: try again shortly",
            file=sys.stderr,
        )
        return 1
    except (
        status.Unhealthy,
        status.NoDatabase,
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
    database = _database()
    with locked(run_lock_path(database)), open_store(database) as store:
        store.save(ratings, exported)
    print(f"imported: {len(ratings)}")
    print(f"rejected: {len(rejected)}")
    for message in rejected:
        print(f"starsplice: {message}", file=sys.stderr)
    return 1 if rejected else 0


def _exported_at(text: str | None) -> int:
    where = (
        "it's in the name of the zip file from Letterboxd, such as"
        " --exported-at 2026-01-15-09-30-utc"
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
    database = _database()
    with locked(run_lock_path(database)), open_store(database) as store:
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
    return Library(_setting("PLEX_URL"), _token(), _setting("PLEX_LIBRARY"))


def _settings() -> Settings:
    username = _username()
    letterboxd_wins = _letterboxd_wins()
    return Settings(
        url=_setting("PLEX_URL"),
        token=_token(),
        library=_setting("PLEX_LIBRARY"),
        username=username,
        letterboxd_wins=letterboxd_wins,
        database=_database(),
    )


def _sync(*, apply: bool, report: Path | None) -> int:
    settings = _settings()
    run = Run(apply)

    def show(counts: dict[str, int]) -> None:
        if not apply:
            print("Preview only. Nothing was written to Plex. Use --apply to write.")
        for name, count in counts.items():
            print(f"{name}: {count}")

    def warn(message: str) -> None:
        print(f"starsplice: {message}", file=sys.stderr)

    # The report is opened first, so that a bad path stops the command before a run starts.
    with (
        locked(run_lock_path(settings.database)),
        open_report(report) if report else nullcontext() as file,
        recorded(settings.database, run, warn),
    ):
        run_sync(
            settings,
            run,
            report=file,
            warn=warn,
            account=lambda name: print(f"account: {name}"),
            show=show,
        )
    return 0 if run.succeeded else 1


def _serve() -> int:
    hold_signals()
    try:
        settings = _settings()
        _check_url(settings.url)
        check_token(settings.token)
        apply = _apply_enabled()
        interval = _interval()
        _check_writable(settings.database)
        try:
            check_database(settings.database)
        except OSError, sqlite3.Error:
            raise SettingError("STARSPLICE_DB names a file that isn't a database") from None
        try:
            serve(settings, apply=apply, interval=interval)
        except Busy:
            problem("serve is already running on this database")
        except OSError:
            problem("can't use the database's folder: check the folder's owner and STARSPLICE_DB")
    except (SettingError, PlexError) as error:
        problem(str(error))
    return 1


def _check_writable(database: Path) -> None:
    """Fail before the first run if the database or its lock files couldn't be written."""
    try:
        database.parent.mkdir(parents=True, exist_ok=True)
        usable = os.access(database.parent, os.W_OK | os.X_OK) and (
            not database.exists() or os.access(database, os.R_OK | os.W_OK)
        )
    except OSError:
        usable = False
    if not usable:
        raise SettingError(
            "can't write the database: check the folder's owner, and that of the files in it"
            " (STARSPLICE_DB)"
        )


def _check_url(url: str) -> None:
    try:
        parts = urlsplit(url)
        # Reading the port checks that it's a number.
        usable = parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0
    except ValueError:
        usable = False
    if not usable:
        raise SettingError("PLEX_URL must be an address such as http://plex:32400")


def _apply_enabled() -> bool:
    value = os.environ.get("APPLY_ENABLED", "").strip()
    if value not in ("", "false", "true"):
        raise SettingError("APPLY_ENABLED must be true or false")
    return value == "true"


def _interval() -> int:
    text = os.environ.get("SYNC_INTERVAL_SECONDS", "").strip() or "3600"
    # Nine digits are decades, and longer waits than a sleep can take are pointless.
    number = int(text) if text.isascii() and text.isdigit() and len(text) < 10 else 0
    if number < 300:
        raise SettingError("SYNC_INTERVAL_SECONDS must be a whole number, 300 or more")
    return number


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


def _now() -> int:
    return int(time.time())


def _token() -> str:
    """Return the token from PLEX_TOKEN, or from the file that PLEX_TOKEN_FILE names."""
    path = os.environ.get("PLEX_TOKEN_FILE", "").strip()
    token = os.environ.get("PLEX_TOKEN", "").strip()
    if path and token:
        raise SettingError("set PLEX_TOKEN or PLEX_TOKEN_FILE, not both")
    if path:
        return _read_token(Path(path))
    if not token:
        raise SettingError("set PLEX_TOKEN or PLEX_TOKEN_FILE")
    return token


def _read_token(path: Path) -> str:
    # No message holds the contents, or the path, which could be a token set by mistake.
    try:
        with path.open("rb") as file:
            content = file.read(TOKEN_FILE_LIMIT + 1)
    except OSError:
        raise SettingError(
            "can't read the file named by PLEX_TOKEN_FILE: check that it exists and who may read it"
        ) from None
    if len(content) > TOKEN_FILE_LIMIT:
        raise SettingError("the file named by PLEX_TOKEN_FILE is too large to hold a token")
    # Some editors start a file with a byte order mark.
    token = content.decode("utf-8-sig", errors="replace").strip()
    if not token:
        raise SettingError("the file named by PLEX_TOKEN_FILE is empty")
    if not (token.isascii() and token.isprintable()):
        raise SettingError(
            "the file named by PLEX_TOKEN_FILE has characters a token can't have: copy it again"
        )
    return token


def _setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SettingError(f"set {name}")
    return value


def _database() -> Path:
    return Path(os.environ.get("STARSPLICE_DB") or "data/starsplice.db")
