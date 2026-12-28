"""Decide what each rating needs, and apply it only when asked."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from plexapi.video import Movie

from starsplice.letterboxd import Rating
from starsplice.matching import Film, Step, match_films
from starsplice.plex import Library, PlexError, current_score, rate, reread

OUTCOMES = ("to write", "written", "unchanged", "missing", "ambiguous", "conflicting", "failed")


@dataclass(frozen=True)
class Result:
    rating: Rating
    outcome: str
    reason: str
    year_differs: bool
    # The copies of the matched film, or the films that fit an ambiguous rating.
    copies: tuple[tuple[Film, Movie], ...]


def sync(
    ratings: Sequence[Rating], library: Library, overrides: Mapping[str, int], *, apply: bool
) -> list[Result]:
    movies = library.films()
    results = []
    for rating, match in zip(ratings, match_films(ratings, list(movies), overrides), strict=True):
        if match.duplicate:
            continue
        reason = match.reason
        if rating.tied:
            outcome = "ambiguous"
            reason = "the newest ratings of this film differ"
        elif match.ambiguous:
            outcome = "ambiguous"
        elif not match.films:
            outcome = "missing"
        else:
            copies = [movies[film] for film in match.films]
            try:
                outcome = _outcome(rating.score, copies, apply=apply)
                if outcome == "conflicting":
                    reason += "; a copy has a different rating in Plex"
            except PlexError as error:
                outcome = "failed"
                reason += f"; {error}"
        results.append(
            Result(
                rating,
                outcome,
                reason,
                match.step is Step.NEAR_YEAR and not match.ambiguous,
                tuple((film, movies[film]) for film in match.films),
            )
        )
    return results


def _outcome(score: int, copies: list[Movie], *, apply: bool) -> str:
    """Treat the copies of one film as one: a conflict in any of them stops every write."""
    if settled := _settled(score, copies):
        return settled
    if not apply:
        return "to write"
    # The list of films may be old by now, so compare with each copy again before writing.
    for copy in copies:
        reread(copy)
    if settled := _settled(score, copies):
        return settled
    for copy in copies:
        if current_score(copy) != score:
            rate(copy, score)
    return "written"


def _settled(score: int, copies: list[Movie]) -> str | None:
    """Return the outcome if nothing should be written."""
    current = [current_score(copy) for copy in copies]
    if any(value not in (None, score) for value in current):
        return "conflicting"
    return "unchanged" if all(value == score for value in current) else None
