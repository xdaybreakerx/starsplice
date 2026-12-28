"""The token from a file, and a database that can't be written, through the installed command."""

import os
import subprocess
from pathlib import Path

import pytest
from fake_plex import ACCOUNT_TOKEN, FakePlex, Film, environment, fake_plex, run

SECRET = "invented-secret-value"


def token_file(tmp_path: Path, content: bytes) -> str:
    path = tmp_path / "plex_token"
    path.write_bytes(content)
    return str(path)


def film() -> Film:
    return Film(10, "An Invented Film", 2001)


@pytest.mark.parametrize(
    "content",
    [
        ACCOUNT_TOKEN.encode(),
        f"  {ACCOUNT_TOKEN}\r\n\n".encode(),
        f"\ufeff{ACCOUNT_TOKEN}\n".encode(),
    ],
    ids=["plain", "space around", "byte order mark"],
)
@pytest.mark.parametrize("command", ["check", "sync"])
def test_the_token_can_come_from_a_file(tmp_path: Path, content: bytes, command: str) -> None:
    with fake_plex(film()) as plex:
        path = token_file(tmp_path, content)
        result = run(tmp_path, command, plex=plex, PLEX_TOKEN="", PLEX_TOKEN_FILE=path)

        assert result.returncode == 0, result.stderr
        assert ACCOUNT_TOKEN not in result.stdout + result.stderr


def serve_once(tmp_path: Path, plex: FakePlex, **settings: str) -> subprocess.CompletedProcess[str]:
    """Run a serve that is expected to stop by itself."""
    env = environment(tmp_path, plex) | settings
    return subprocess.run(
        ["starsplice", "serve"], capture_output=True, text=True, env=env, cwd=tmp_path, timeout=20
    )


BAD_FILES = [
    pytest.param(None, "can't read the file named by PLEX_TOKEN_FILE", id="missing"),
    pytest.param(b"", "the file named by PLEX_TOKEN_FILE is empty", id="empty"),
    pytest.param(b" \n\t\n", "the file named by PLEX_TOKEN_FILE is empty", id="blank"),
    pytest.param(
        (SECRET * 300).encode(), "the file named by PLEX_TOKEN_FILE is too large", id="oversized"
    ),
    pytest.param(f"{SECRET}\nsecond".encode(), "characters a token can't have", id="two lines"),
    pytest.param(SECRET.encode() + b"\xff", "characters a token can't have", id="not text"),
]


@pytest.mark.parametrize("command", ["check", "sync", "serve"])
@pytest.mark.parametrize(("content", "message"), BAD_FILES)
def test_a_bad_token_file_gives_one_line_without_its_contents(
    tmp_path: Path, command: str, content: bytes | None, message: str
) -> None:
    path = str(tmp_path / "missing") if content is None else token_file(tmp_path, content)
    with fake_plex(film()) as plex:
        settings = {"PLEX_TOKEN": "", "PLEX_TOKEN_FILE": path}
        if command == "serve":
            result = serve_once(tmp_path, plex, **settings)
        else:
            result = run(tmp_path, command, plex=plex, **settings)

        assert result.returncode == 1
        assert result.stdout == ""
        assert len(result.stderr.splitlines()) == 1
        assert message in result.stderr
        assert SECRET not in result.stderr
        assert path not in result.stderr
        assert plex.requests == plex.tv_requests == []


def test_an_unreadable_token_file_is_reported(tmp_path: Path) -> None:
    # A folder can't be read as a file, whoever runs the tests.
    result = run(
        tmp_path,
        "check",
        PLEX_URL="http://127.0.0.1:1",
        PLEX_TOKEN="",
        PLEX_TOKEN_FILE=str(tmp_path),
    )

    assert result.returncode == 1
    assert "can't read the file named by PLEX_TOKEN_FILE" in result.stderr


@pytest.mark.parametrize("command", ["check", "sync", "serve"])
def test_a_token_and_a_token_file_together_are_refused(tmp_path: Path, command: str) -> None:
    path = token_file(tmp_path, ACCOUNT_TOKEN.encode())
    with fake_plex(film()) as plex:
        if command == "serve":
            result = serve_once(tmp_path, plex, PLEX_TOKEN_FILE=path)
        else:
            result = run(tmp_path, command, plex=plex, PLEX_TOKEN_FILE=path)

        assert result.returncode == 1
        assert "set PLEX_TOKEN or PLEX_TOKEN_FILE, not both" in result.stderr
        assert ACCOUNT_TOKEN not in result.stderr
        assert plex.requests == plex.tv_requests == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
@pytest.mark.parametrize("locked", ["folder", "database"])
def test_serve_stops_if_the_database_cannot_be_written(tmp_path: Path, locked: str) -> None:
    state = tmp_path / "state"
    database = state / "starsplice.db"
    with fake_plex(film()) as plex:
        assert run(tmp_path, "sync", plex=plex).returncode == 0
        for lock in state.glob("*-lock"):
            lock.unlink()
        plex.requests.clear()
        target = state if locked == "folder" else database
        mode = target.stat().st_mode
        target.chmod(mode & ~0o222)
        try:
            result = serve_once(tmp_path, plex)
        finally:
            target.chmod(mode)

        assert result.returncode == 1
        assert len(result.stderr.splitlines()) == 1
        assert "check the folder's owner" in result.stderr
        assert plex.requests == []
