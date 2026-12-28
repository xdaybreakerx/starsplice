"""Read a Letterboxd ratings export."""

import csv
from collections.abc import Iterable
from dataclasses import dataclass

COLUMNS = ("Date", "Name", "Year", "Letterboxd URI", "Rating")
# Whole half-stars, which is also the score Plex uses.
SCORES = {f"{score / 2:g}": score for score in range(1, 11)}


@dataclass(frozen=True)
class Rating:
    uri: str
    title: str
    year: int
    score: int


class NotAnExport(Exception):
    """The file doesn't have the columns of ratings.csv."""


def read_ratings(lines: Iterable[str]) -> tuple[list[Rating], list[str]]:
    """Return the valid ratings and a message for each rejected row."""
    reader = csv.DictReader(lines)
    absent = [column for column in COLUMNS if column not in (reader.fieldnames or ())]
    if absent:
        raise NotAnExport(f"this is not a Letterboxd ratings.csv. Missing: {', '.join(absent)}")
    ratings, rejected = [], []
    for row in reader:
        try:
            ratings.append(_rating(row))
        except ValueError as error:
            rejected.append(f"line {reader.line_num}: {error}")
    return ratings, rejected


def _rating(row: dict[str, str | None]) -> Rating:
    uri, title, year, stars = (
        (row[column] or "").strip() for column in ("Letterboxd URI", "Name", "Year", "Rating")
    )
    if not uri or not title:
        raise ValueError("the film link or name is missing")
    if not (year.isascii() and year.isdigit()):
        raise ValueError("the year is missing or not a number")
    score = SCORES.get(stars.removesuffix(".0"))
    if score is None:
        raise ValueError("the rating is not between 0.5 and 5 in half-star steps")
    return Rating(uri, title, int(year), score)
