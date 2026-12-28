"""Test only. Put this folder on PYTHONPATH to keep a Python process off the internet.

PlexAPI always calls https://plex.tv, so those requests go to the fake named by FAKE_PLEX_TV.
Requests to https://letterboxd.com go to the fake named by FAKE_LETTERBOXD. FAKE_TIMEOUT shortens
the timeout of those, only if the request set one.
Looking up or connecting to any host except this computer fails.
"""

import os
import socket
from typing import Any

import requests

LOCAL = {"127.0.0.1", "::1", "localhost"}

_send = requests.Session.send
_getaddrinfo = socket.getaddrinfo
_connect = socket.socket.connect


def _require_local(host: object) -> None:
    if host not in LOCAL:
        raise OSError("tests may only reach localhost")


def send(
    session: requests.Session, request: requests.PreparedRequest, **kwargs: Any
) -> requests.Response:
    if request.url and request.url.startswith("https://plex.tv/"):
        fake = os.environ.get("FAKE_PLEX_TV", "http://127.0.0.1:1")
        request.url = fake + request.url.removeprefix("https://plex.tv")
    elif request.url and request.url.startswith("https://letterboxd.com/"):
        fake = os.environ.get("FAKE_LETTERBOXD", "http://127.0.0.1:1")
        request.url = fake + request.url.removeprefix("https://letterboxd.com")
        if kwargs.get("timeout") is not None and "FAKE_TIMEOUT" in os.environ:
            kwargs["timeout"] = float(os.environ["FAKE_TIMEOUT"])
    return _send(session, request, **kwargs)


def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
    _require_local(host)
    return _getaddrinfo(host, *args, **kwargs)


def connect(self: socket.socket, address: Any) -> None:
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _require_local(address[0])
    _connect(self, address)


requests.Session.send = send  # type: ignore[assignment,method-assign]
socket.getaddrinfo = getaddrinfo
socket.socket.connect = connect  # type: ignore[assignment,method-assign]
