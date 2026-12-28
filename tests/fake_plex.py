"""A small Plex server that speaks HTTP and records every request."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import quoteattr

TOKEN = "synthetic-token"


@dataclass
class Film:
    key: int
    title: str
    year: int
    rating: float | None = None

    def xml(self) -> str:
        rating = "" if self.rating is None else f' userRating="{self.rating}"'
        return (
            f'<Video ratingKey="{self.key}" key="/library/metadata/{self.key}" type="movie"'
            f' title={quoteattr(self.title)} year="{self.year}"{rating}/>'
        )


@dataclass
class FakePlex:
    films: list[Film]
    url: str = ""
    requests: list[tuple[str, str]] = field(default_factory=list)
    ignore_writes: bool = False

    @property
    def writes(self) -> list[str]:
        return [path for method, path in self.requests if method != "GET"]

    def respond(self, method: str, target: str) -> tuple[int, str]:
        self.requests.append((method, target))
        url = urlsplit(target)
        if (method, url.path) == ("PUT", "/:/rate"):
            query = parse_qs(url.query)
            film = next(film for film in self.films if str(film.key) == query["key"][0])
            if not self.ignore_writes:
                film.rating = float(query["rating"][0])
            return 200, ""
        if method != "GET":
            return 405, ""
        if url.path == "/":
            return 200, '<MediaContainer machineIdentifier="fake" version="1.0"/>'
        if url.path == "/library":
            return 200, '<MediaContainer identifier="com.plexapp.plugins.library"/>'
        if url.path == "/library/sections":
            return 200, (
                '<MediaContainer><Directory key="1" type="movie" title="Movies"/>'
                '<Directory key="2" type="show" title="Shows"/></MediaContainer>'
            )
        films = self.films
        if url.path.startswith("/library/metadata/"):
            films = [film for film in films if url.path.endswith(f"/{film.key}")]
        elif url.path != "/library/sections/1/all":
            return 404, ""
        videos = "".join(film.xml() for film in films)
        size = len(films)
        return 200, f'<MediaContainer size="{size}" totalSize="{size}">{videos}</MediaContainer>'


@contextmanager
def fake_plex(*films: Film) -> Iterator[FakePlex]:
    plex = FakePlex(list(films))

    class Handler(BaseHTTPRequestHandler):
        def reply(self) -> None:
            if self.headers.get("X-Plex-Token") == TOKEN:
                status, body = plex.respond(self.command, self.path)
            else:
                status, body = 401, ""
            self.send_response(status)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

        do_GET = do_PUT = do_POST = do_DELETE = reply

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    plex.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield plex
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
