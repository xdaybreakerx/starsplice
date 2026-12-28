"""A small Plex server, plex.tv and Letterboxd that speak HTTP and record every request.

Also runs the installed command against them.
"""

import os
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import quoteattr

ACCOUNT_TOKEN = "synthetic-account-token"
SERVER_TOKEN = "synthetic-server-token"
ACCOUNT_NAME = "invented-viewer"
SERVER_NAME = "Invented Server"
REDIRECT = Path(__file__).parent / "redirect"

Reply = tuple[int, str]


@dataclass
class Film:
    key: int
    title: str
    year: int | None
    rating: float | None = None
    tmdb_id: int | None = None
    original_title: str | None = None
    edition: str | None = None

    def xml(self, *, guids: bool) -> str:
        optional = {
            "year": self.year,
            "userRating": self.rating,
            "originalTitle": self.original_title,
            "editionTitle": self.edition,
        }
        attributes = "".join(
            f" {name}={quoteattr(str(value))}"
            for name, value in optional.items()
            if value is not None
        )
        children = ""
        if guids and self.tmdb_id is not None:
            children = f'<Guid id="imdb://tt{self.key}"/><Guid id="tmdb://{self.tmdb_id}"/>'
        return (
            f'<Video ratingKey="{self.key}" key="/library/metadata/{self.key}" type="movie"'
            f" title={quoteattr(self.title)}{attributes}>{children}</Video>"
        )


@dataclass
class FakePlex:
    films: list[Film]
    url: str = ""
    tv_url: str = ""
    requests: list[tuple[str, str]] = field(default_factory=list)
    tv_requests: list[tuple[str, str]] = field(default_factory=list)
    # Everything the Plex server was sent, to look for a token that shouldn't be there.
    received: list[str] = field(default_factory=list)
    ignore_writes: bool = False
    # Ratings keys whose writes fail.
    failing_writes: set[int] = field(default_factory=set)
    # Ratings given elsewhere after the list of films was sent, seen when one film is read.
    rated_meanwhile: dict[int, float] = field(default_factory=dict)
    # Writes that get no answer, in order: True stores the rating first, False doesn't.
    lost: list[bool] = field(default_factory=list)
    # Called while such a write is still waiting for its answer.
    on_lost: Callable[[], None] = lambda: None
    server_id: str = "fake-server"
    library_uuid: str = "invented-library-uuid"
    account_id: int = 1001
    # What plex.tv says about the account's access to this server.
    owned: bool = True
    # The token plex.tv knows the account by.
    account_token: str = ACCOUNT_TOKEN
    resource_id: str = "fake-server"
    access_token: str = SERVER_TOKEN
    # The server treats a request without a token as the owner's.
    open_access: bool = False
    # A status for every signed-in request but /identity, such as 403.
    refuse: int | None = None
    libraries: list[tuple[str, str]] = field(
        default_factory=lambda: [("movie", "Movies"), ("show", "Shows")]
    )
    # The server has gone: every connection closes without an answer.
    gone: bool = False
    # The server goes when it's asked for a path ending like this.
    gone_at: str = ""

    @property
    def writes(self) -> list[str]:
        return [path for method, path in self.requests if method != "GET"]

    def film(self, key: int) -> Film:
        return next(film for film in self.films if film.key == key)

    def respond(self, method: str, target: str, headers: Message[str, str]) -> Reply | None:
        self.requests.append((method, target))
        self.received.append(f"{target} {dict(headers)}")
        url = urlsplit(target)
        self.gone = self.gone or (bool(self.gone_at) and url.path.endswith(self.gone_at))
        if self.gone:
            return None
        if (method, url.path) == ("GET", "/identity"):
            return 200, f'<MediaContainer machineIdentifier="{self.server_id}" version="1.0"/>'
        token = headers.get("X-Plex-Token")
        # The account token is accepted too, so only a test of what was sent can catch a leak.
        accepted = token in (SERVER_TOKEN, self.account_token)
        if not accepted and not (token is None and self.open_access):
            return 401, ""
        if self.refuse:
            return self.refuse, ""
        if (method, url.path) == ("PUT", "/:/rate"):
            query = parse_qs(url.query)
            film = self.film(int(query["key"][0]))
            if film.key in self.failing_writes:
                return 500, ""
            stored = self.lost.pop(0) if self.lost else None
            if stored is not False and not self.ignore_writes:
                film.rating = float(query["rating"][0])
            if stored is not None:
                self.on_lost()
                return None
            return 200, ""
        if method != "GET":
            return 405, ""
        if url.path == "/":
            return 200, (
                f'<MediaContainer machineIdentifier="{self.server_id}" version="1.0"'
                ' friendlyName="Server Said Name" myPlexUsername="the-owner"/>'
            )
        if url.path == "/library":
            if not self.owned:
                return 403, ""
            return 200, '<MediaContainer identifier="com.plexapp.plugins.library"/>'
        if url.path.rstrip("/") == "/library/sections":
            sections = "".join(
                f'<Directory key="{key}" type="{kind}" title={quoteattr(title)}'
                f' uuid="{self.library_uuid}-{key}"/>'
                for key, (kind, title) in enumerate(self.libraries, start=1)
            )
            return 200, f"<MediaContainer>{sections}</MediaContainer>"
        films = self.films
        guids = parse_qs(url.query).get("includeGuids") == ["1"]
        if url.path.startswith("/library/metadata/"):
            films = [film for film in films if url.path.endswith(f"/{film.key}")]
            for film in films:
                film.rating = self.rated_meanwhile.pop(film.key, film.rating)
        elif url.path != "/library/sections/1/all":
            return 404, ""
        videos = "".join(film.xml(guids=guids) for film in films)
        size = len(films)
        return 200, f'<MediaContainer size="{size}" totalSize="{size}">{videos}</MediaContainer>'

    def respond_tv(self, method: str, target: str, headers: Message[str, str]) -> Reply:
        self.tv_requests.append((method, target))
        if headers.get("X-Plex-Token") != self.account_token:
            return 401, ""
        path = urlsplit(target).path
        if (method, path) == ("GET", "/api/v2/user"):
            return 200, (
                f'<user id="{self.account_id}" username="{ACCOUNT_NAME}" title="{ACCOUNT_NAME}"'
                f' authToken="{self.account_token}" scrobbleTypes="1">'
                '<subscription active="0"/><profile/></user>'
            )
        if (method, path) == ("GET", "/api/v2/resources"):
            return 200, (
                "<resources>"
                '<resource name="Another Server" clientIdentifier="another-server"'
                ' accessToken="another-token" owned="1" provides="server"/>'
                f'<resource name="{SERVER_NAME}" clientIdentifier="{self.resource_id}"'
                f' accessToken="{self.access_token}" owned="{int(self.owned)}" provides="server">'
                '<connections><connection uri="http://192.0.2.1:32400"/></connections>'
                "</resource></resources>"
            )
        return 404, ""


