"""Keep the latest Letterboxd ratings in SQLite."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from starsplice.letterboxd import Rating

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


@contextmanager
def open_store(path: Path) -> Iterator[Store]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        yield Store(connection)
