"""Keep the Letterboxd ratings and a record of what was written to Plex, in SQLite."""

import json
import sqlite3
from collections.abc import Iterable, Iterator, Mapping, Set
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
from pathlib import Path

from starsplice.letterboxd import UNDATED, Rating
from starsplice.ownership import Write
from starsplice.ratings import Viewing, remember

OVERRIDES = """
CREATE TABLE IF NOT EXISTS overrides (
    uri TEXT PRIMARY KEY,
    tmdb_id INTEGER NOT NULL CHECK (tmdb_id > 0)
) STRICT
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS ratings (
    uri TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    year INTEGER NOT NULL,
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10),
    exported_at INTEGER
) STRICT
"""

# Every film viewing seen in the feed, including unrated ones. Rows are never deleted.
VIEWINGS = """
CREATE TABLE IF NOT EXISTS feed_viewings (
    guid TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    year INTEGER NOT NULL,
    tmdb_id INTEGER CHECK (tmdb_id > 0),
    score INTEGER CHECK (score BETWEEN 1 AND 10),
    time INTEGER NOT NULL
) STRICT
"""

# The viewings in the last poll that succeeded, to notice a gap.
LAST_POLL = "CREATE TABLE IF NOT EXISTS feed_last_poll (guid TEXT PRIMARY KEY) STRICT"

# The last write to each Plex item. A row counts only while the item has the same TMDB ID.
WRITES = """
CREATE TABLE IF NOT EXISTS writes (
    item_key INTEGER PRIMARY KEY,
    tmdb_id INTEGER,
    before REAL,
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10),
    written_at INTEGER NOT NULL,
    verified INTEGER NOT NULL CHECK (verified IN (0, 1)),
    replaces INTEGER NOT NULL CHECK (replaces IN (0, 1))
) STRICT
"""

# How runs went, for status: the last run, the last success and the last successful feed poll.
# Times and counts only, never a title or an error.
RUNS = """
CREATE TABLE IF NOT EXISTS runs (
    name TEXT PRIMARY KEY CHECK (name IN ('run', 'success', 'poll')),
    at INTEGER NOT NULL,
    applied INTEGER CHECK (applied IN (0, 1)),
    succeeded INTEGER CHECK (succeeded IN (0, 1)),
    counts TEXT
) STRICT
"""

# The one server, library, account and username this database belongs to.
BINDING = "CREATE TABLE IF NOT EXISTS binding (name TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT"
NAMES = {
    "server": "Plex server",
    "library": "Plex library",
    "account": "Plex account",
    "username": "Letterboxd username",
}


class BindingError(Exception):
    """The database belongs elsewhere. The message is safe to show."""


@dataclass(frozen=True)
class Saved:
    changed: int  # New or changed feed ratings.
    gap: bool  # No viewing is shared with the poll before.


@dataclass(frozen=True)
class Record:
    at: int
    applied: bool | None = None
    succeeded: bool | None = None
    counts: dict[str, int] | None = None


