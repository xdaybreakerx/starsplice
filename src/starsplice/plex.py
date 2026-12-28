"""Read and rate films in one Plex library, as an account that plex.tv has identified."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from xml.etree import ElementTree

import requests
from plexapi import TIMEOUT
from plexapi.exceptions import PlexApiException, Unauthorized
from plexapi.library import MovieSection
from plexapi.myplex import MyPlexAccount
from plexapi.server import PlexServer
from plexapi.video import Movie
from requests import RequestException

from starsplice.matching import Film


class PlexError(Exception):
    """Plex can't be used. The message is safe to show: it has no token or address."""


class Unreachable(PlexError):
    """A request to Plex or plex.tv didn't get through."""


class NoAnswer(Unreachable):
    """A write got no answer, so Plex may or may not have it."""


@dataclass(frozen=True)
class _Failures:
    """What to say about one service when a request to it fails."""

    unreachable: str
    unauthorized: str
    refused: str
    unreadable: str


PLEX = _Failures(
    unreachable="can't reach the Plex server: check PLEX_URL and that the server is running",
    unauthorized="the Plex server rejected the access token from plex.tv:"
    " check that this account still has access",
    refused="the Plex server refused the request: check what this account may access",
    unreadable="the Plex server sent an answer starsplice can't read: check PLEX_URL",
)
PLEX_TV = _Failures(
    unreachable="can't reach plex.tv: check the internet connection and try again",
    unauthorized="plex.tv rejected PLEX_TOKEN: set it to a Plex account token",
    refused="plex.tv refused the request: check PLEX_TOKEN or try again later",
    unreadable="plex.tv sent an answer starsplice can't read: check PLEX_TOKEN or try again later",
)


@contextmanager
def _safe_errors(failures: _Failures = PLEX) -> Iterator[None]:
    # The original messages can hold a token or an address, so none is passed on.
    try:
        yield
    except PlexError:
        raise
    except Unauthorized as error:
        raise PlexError(failures.unauthorized) from error
    except PlexApiException as error:
        raise PlexError(failures.refused) from error
    except RequestException as error:
        raise Unreachable(failures.unreachable) from error
    except Exception as error:
        raise PlexError(failures.unreadable) from error


@dataclass(frozen=True)
class _Access:
    server_name: str
    account_name: str
    account_id: int | None
    owned: bool
    token: str


def _get(url: str, path: str) -> requests.Response:
    """Ask the Plex server without a token."""
    with _safe_errors():
        return requests.get(url.rstrip("/") + path, timeout=TIMEOUT, allow_redirects=False)


def _machine_identifier(url: str) -> str:
    response = _get(url, "/identity")
    with _safe_errors():
        identifier = (
            ElementTree.fromstring(response.content).get("machineIdentifier")
            if response.status_code == 200
            else None
        )
    if not identifier:
        raise PlexError("PLEX_URL doesn't answer like a Plex server: check the address")
    return identifier


def check_token(token: str) -> None:
    if not (token.isascii() and token.isprintable()):
        raise PlexError("PLEX_TOKEN has characters a token can't have: copy it again")


def _access(token: str, machine_identifier: str) -> _Access:
    check_token(token)
    with _safe_errors(PLEX_TV):
        account = MyPlexAccount(token=token)  # type: ignore[no-untyped-call]
        for resource in account.resources():  # type: ignore[no-untyped-call]
            if resource.clientIdentifier != machine_identifier:
                continue
            # PlexAPI would replace an empty token with one from its own config file.
            if not resource.accessToken:
                raise PlexError("plex.tv gave no access token for this server: try again later")
            return _Access(
                server_name=resource.name,
                account_name=account.username or account.title,
                account_id=account.id,
                owned=bool(resource.owned),
                token=resource.accessToken,
            )
    raise PlexError(
        "this account has no access to this server:"
        " check PLEX_URL, or use the token of an account that has access"
    )


class Library:
    def __init__(self, url: str, token: str, name: str) -> None:
        server_id = _machine_identifier(url)
        access = _access(token, server_id)
        # A server that lets this network in without sign-in may treat any request as the owner's.
        if not access.owned and _get(url, "/library/sections").status_code != 401:
            raise PlexError(
                "this server allows access without sign-in from here, so ratings could go to the"
                " owner's account: ask the owner to require sign-in for this network"
            )
        with _safe_errors():
            sections = PlexServer(url, access.token).library.sections()  # type: ignore[no-untyped-call]
        wanted = name.strip().lower()
        matches = [section for section in sections if section.title.strip().lower() == wanted]
        if not matches:
            raise PlexError("no library named PLEX_LIBRARY is visible to this account: check it")
        if len(matches) > 1:
            raise PlexError("more than one library is named PLEX_LIBRARY: rename all but one")
        if not isinstance(matches[0], MovieSection):
            raise PlexError("PLEX_LIBRARY is not a film library: name a film library")
        self._section = matches[0]
        # Without these, a database couldn't be kept to one destination.
        if not self._section.uuid:
            raise PlexError(PLEX.unreadable)
        if access.account_id is None:
            raise PlexError(PLEX_TV.unreadable)
        self.identity = {
            "server": server_id,
            "library": str(self._section.uuid),
            "account": str(access.account_id),
        }
        self.name: str = self._section.title
        self.server_name = access.server_name
        self.account_name = access.account_name
        self.owned = access.owned

    def film_count(self) -> int:
        with _safe_errors():
            return int(self._section.totalSize)

    def films(self) -> dict[Film, Movie]:
        """List every film once, with what PlexAPI needs to rate it."""
        with _safe_errors():
            movies = self._section.all()  # type: ignore[no-untyped-call]
            for movie in movies:
                # Otherwise PlexAPI sends a request whenever it's asked for an empty field.
                movie._autoReload = False
            return {_film(movie): movie for movie in movies}


def _film(movie: Movie) -> Film:
    ids = (guid.id.removeprefix("tmdb://") for guid in movie.guids if guid.id.startswith("tmdb://"))
    return Film(
        key=int(movie.ratingKey),
        title=movie.title or "",
        year=movie.year,
        original_title=movie.originalTitle,
        edition=movie.editionTitle,
        tmdb_id=next((int(found) for found in ids if found.isdigit()), None),
    )


def current_score(film: Movie) -> float | None:
    with _safe_errors():
        score = film.userRating
    return None if score is None else float(score)


def reread(film: Movie) -> None:
    """Ask Plex for one film again."""
    with _safe_errors():
        film.reload()  # type: ignore[no-untyped-call]


def rate(film: Movie, score: int) -> None:
    """Send a score once. The caller reads it back."""
    with _safe_errors():
        try:
            film.rate(score)  # type: ignore[no-untyped-call]
        # A timeout or a broken connection. An error status is a different exception.
        except RequestException as error:
            raise NoAnswer(PLEX.unreachable) from error
