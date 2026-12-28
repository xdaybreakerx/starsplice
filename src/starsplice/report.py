"""Write what a sync decided to a CSV file."""

import csv
import os
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO

from starsplice.plex import current_score
from starsplice.sync import Result

COLUMNS = (
    "outcome",
    "reason",
    "letterboxd_link",
    "title",
    "year",
    "score",
    "plex_title",
    "plex_year",
    "edition",
    "tmdb_id",
    "plex_rating",
    "source",
)


class ReportError(Exception):
    """The report file can't be written."""


@contextmanager
def open_report(path: Path) -> Iterator[TextIO]:
    """Open a report before anything else happens. It replaces the file only once complete."""
    message = "can't write the report file: check the path given to --report"
    if path.is_dir():
        raise ReportError(message)
    try:
        # A mistyped path must not cost someone their database or their export.
        if path.exists() and not _is_report(path):
            raise ReportError("--report names a file that isn't a starsplice report: use another")
        # Only this user may read the file, which holds their ratings.
        handle, draft = tempfile.mkstemp(dir=path.parent, prefix=".starsplice-", suffix=".csv")
    except OSError as error:
        raise ReportError(message) from error
    try:
        with open(handle, "w", encoding="utf-8", newline="") as file:
            yield file
        os.replace(draft, path)
    finally:
        Path(draft).unlink(missing_ok=True)


def _is_report(path: Path) -> bool:
    # Earlier reports lack the last column, so only the ones before it are compared.
    header = ",".join(COLUMNS[:-1]).encode()
    with path.open("rb") as file:
        return file.read(len(header)) == header


def write_report(file: TextIO, results: Iterable[Result]) -> None:
    """Write a row for each rating, and one more for each extra copy or candidate."""
    writer = csv.writer(file)
    writer.writerow(COLUMNS)
    for result in results:
        rating = result.rating
        start = (
            result.outcome,
            result.reason,
            rating.uri,
            rating.title,
            rating.year,
            rating.score,
        )
        if not result.copies:
            writer.writerow((*start, "", "", "", "", "", rating.source))
        for film, movie in result.copies:
            current = current_score(movie)
            writer.writerow(
                (
                    *start,
                    film.title,
                    film.year,
                    film.edition,
                    film.tmdb_id,
                    "" if current is None else f"{current:g}",
                    rating.source,
                )
            )