class Store:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        connection.execute(SCHEMA)
        connection.execute(OVERRIDES)
        connection.execute(VIEWINGS)
        connection.execute(LAST_POLL)
        connection.execute(WRITES)
        connection.execute(BINDING)
        connection.execute(RUNS)
        columns = [row[1] for row in connection.execute("PRAGMA table_info(ratings)")]
        if "exported_at" not in columns:
            connection.execute("ALTER TABLE ratings ADD COLUMN exported_at INTEGER")

    def save(self, ratings: Iterable[Rating], exported_at: int) -> None:
        """Store an export's ratings, except where a newer export already gave one."""
        with self._connection:
            self._connection.executemany(
                "INSERT INTO ratings (uri, title, year, score, exported_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (uri) DO UPDATE SET"
                " title = excluded.title, year = excluded.year, score = excluded.score,"
                " exported_at = excluded.exported_at"
                " WHERE ratings.exported_at IS NULL"
                " OR excluded.exported_at >= ratings.exported_at",
                [(r.uri, r.title, r.year, r.score, exported_at) for r in ratings],
            )

    def ratings(self) -> list[Rating]:
        rows = self._connection.execute(
            "SELECT uri, title, year, score, exported_at FROM ratings ORDER BY title, year, uri"
        )
        return [
            Rating(uri, title, year, score, time=UNDATED if exported is None else exported)
            for uri, title, year, score, exported in rows
        ]

    def check(self, values: Mapping[str, str]) -> None:
        """Refuse a value that differs from the one the database belongs to."""
        stored = dict(self._connection.execute("SELECT name, value FROM binding"))
        for name, value in values.items():
            if stored.get(name, value) != value:
                raise BindingError(
                    f"this database belongs to a different {NAMES[name]}:"
                    " set STARSPLICE_DB to another file"
                )

    def bind(self, values: Mapping[str, str]) -> None:
        """Remember each value that isn't stored yet."""
        with self._connection:
            self._bind(values)

    def _bind(self, values: Mapping[str, str]) -> None:
        self._connection.executemany(
            "INSERT OR IGNORE INTO binding (name, value) VALUES (?, ?)", values.items()
        )

    def last_write(self, item_key: int, tmdb_id: int | None) -> Write | None:
        row = self._connection.execute(
            "SELECT before, score, verified, replaces FROM writes"
            " WHERE item_key = ? AND tmdb_id IS ?",
            [item_key, tmdb_id],
        ).fetchone()
        return None if row is None else Write(row[0], row[1], bool(row[2]), bool(row[3]))

    def start_write(self, item_key: int, tmdb_id: int | None, write: Write, now: int) -> None:
        """Record a write before it's sent, so that a crash can be recovered from."""
        with self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO writes"
                " (item_key, tmdb_id, before, score, written_at, verified, replaces)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    item_key,
                    tmdb_id,
                    write.before,
                    write.score,
                    now,
                    write.verified,
                    write.replaces,
                ],
            )

    def verify_write(self, item_key: int) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE writes SET verified = 1 WHERE item_key = ?", [item_key]
            )

    def save_poll(
        self, viewings: Iterable[Viewing], guids: Set[str], now: int, username: str
    ) -> Saved:
        """Store one successful poll, all of it or nothing. Nothing is ever removed."""
        changed = 0
        with self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            self._bind({"username": username})
            previous = {
                guid for (guid,) in self._connection.execute("SELECT guid FROM feed_last_poll")
            }
            for seen in viewings:
                row = self._connection.execute(
                    "SELECT guid, title, year, tmdb_id, score, time FROM feed_viewings"
                    " WHERE guid = ?",
                    [seen.guid],
                ).fetchone()
                known = None if row is None else Viewing(*row)
                viewing = remember(known, seen, now)
                if viewing.score != (known.score if known else None):
                    changed += 1
                self._connection.execute(
                    "INSERT OR REPLACE INTO feed_viewings VALUES (?, ?, ?, ?, ?, ?)",
                    astuple(viewing),
                )
            self._connection.execute(
                "INSERT OR REPLACE INTO runs (name, at) VALUES ('poll', ?)", [now]
            )
            self._connection.execute("DELETE FROM feed_last_poll")
            self._connection.executemany(
                "INSERT INTO feed_last_poll VALUES (?)", [(guid,) for guid in sorted(guids)]
            )
        return Saved(changed, bool(previous) and not previous & guids)

    def record_run(
        self, applied: bool, succeeded: bool, counts: Mapping[str, int] | None, now: int
    ) -> None:
        text = None if counts is None else json.dumps(counts)
        with self._connection:
            self._connection.executemany(
                "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?)",
                [
                    (name, now, applied, succeeded, text)
                    for name in (("run", "success") if succeeded else ("run",))
                ],
            )

    def feed_ratings(self) -> list[Rating]:
        """Every rated viewing, newest first."""
        rows = self._connection.execute(
            "SELECT title, year, score, tmdb_id, time FROM feed_viewings"
            " WHERE score IS NOT NULL ORDER BY time DESC, guid"
        )
        return [
            Rating("", title, year, score, tmdb_id=tmdb_id, source="feed", time=time)
            for title, year, score, tmdb_id, time in rows
        ]

    def has_rating(self, uri: str) -> bool:
        row = self._connection.execute("SELECT 1 FROM ratings WHERE uri = ?", [uri]).fetchone()
        return row is not None

    def map(self, uri: str, tmdb_id: int) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO overrides (uri, tmdb_id) VALUES (?, ?)"
                " ON CONFLICT (uri) DO UPDATE SET tmdb_id = excluded.tmdb_id",
                [uri, tmdb_id],
            )

    def unmap(self, uri: str) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM overrides WHERE uri = ?", [uri])

    def overrides(self) -> dict[str, int]:
        return dict(self._connection.execute("SELECT uri, tmdb_id FROM overrides"))


def _open_existing(path: Path) -> sqlite3.Connection:
    # Not read-only, so that SQLite can tidy up after a killed process. It creates nothing.
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True)


def check_database(path: Path) -> None:
    """Raise sqlite3.Error if the path holds something other than a database."""
    if path.exists():
        with closing(_open_existing(path)) as connection:
            connection.execute("SELECT count(*) FROM sqlite_master")


def read_history(path: Path) -> dict[str, Record]:
    """Read what's stored about runs, changing nothing."""
    with closing(_open_existing(path)) as connection:
        # A database from an earlier version has no such table yet.
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'runs'").fetchone():
            return {}
        return {
            name: Record(
                at,
                None if applied is None else bool(applied),
                None if succeeded is None else bool(succeeded),
                None if counts is None else json.loads(counts),
            )
            for name, at, applied, succeeded, counts in connection.execute("SELECT * FROM runs")
        }


@contextmanager
def open_store(path: Path) -> Iterator[Store]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        yield Store(connection)
