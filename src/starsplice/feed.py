"""Fetch and read a public Letterboxd RSS feed. Error messages hold no name, address or title."""

from collections.abc import Iterator
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from importlib.metadata import version
from math import floor
from xml.etree import ElementTree

import requests

from starsplice.letterboxd import SCORES
from starsplice.ratings import Viewing

TIMEOUT = 30
# Ten viewings and a few lists are far smaller than this.
LIMIT = 2_000_000
FILM = "{https://letterboxd.com}"
TMDB = "{https://themoviedb.org}"
# A list has none of these fields, and a film entry has some, whatever its guid says.
FILM_FIELDS = (
    f"{FILM}filmTitle",
    f"{FILM}filmYear",
    f"{FILM}watchedDate",
    f"{FILM}memberRating",
    f"{TMDB}movieId",
)
UNREADABLE = "Letterboxd sent a feed starsplice can't read: try again later"


class FeedError(Exception):
    """The feed can't be used. The message is safe to show."""


@dataclass(frozen=True)
class Feed:
    viewings: tuple[Viewing, ...]
    # Every film entry's guid, including malformed ones, to notice a gap between polls.
    guids: frozenset[str]
    malformed: int


class _NoDoctype(ElementTree.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        # Raising here stops the parser before it reads any entity.
        raise FeedError(UNREADABLE)


def fetch_feed(username: str) -> Feed:
    """Ask Letterboxd once. The caller must have checked the username's characters."""
    try:
        with requests.get(
            f"https://letterboxd.com/{username}/rss/",
            headers={"User-Agent": f"starsplice/{version('starsplice')}"},
            timeout=TIMEOUT,
            allow_redirects=False,
            stream=True,
        ) as response:
            _check(response.status_code)
            content = _read(response.iter_content(65536))
    except FeedError:
        raise
    # The original messages hold the address, so none is passed on.
    except requests.RequestException as error:
        raise FeedError("can't reach Letterboxd: check the internet connection") from error
    except Exception as error:
        raise FeedError(UNREADABLE) from error
    return parse_feed(content)


def _check(status: int) -> None:
    if status == 404:
        raise FeedError("Letterboxd has no feed for this user: check LETTERBOXD_USERNAME")
    if status in (403, 429):
        raise FeedError("Letterboxd refused the request or limited how often: try again later")
    if status != 200:
        raise FeedError(f"Letterboxd sent an unexpected answer (status {status}): try again later")


def _read(chunks: Iterator[bytes]) -> bytes:
    content = bytearray()
    for chunk in chunks:
        content += chunk
        if len(content) > LIMIT:
            raise FeedError("Letterboxd sent a feed that is too large to read")
    return bytes(content)


def parse_feed(content: bytes) -> Feed:
    try:
        parser = ElementTree.XMLParser(target=_NoDoctype())
        parser.feed(content)
        root = parser.close()
        channel = root.find("channel") if root.tag == "rss" else None
    except (ElementTree.ParseError, LookupError, ValueError) as error:
        raise FeedError(UNREADABLE) from error
    if channel is None:
        raise FeedError(UNREADABLE)
    viewings: dict[str, Viewing] = {}
    guids = set()
    malformed = 0
    for item in channel.findall("item"):
        if all(item.find(field) is None for field in FILM_FIELDS):
            continue
        guid = _text(item, "guid")
        if guid:
            guids.add(guid)
        try:
            viewing = _viewing(item, guid)
        except ValueError:
            malformed += 1
        else:
            viewings.setdefault(guid, viewing)
    return Feed(tuple(viewings.values()), frozenset(guids), malformed)


def _viewing(item: ElementTree.Element, guid: str) -> Viewing:
    title = _text(item, f"{FILM}filmTitle")
    year = _text(item, f"{FILM}filmYear")
    stars = _text(item, f"{FILM}memberRating")
    movie = _text(item, f"{TMDB}movieId")
    if not (guid and title and len(year) <= 4):
        raise ValueError
    score = None
    if stars and (score := SCORES.get(stars.removesuffix(".0"))) is None:
        raise ValueError
    published = parsedate_to_datetime(_text(item, "pubDate"))
    if published.tzinfo is None:
        raise ValueError
    tmdb_id = _number(movie) if movie else None
    return Viewing(guid, title, _number(year), tmdb_id, score, floor(published.timestamp()))


def _number(text: str) -> int:
    # SQLite holds numbers below 2 to the power of 63, which is 19 digits.
    if not (text.isascii() and text.isdigit() and len(text) < 19 and int(text) > 0):
        raise ValueError
    return int(text)


def _text(item: ElementTree.Element, tag: str) -> str:
    return (item.findtext(tag) or "").strip()
