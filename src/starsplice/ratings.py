"""The rules for when a rating counts from, and which ratings are one film. Pure functions."""

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from math import floor

from starsplice.letterboxd import Rating


@dataclass(frozen=True)
class Viewing:
    """One film viewing in the feed."""

    guid: str
    title: str
    year: int
    tmdb_id: int | None
    score: int | None
    time: int  # UTC seconds: the publication, or when a new score was first seen.


def parse_export_time(text: str, now: int) -> int:
    """Read ISO 8601 with a timezone, or the form in the name of Letterboxd's zip file."""
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d-\d\d-\d\d-utc", text):
            moment = datetime.strptime(text, "%Y-%m-%d-%H-%M-utc").replace(tzinfo=UTC)
        else:
            moment = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("is not a time") from None
    if moment.tzinfo is None:
        raise ValueError("has no timezone")
    seconds = floor(moment.timestamp())
    if seconds > now:
        raise ValueError("is in the future")
    return seconds


def remember(known: Viewing | None, seen: Viewing, now: int) -> Viewing:
    """Return what to store for a viewing, given what was stored before."""
    # Without a film ID there is no rating to keep.
    score = None if seen.tmdb_id is None else seen.score
    if known is None:
        return replace(seen, score=score, time=min(seen.time, now))
    if score is None:
        score, time = known.score, known.time
    elif score == known.score:
        time = known.time
    else:
        time = now
    return replace(seen, tmdb_id=seen.tmdb_id or known.tmdb_id, score=score, time=time)


def combine(
    csv: Sequence[Rating], viewings: Sequence[Rating], overrides: Mapping[str, int]
) -> list[Rating]:
    """Return the rating that counts for each Letterboxd film.

    Viewings are the feed's rated viewings, each with a TMDB ID. A CSV rating joins the feed film
    that the user mapped it to, or the only one with exactly its title and year.
    """
    films: defaultdict[int | None, list[Rating]] = defaultdict(list)
    for viewing in viewings:
        films[viewing.tmdb_id].append(viewing)
    joined = _join(csv, films, overrides)
    combined = []
    for rating in csv:
        if tmdb_id := joined.get(rating.uri):
            winner = _latest([rating, *films.pop(tmdb_id)])
            combined.append(
                replace(
                    winner, uri=rating.uri, title=rating.title, year=rating.year, tmdb_id=tmdb_id
                )
            )
        else:
            combined.append(rating)
    combined += [_latest(left) for left in films.values()]
    return sorted(combined, key=lambda r: (r.title, r.year, r.uri, r.tmdb_id or 0))


def _join(
    csv: Sequence[Rating],
    films: Mapping[int | None, Sequence[Rating]],
    overrides: Mapping[str, int],
) -> dict[str, int]:
    """Say which feed film each CSV link is. Anything uncertain is left apart."""
    mapped: defaultdict[int, list[str]] = defaultdict(list)
    for rating in csv:
        if rating.uri in overrides:
            mapped[overrides[rating.uri]].append(rating.uri)
    joined = {
        uris[0]: tmdb_id for tmdb_id, uris in mapped.items() if len(uris) == 1 and tmdb_id in films
    }

    counts = Counter((rating.title, rating.year) for rating in csv)
    only = {(r.title, r.year): r.uri for r in csv if counts[r.title, r.year] == 1}
    claims: defaultdict[str, list[int]] = defaultdict(list)
    for tmdb_id, viewings in films.items():
        if tmdb_id is None or tmdb_id in joined.values():
            continue
        uris = {only[r.title, r.year] for r in viewings if (r.title, r.year) in only}
        if len(uris) == 1:
            claims[uris.pop()].append(tmdb_id)
    for uri, tmdb_ids in claims.items():
        if len(tmdb_ids) == 1 and uri not in joined:
            joined[uri] = tmdb_ids[0]
    return joined


def _latest(ratings: Sequence[Rating]) -> Rating:
    """The newest rating counts. If the newest have different scores, none does."""
    newest = max(rating.time for rating in ratings)
    top = [rating for rating in ratings if rating.time == newest]
    return replace(top[0], tied=len({rating.score for rating in top}) > 1)
