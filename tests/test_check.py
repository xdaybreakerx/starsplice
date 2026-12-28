"""Which account the command acts as, against a fake Plex server and a fake plex.tv."""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_plex import (
    ACCOUNT_NAME,
    ACCOUNT_TOKEN,
    SERVER_NAME,
    SERVER_TOKEN,
    FakePlex,
    Film,
    environment,
    fake_plex,
    run,
)

IDENTITY = ("GET", "/identity")
PROBE = ("GET", "/library/sections")
FILM = (
    "Date,Name,Year,Letterboxd URI,Rating\n2024-01-02,An Invented Film,2001,https://boxd.it/a,3\n"
)


def films() -> list[Film]:
    return [Film(10, "An Invented Film", 2001), Film(11, "Another Film", 2002)]


def assert_safe(result: subprocess.CompletedProcess[str], plex: FakePlex) -> None:
    output = result.stdout + result.stderr
    for secret in (ACCOUNT_TOKEN, SERVER_TOKEN, plex.url, plex.tv_url, "127.0.0.1", "192.0.2.1"):
        assert secret not in output
    assert "Traceback" not in output
    assert not any(ACCOUNT_TOKEN in request for request in plex.received)


@pytest.mark.parametrize(("owned", "access"), [(True, "owner"), (False, "shared")])
def test_check_shows_the_server_library_and_account(
    tmp_path: Path, owned: bool, access: str
) -> None:
    with fake_plex(*films()) as plex:
        plex.owned = owned
        result = run(tmp_path, "check", plex=plex)

        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines() == [
            f"server: {SERVER_NAME}",
            "library: Movies (2 films)",
            f"account: {ACCOUNT_NAME}",
            f"access: {access}",
        ]
        assert result.stderr == ""
        assert plex.requests[0] == IDENTITY
        # The owner needs no test of access without sign-in.
        assert (PROBE in plex.requests[:2]) is not owned
        assert {method for method, _ in plex.requests + plex.tv_requests} == {"GET"}
        assert list(tmp_path.iterdir()) == []
        assert_safe(result, plex)


def test_check_creates_no_database_in_the_default_place(tmp_path: Path) -> None:
    with fake_plex(*films()) as plex:
        result = run(tmp_path, "check", plex=plex, STARSPLICE_DB="")

        assert result.returncode == 0, result.stderr
        assert list(tmp_path.iterdir()) == []


def test_an_owner_may_use_a_server_that_allows_access_without_sign_in(tmp_path: Path) -> None:
    with fake_plex(*films()) as plex:
        plex.open_access = True
        result = run(tmp_path, "check", plex=plex)

        assert result.returncode == 0, result.stderr
        assert "access: owner" in result.stdout


def test_sync_names_the_account_once_and_never_sends_its_token(tmp_path: Path) -> None:
    with fake_plex(*films()) as plex:
        plex.owned = False
        (tmp_path / "ratings.csv").write_text(FILM, encoding="utf-8")
        assert (
            run(
                tmp_path, "import", "ratings.csv", "--exported-at", "2024-01-03T00:00:00Z"
            ).returncode
            == 0
        )

        for args in (["sync"], ["sync", "--apply"]):
            result = run(tmp_path, *args, plex=plex)
            assert result.returncode == 0, result.stderr
            assert result.stdout.count(ACCOUNT_NAME) == 1
            assert f"account: {ACCOUNT_NAME}\n" in result.stdout
            assert_safe(result, plex)
        assert len(plex.writes) == 1


Change = Callable[[FakePlex], object]


def nothing(plex: FakePlex) -> None:
    pass


def failure(
    name: str,
    message: str,
    change: Change = nothing,
    requests: list[tuple[str, str]] | None = None,
    **settings: str,
) -> object:
    return pytest.param(message, change, requests, settings, id=name)


def shared_and_open(plex: FakePlex) -> None:
    plex.owned = False
    plex.open_access = True


