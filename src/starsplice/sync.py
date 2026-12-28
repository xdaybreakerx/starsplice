"""Decide what each rating needs, and apply it only when asked."""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from plexapi.video import Movie

from starsplice.letterboxd import Rating
from starsplice.matching import Film, Step, match_films
from starsplice.ownership import CONFLICTS, Verdict, Write, judge
from starsplice.plex import (
    Library,
    NoAnswer,
    PlexError,
    Unreachable,
    current_score,
    rate,
    reread,
)
from starsplice.store import Store

OUTCOMES = (
    "to write",
    "written",
    "unchanged",
    "missing",
    "ambiguous",
    "conflicting",
    "failed",
    "not tried",
)


@dataclass(frozen=True)
class Result:
    rating: Rating
    outcome: str
    reason: str
    year_differs: bool
    # The copies of the matched film, or the films that fit an ambiguous rating.
    copies: tuple[tuple[Film, Movie], ...]
    # It writes, or would write, over a differing or cleared Plex rating.
    replaces: bool = False


@dataclass(frozen=True)
class Synced:
    results: list[Result]
    # Why the run stopped before trying every rating, if it did.
    stopped: str | None = None


# Why a copy's rating is left alone, or what a write replaces.
KEPT = {
    Verdict.CHANGED: "a copy's rating was changed in Plex",
    Verdict.CLEARED: "a copy's rating was cleared in Plex",
    Verdict.FOREIGN: "a copy has a rating that was never Starsplice's",
}
REPLACED = {
    Verdict.CHANGED: "replaces a rating changed in Plex",
    Verdict.CLEARED: "replaces a rating cleared in Plex",
    Verdict.FOREIGN: "replaces a rating that was never Starsplice's",
}


class _ChangedMeanwhile(Exception):
    """Someone changed or cleared the rating while a write was waiting for its answer."""

    def __init__(self, verdict: Verdict) -> None:
        super().__init__()
        self.verdict = verdict


@dataclass(frozen=True)
class _Copy:
    film: Film
    movie: Movie
    verdict: Verdict


def sync(
    ratings: Sequence[Rating],
    library: Library,
    overrides: Mapping[str, int],
    store: Store,
    *,
    apply: bool,
    letterboxd_wins: bool,
) -> Synced:
    movies = library.films()
    results = []
    stopped = None
    for rating, match in zip(ratings, match_films(ratings, list(movies), overrides), strict=True):
        if match.duplicate:
            continue
        reason = match.reason
        replaces = False
        if stopped:
            outcome = "not tried"
        elif rating.tied:
            outcome = "ambiguous"
            reason = "the newest ratings of this film differ"
        elif match.ambiguous:
            outcome = "ambiguous"
        elif not match.films:
            outcome = "missing"
        else:
            matched = [(film, movies[film]) for film in match.films]
            try:
                outcome, notes = _outcome(
                    rating.score, matched, store, apply=apply, letterboxd_wins=letterboxd_wins
                )
                replaces = outcome in ("to write", "written") and bool(notes)
                reason = "; ".join([reason, *notes])
            except _ChangedMeanwhile as changed:
                outcome = "conflicting"
                reason += f"; {KEPT[changed.verdict]}"
            except PlexError as error:
                outcome = "failed"
                reason += f"; {error}"
                # Every other write would only wait for the same silence.
                if isinstance(error, Unreachable):
                    stopped = str(error)
        results.append(
            Result(
                rating,
                outcome,
                reason,
                match.step is Step.NEAR_YEAR and not match.ambiguous,
                tuple((film, movies[film]) for film in match.films),
                replaces,
            )
        )
    return Synced(results, stopped)


def _outcome(
    score: int,
    matched: list[tuple[Film, Movie]],
    store: Store,
    *,
    apply: bool,
    letterboxd_wins: bool,
) -> tuple[str, list[str]]:
    """Treat the copies of one film as one: under preserve, a conflict in any stops every write.

    Return the outcome, and why a rating is kept or what gets replaced.
    """
    copies = _judge(score, matched, store, apply=apply)
    if apply and _settled(copies, letterboxd_wins) is None:
        # The list of films may be old by now, so compare with each copy again before writing.
        for _, movie in matched:
            reread(movie)
        copies = _judge(score, matched, store, apply=apply)
    if settled := _settled(copies, letterboxd_wins):
        kept = {KEPT[c.verdict] for c in copies if c.verdict in CONFLICTS}
        return settled, sorted(kept) if settled == "conflicting" else []
    writes = [copy for copy in copies if copy.verdict is not Verdict.SAME]
    notes = sorted({REPLACED[copy.verdict] for copy in writes if copy.verdict in CONFLICTS})
    if not apply:
        return "to write", notes
    for copy in writes:
        _write(score, copy, store)
    return "written", notes


def _judge(
    score: int, matched: list[tuple[Film, Movie]], store: Store, *, apply: bool
) -> list[_Copy]:
    copies = []
    for film, movie in matched:
        last = store.last_write(film.key, film.tmdb_id)
        verdict = judge(current_score(movie), score, last)
        # The score of an unfinished write is there, so it did arrive.
        if apply and verdict is Verdict.SAME and last and not last.verified and last.score == score:
            store.verify_write(film.key)
        copies.append(_Copy(film, movie, verdict))
    return copies


def _settled(copies: list[_Copy], letterboxd_wins: bool) -> str | None:
    """Return the outcome if nothing should be written."""
    if not letterboxd_wins and any(copy.verdict in CONFLICTS for copy in copies):
        return "conflicting"
    return "unchanged" if all(copy.verdict is Verdict.SAME for copy in copies) else None


def _write(score: int, copy: _Copy, store: Store) -> None:
    """Record, write, read back and mark verified. The row stays unverified if anything fails."""
    before = current_score(copy.movie)
    write = Write(before, score, verified=False, replaces=copy.verdict in CONFLICTS)
    store.start_write(copy.film.key, copy.film.tmdb_id, write, int(time.time()))
    try:
        rate(copy.movie, score)
    except NoAnswer:
        reread(copy.movie)
        found = current_score(copy.movie)
        if found != score:
            if found != before:
                verdict = Verdict.CLEARED if found is None else Verdict.CHANGED
                raise _ChangedMeanwhile(verdict) from None
            rate(copy.movie, score)
    reread(copy.movie)
    if current_score(copy.movie) != score:
        raise PlexError("Plex didn't keep the rating")
    store.verify_write(copy.film.key)
