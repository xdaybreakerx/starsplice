"""Decide what each rating needs, and apply it only when asked."""

import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable

from plexapi.video import Movie

from starsplice.letterboxd import Rating
from starsplice.plex import Library, PlexError, current_score, rate

OUTCOMES = ("to write", "written", "unchanged", "missing", "ambiguous", "conflicting", "failed")


def sync(ratings: Iterable[Rating], library: Library, *, apply: bool) -> Counter[str]:
    films: defaultdict[tuple[str, int], list[Movie]] = defaultdict(list)
    for film in library.films():
        if film.title and film.year:
            films[_key(film.title, film.year)].append(film)
    return Counter(
        _outcome(rating, films.get(_key(rating.title, rating.year), []), apply=apply)
        for rating in ratings
    )


def _key(title: str, year: int) -> tuple[str, int]:
    return " ".join(unicodedata.normalize("NFKC", title).casefold().split()), year


def _outcome(rating: Rating, matches: list[Movie], *, apply: bool) -> str:
    if not matches:
        return "missing"
    if len(matches) > 1:
        return "ambiguous"
    film = matches[0]
    try:
        current = current_score(film)
        if current == rating.score:
            return "unchanged"
        if current is not None:
            return "conflicting"
        if not apply:
            return "to write"
        rate(film, rating.score)
    except PlexError:
        return "failed"
    return "written"
