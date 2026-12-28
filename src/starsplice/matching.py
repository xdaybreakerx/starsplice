"""Decide which films in a library each rating means. Pure functions that send no requests."""

import unicodedata
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import IntEnum

from starsplice.letterboxd import Rating


@dataclass(frozen=True)
class Film:
    """One item in a film library."""

    key: int
    title: str
    year: int | None
    original_title: str | None = None
    edition: str | None = None
    tmdb_id: int | None = None


class Step(IntEnum):
    """How a film was found. A lower step is a stricter match."""

    OVERRIDE = 0
    FEED_ID = 1
    TITLE = 2
    LOOSE = 3
    NEAR_YEAR = 4


@dataclass(frozen=True)
class Match:
    step: Step | None  # None when nothing was found.
    # Every copy of the matched film, or the films that fit when it's ambiguous.
    films: tuple[Film, ...]
    reason: str
    ambiguous: bool = False
    # Another rating of the same film and score stands for this one.
    duplicate: bool = False


def match_films(
    ratings: Sequence[Rating], films: Sequence[Film], overrides: Mapping[str, int]
) -> list[Match]:
    """Return one match for each rating, in order. Overrides map a film link to a TMDB ID."""
    index = _Index(films)
    matches = [index.find(rating, overrides.get(rating.uri)) for rating in ratings]
    return _settle_rivals(ratings, matches)


class _Index:
    def __init__(self, films: Sequence[Film]) -> None:
        self._titles: defaultdict[tuple[str, int], list[Film]] = defaultdict(list)
        self._loose: defaultdict[tuple[str, int], list[Film]] = defaultdict(list)
        self._copies: defaultdict[int, list[Film]] = defaultdict(list)
        for film in films:
            if film.tmdb_id is not None:
                self._copies[film.tmdb_id].append(film)
            if film.year is None:
                continue
            self._titles[_normalise(film.title), film.year].append(film)
            for title in {_loose(film.title), _loose(film.original_title or "")} - {""}:
                self._loose[title, film.year].append(film)

    def find(self, rating: Rating, override: int | None) -> Match:
        if override is not None:
            copies = self._copies.get(override)
            if not copies:
                return Match(None, (), "the mapped TMDB ID is not in the library")
            return Match(Step.OVERRIDE, tuple(copies), "mapped by you")
        if rating.tmdb_id is not None:
            # The feed says which film this is, so a title is never tried.
            copies = self._copies.get(rating.tmdb_id)
            if not copies:
                return Match(None, (), "the feed's TMDB ID is not in the library")
            return Match(Step.FEED_ID, tuple(copies), "same TMDB ID as the feed")
        if found := self._titles.get((_normalise(rating.title), rating.year)):
            return self._decide(Step.TITLE, found, "same title and year")
        if title := _loose(rating.title):
            if found := self._loose.get((title, rating.year)):
                reason = (
                    "title differs only in punctuation"
                    if any(_loose(film.title) == title for film in found)
                    else "original title matches"
                )
                return self._decide(Step.LOOSE, found, reason)
            found = [
                film
                for year in (rating.year - 1, rating.year + 1)
                for film in self._loose.get((title, year), [])
                if film.tmdb_id is not None
            ]
            if found:
                return self._decide(Step.NEAR_YEAR, found, "year differs by one")
        return Match(None, (), "no film with this title and year")

    def _decide(self, step: Step, found: list[Film], reason: str) -> Match:
        if len({_identity(film) for film in found}) > 1:
            return Match(step, tuple(found), f"{reason}, but several films fit", ambiguous=True)
        tmdb_id = found[0].tmdb_id
        copies = found if tmdb_id is None else self._copies[tmdb_id]
        return Match(step, tuple(copies), reason)


def _settle_rivals(ratings: Sequence[Rating], matches: list[Match]) -> list[Match]:
    """Let only one rating have each film.

    Two films from the CSV: the strictest match wins, and none if two tie. A film known only from
    the feed may be one of the CSV's films, so their scores must agree, and then they count once.
    """
    claims: defaultdict[tuple[str, int], list[int]] = defaultdict(list)
    for position, match in enumerate(matches):
        if match.films and not match.ambiguous:
            claims[_identity(match.films[0])].append(position)
    settled = list(matches)
    for rivals in claims.values():
        # Without a link, a rating may be the same Letterboxd film as one from the CSV.
        unlinked = [not ratings[position].uri for position in rivals]
        if any(ratings[position].tied for position in rivals):
            _refuse(settled, rivals, "the newest ratings of this film differ")
        elif len(rivals) == 1:
            continue
        elif any(unlinked):
            if len({ratings[position].score for position in rivals}) > 1:
                _refuse(settled, rivals, "the CSV and the feed give this film different scores")
                continue
            latest = max(rivals, key=lambda position: ratings[position].time)
            for position in rivals:
                if position != latest:
                    settled[position] = replace(matches[position], duplicate=True)
        else:
            # Every claimed match has a step, so the fallback is only for the type checker.
            steps = [matches[position].step or Step.OVERRIDE for position in rivals]
            best = min(steps)
            for position, step in zip(rivals, steps, strict=True):
                if step == best and steps.count(best) == 1:
                    continue
                how = "equally well" if step == best else "more closely"
                _refuse(settled, [position], f"another rating matches the same film {how}")
    return settled


def _refuse(matches: list[Match], positions: list[int], reason: str) -> None:
    for position in positions:
        matches[position] = replace(matches[position], reason=reason, ambiguous=True)


def _identity(film: Film) -> tuple[str, int]:
    """Items with one TMDB ID are one film. An item without an ID is a film of its own."""
    return ("item", film.key) if film.tmdb_id is None else ("tmdb", film.tmdb_id)


def _normalise(title: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", title).casefold().split())


def _loose(title: str) -> str:
    """Drop punctuation, symbols, spaces and control characters. Letters, digits and the marks
    that belong to them stay, in every script."""
    return "".join(
        character
        for character in _normalise(title)
        if unicodedata.category(character) not in ("Cc", "Cf")
        and unicodedata.category(character)[0] not in "PSZ"
    )
