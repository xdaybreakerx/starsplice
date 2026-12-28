"""Keep the latest Letterboxd ratings from the CSV and the feed in SQLite."""

import sqlite3
from collections.abc import Iterable, Iterator, Set
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
from pathlib import Path

from starsplice.letterboxd import UNDATED, Rating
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


@dataclass(frozen=True)
class Saved:
    changed: int  # New or changed feed ratings.
    gap: bool  # No viewing is shared with the poll before.


class Store:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        connection.execute(SCHEMA)
        connection.execute(OVERRIDES)
        connection.execute(VIEWINGS)
        connection.execute(LAST_POLL)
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

    def save_poll(self, viewings: Iterable[Viewing], guids: Set[str], now: int) -> Saved:
        """Store one successful poll, all of it or nothing. Nothing is ever removed."""
        changed = 0
        with self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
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
            self._connection.execute("DELETE FROM feed_last_poll")
            self._connection.executemany(
                "INSERT INTO feed_last_poll VALUES (?)", [(guid,) for guid in sorted(guids)]
            )
        return Saved(changed, bool(previous) and not previous & guids)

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


@contextmanager
def open_store(path: Path) -> Iterator[Store]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        yield Store(connection)