FAILURES = [
    failure(
        "server unreachable",
        "can't reach the Plex server",
        requests=[],
        PLEX_URL="http://127.0.0.1:1",
    ),
    failure("bad address", "can't reach the Plex server", requests=[], PLEX_URL="nonsense"),
    failure(
        "plex.tv unreachable",
        "can't reach plex.tv",
        requests=[IDENTITY],
        FAKE_PLEX_TV="http://127.0.0.1:1",
    ),
    failure(
        "rejected token",
        "plex.tv rejected PLEX_TOKEN",
        requests=[IDENTITY],
        PLEX_TOKEN="wrong-token",
    ),
    failure("server token", "account token", requests=[IDENTITY], PLEX_TOKEN=SERVER_TOKEN),
    failure(
        "unprintable token", "copy it again", requests=[IDENTITY], PLEX_TOKEN="wrong\u2019token"
    ),
    failure("no token", "set PLEX_TOKEN", requests=[], PLEX_TOKEN=""),
    failure(
        "no access to this server",
        "no access to this server",
        lambda plex: setattr(plex, "resource_id", "a-third-server"),
        requests=[IDENTITY],
    ),
    failure(
        "no access token",
        "no access token",
        lambda plex: setattr(plex, "access_token", ""),
        requests=[IDENTITY],
    ),
    failure(
        "shared account without sign-in",
        "without sign-in",
        shared_and_open,
        requests=[IDENTITY, PROBE],
    ),
    failure(
        "server refuses",
        "refused the request",
        lambda plex: setattr(plex, "refuse", 403),
    ),
    failure(
        "server rejects the access token",
        "rejected the access token",
        lambda plex: setattr(plex, "access_token", "stale-token"),
    ),
    failure("no such library", "no library named", PLEX_LIBRARY="Nothing"),
    failure("not films", "not a film library", PLEX_LIBRARY="Shows"),
    failure(
        "two libraries",
        "more than one library",
        lambda plex: plex.libraries.append(("movie", "movies ")),
    ),
]


@pytest.mark.parametrize("args", [["check"], ["sync", "--apply"]], ids=["check", "sync"])
@pytest.mark.parametrize(("message", "change", "requests", "settings"), FAILURES)
def test_each_failure_is_one_clear_line_and_writes_nothing(
    tmp_path: Path,
    args: list[str],
    message: str,
    change: Change,
    requests: list[tuple[str, str]] | None,
    settings: dict[str, str],
) -> None:
    with fake_plex(*films()) as plex:
        (tmp_path / "ratings.csv").write_text(FILM, encoding="utf-8")
        assert (
            run(
                tmp_path, "import", "ratings.csv", "--exported-at", "2024-01-03T00:00:00Z"
            ).returncode
            == 0
        )
        change(plex)
        result = run(tmp_path, *args, plex=plex, **settings)

        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith("starsplice: ")
        assert result.stderr.count("\n") == 1
        assert message in result.stderr
        assert "wrong" not in result.stderr
        assert plex.writes == []
        if requests is not None:
            assert plex.requests == requests
        assert_safe(result, plex)


@pytest.mark.parametrize("status", [200, 302, 403, 500])
def test_only_a_401_shows_that_the_server_requires_sign_in(tmp_path: Path, status: int) -> None:
    with fake_plex(*films()) as plex:
        plex.owned = False
        plex.open_access = True
        plex.refuse = None if status == 200 else status
        result = run(tmp_path, "check", plex=plex)

        assert result.returncode == 1
        assert "without sign-in" in result.stderr
        assert plex.requests == [IDENTITY, PROBE]


def test_an_answer_that_is_not_from_plex_is_refused(tmp_path: Path) -> None:
    with fake_plex() as plex:
        # plex.tv answers /identity with 401, as some other web server might.
        result = run(tmp_path, "check", plex=plex, PLEX_URL=plex.tv_url)

        assert result.returncode == 1
        assert "doesn't answer like a Plex server" in result.stderr
        assert_safe(result, plex)


def test_a_token_from_a_plexapi_config_file_is_never_used(tmp_path: Path) -> None:
    config = tmp_path / ".config" / "plexapi" / "config.ini"
    config.parent.mkdir(parents=True)
    config.write_text(f"[auth]\nserver_token = {SERVER_TOKEN}\n", encoding="utf-8")
    with fake_plex(*films()) as plex:
        plex.access_token = ""
        result = run(tmp_path, "check", plex=plex)

        assert result.returncode == 1
        assert plex.requests == [IDENTITY]


def test_the_tests_cannot_reach_the_internet(tmp_path: Path) -> None:
    code = "import socket; socket.getaddrinfo('example.invalid', 443)"
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=environment(tmp_path),
    )

    assert "tests may only reach localhost" in result.stderr
