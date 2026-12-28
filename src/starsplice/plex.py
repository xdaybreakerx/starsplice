"""Read and rate films in one Plex library."""

from collections.abc import Iterator
from contextlib import contextmanager

from plexapi.exceptions import NotFound, PlexApiException, Unauthorized
from plexapi.library import MovieSection
from plexapi.server import PlexServer
from plexapi.video import Movie
from requests import RequestException


class PlexError(Exception):
    """Plex can't be used. The message is safe to show: it has no token or address."""


@contextmanager
def _safe_errors() -> Iterator[None]:
    try:
        yield
    except Unauthorized as error:
        raise PlexError("Plex rejected the token") from error
    except (PlexApiException, RequestException) as error:
        raise PlexError(f"the request to Plex failed ({type(error).__name__})") from error


class Library:
    def __init__(self, url: str, token: str, name: str) -> None:
        with _safe_errors():
            library = PlexServer(url, token).library  # type: ignore[no-untyped-call]
            try:
                section = library.section(name)
            except NotFound as error:
                raise PlexError("PLEX_LIBRARY doesn't name a library on this server") from error
        if not isinstance(section, MovieSection):
            raise PlexError("PLEX_LIBRARY is not a film library")
        self._section = section

    def films(self) -> list[Movie]:
        with _safe_errors():
            return list(self._section.all())  # type: ignore[no-untyped-call]


def current_score(film: Movie) -> float | None:
    with _safe_errors():
        score = film.userRating
    return None if score is None else float(score)


def rate(film: Movie, score: int) -> None:
    """Write a score, then read it back."""
    with _safe_errors():
        film.rate(score)  # type: ignore[no-untyped-call]
        film.reload()  # type: ignore[no-untyped-call]
    if current_score(film) != score:
        raise PlexError("Plex didn't keep the rating")
