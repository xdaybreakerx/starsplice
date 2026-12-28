"""Keep the latest Letterboxd ratings in SQLite."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from starsplice.letterboxd import Rating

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
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10)
) STRICT
"""


class Store:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        connection.execute(SCHEMA)
        connection.execute(OVERRIDES)

    def save(self, ratings: Iterable[Rating]) -> None:
        with self._connection:
            self._connection.executemany(
                "INSERT INTO ratings (uri, title, year, score) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (uri) DO UPDATE SET"
                " title = excluded.title, year = excluded.year, score = excluded.score",
                [(rating.uri, rating.title, rating.year, rating.score) for rating in ratings],
            )

    def ratings(self) -> list[Rating]:
        rows = self._connection.execute(
            "SELECT uri, title, year, score FROM ratings ORDER BY title, year, uri"
        )
        return [Rating(*row) for row in rows]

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