@contextmanager
def _serve(
    respond: Callable[[str, str, Message[str, str]], Reply | None], address: str = "127.0.0.1"
) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def reply(self) -> None:
            answer = respond(self.command, self.path, self.headers)
            # No answer at all: the connection just closes.
            if answer is None:
                self.close_connection = True
                return
            status, body = answer
            self.send_response(status)
            # A redirect's body is where it points.
            if 300 <= status < 400:
                self.send_header("Location", body)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

        do_GET = do_PUT = do_POST = do_DELETE = reply

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer((address, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield f"http://{address}:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@contextmanager
def fake_plex(*films: Film, address: str = "127.0.0.1") -> Iterator[FakePlex]:
    plex = FakePlex(list(films))
    with (
        _serve(plex.respond, address) as plex.url,
        _serve(plex.respond_tv, address) as plex.tv_url,
    ):
        yield plex


@dataclass
class FakeLetterboxd:
    body: str = ""
    status: int = 200
    # Seconds to wait before answering.
    delay: float = 0
    url: str = ""
    requests: list[tuple[str, str]] = field(default_factory=list)
    agents: list[str | None] = field(default_factory=list)

    def respond(self, method: str, target: str, headers: Message[str, str]) -> Reply:
        self.requests.append((method, target))
        self.agents.append(headers.get("User-Agent"))
        time.sleep(self.delay)
        return self.status, self.body


@contextmanager
def fake_letterboxd(body: str = "") -> Iterator[FakeLetterboxd]:
    letterboxd = FakeLetterboxd(body)
    with _serve(letterboxd.respond) as letterboxd.url:
        yield letterboxd


def environment(tmp_path: Path, plex: FakePlex | None = None) -> dict[str, str]:
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "PYTHONPATH": str(REDIRECT),
        "NO_PROXY": "*",
        "FAKE_PLEX_TV": plex.tv_url if plex else "http://127.0.0.1:1",
        "FAKE_LETTERBOXD": "http://127.0.0.1:1",
        "PLEX_URL": plex.url if plex else "",
        "PLEX_TOKEN": ACCOUNT_TOKEN,
        "PLEX_LIBRARY": "Movies",
        "STARSPLICE_DB": str(tmp_path / "state" / "starsplice.db"),
    }


def run(
    tmp_path: Path, *args: str, plex: FakePlex | None = None, **changes: str
) -> subprocess.CompletedProcess[str]:
    env = environment(tmp_path, plex) | changes
    return subprocess.run(
        ["starsplice", *args], capture_output=True, text=True, env=env, cwd=tmp_path, timeout=60
    )
