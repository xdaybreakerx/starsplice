"""Test only. Put this folder on PYTHONPATH to keep a Python process off the internet.

PlexAPI always calls https://plex.tv, so those requests go to the fake named by FAKE_PLEX_TV.
Requests to https://letterboxd.com go to the fake named by FAKE_LETTERBOXD. FAKE_TIMEOUT shortens
the timeout of those, only if the request set one.
Looking up or connecting to any host except this computer fails. FAKE_HOST names one more that is
allowed, for the fakes as a container sees them.
With FAKE_SLEEP naming a folder, a sleep of a minute or more is logged to its file "sleeps" and
lasts until the test creates its file "wake". While the file named by FAKE_CRASH exists, comparing
titles raises an unexpected error.
"""

import os
import socket
import time
import unicodedata
from pathlib import Path
from typing import Any, Literal

import requests

LOCAL = {"127.0.0.1", "::1", "localhost"}

_send = requests.Session.send
_getaddrinfo = socket.getaddrinfo
_connect = socket.socket.connect
_sleep = time.sleep
_normalize = unicodedata.normalize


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


def sleep(seconds: float) -> None:
    folder = os.environ.get("FAKE_SLEEP")
    if not folder or seconds < 60:
        _sleep(seconds)
        return
    with open(Path(folder) / "sleeps", "a", encoding="utf-8") as log:
        log.write(f"{seconds:g}\n")
    wake = Path(folder) / "wake"
    while not wake.exists():
        _sleep(0.01)
    wake.unlink()


def normalize(form: Literal["NFC", "NFD", "NFKC", "NFKD"], text: str) -> str:
    if (crash := os.environ.get("FAKE_CRASH")) and os.path.exists(crash):
        # The message stands for anything private that an unexpected error might hold.
        raise RuntimeError(f"invented private detail about {text}")
    return _normalize(form, text)


# A container reaches the fakes on its host, which has another name there.
if _host := os.environ.get("FAKE_HOST"):
    LOCAL |= {_host, *(str(found[4][0]) for found in _getaddrinfo(_host, None))}

time.sleep = sleep  # type: ignore[assignment]
unicodedata.normalize = normalize
requests.Session.send = send  # type: ignore[assignment,method-assign]
socket.getaddrinfo = getaddrinfo
socket.socket.connect = connect  # type: ignore[assignment,method-assign]
