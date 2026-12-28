"""Runs the installed command with real PlexAPI and SQLite against a fake Plex server."""

import os
import subprocess
from pathlib import Path

import pytest
from fake_plex import TOKEN, FakePlex, Film, fake_plex

HEADER = "Date,Name,Year,Letterboxd URI,Rating\n"
ROW = "2024-01-02,An Invented Film,2001,https://boxd.it/test1,3.5\n"


def run(
    tmp_path: Path, *args: str, plex: FakePlex | None = None, **changes: str
) -> subprocess.CompletedProcess[str]:
    settings = {
        "PLEX_URL": plex.url if plex else "",
        "PLEX_TOKEN": TOKEN,
        "PLEX_LIBRARY": "Movies",
        "STARSPLICE_DB": str(tmp_path / "state" / "starsplice.db"),
    }
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)} | settings | changes
    return subprocess.run(["starsplice", *args], capture_output=True, text=True, env=env)


def import_csv(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "ratings.csv"
    path.write_text(text, encoding="utf-8")
    return run(tmp_path, "import", str(path))


def test_rating_reaches_plex_once_and_only_when_applied(tmp_path: Path) -> None:
    with fake_plex(Film(10, "An Invented Film", 2001), Film(11, "Another Film", 2001)) as plex:
        assert import_csv(tmp_path, HEADER + ROW).returncode == 0

        preview = run(tmp_path, "sync", plex=plex)
        assert preview.returncode == 0, preview.stderr
        assert "Preview" in preview.stdout
        assert "to write: 1" in preview.stdout
        assert plex.writes == []

        applied = run(tmp_path, "sync", "--apply", plex=plex)
        assert applied.returncode == 0, applied.stderr
        assert "written: 1" in applied.stdout
        assert [film.rating for film in plex.films] == [7.0, None]

        again = run(tmp_path, "sync", "--apply", plex=plex)
        assert again.returncode == 0, again.stderr
        assert "unchanged: 1" in again.stdout

        # The only write ever sent is one rating, so watched state was never touched.
        assert len(plex.writes) == 1
        assert plex.writes[0].startswith("/:/rate?key=10&")


@pytest.mark.parametrize(
    ("films", "outcome"),
    [
        ([Film(10, "An Invented Film", 2001, rating=4)], "conflicting: 1"),
        ([Film(10, "An Invented Film", 2002)], "missing: 1"),
        ([Film(10, "An Invented Film", 2001), Film(11, "an invented film", 2001)], "ambiguous: 1"),
    ],
)
def test_unsafe_matches_are_reported_and_not_written(
    tmp_path: Path, films: list[Film], outcome: str
) -> None:
    with fake_plex(*films) as plex:
        import_csv(tmp_path, HEADER + ROW)
        result = run(tmp_path, "sync", "--apply", plex=plex)

        assert result.returncode == 0, result.stderr
        assert outcome in result.stdout
        assert plex.writes == []


@pytest.mark.parametrize("rating", ["0", "5.5", "3.2", "", "nan", "good"])
def test_bad_rows_are_rejected_and_valid_rows_kept(tmp_path: Path, rating: str) -> None:
    bad = f"2024-01-02,Broken Film,2002,https://boxd.it/test2,{rating}\n"
    result = import_csv(tmp_path, HEADER + bad + ROW)

    assert result.returncode == 1
    assert "imported: 1" in result.stdout
    assert "line 2" in result.stderr


def test_a_file_that_is_not_a_ratings_export_is_refused(tmp_path: Path) -> None:
    result = import_csv(tmp_path, "Name,Rating\nAn Invented Film,3.5\n")

    assert result.returncode == 1
    assert "Letterboxd URI" in result.stderr


def test_a_write_that_plex_did_not_keep_is_a_failure(tmp_path: Path) -> None:
    with fake_plex(Film(10, "An Invented Film", 2001)) as plex:
        plex.ignore_writes = True
        import_csv(tmp_path, HEADER + ROW)
        result = run(tmp_path, "sync", "--apply", plex=plex)

        assert result.returncode == 1
        assert "failed: 1" in result.stdout
        assert "written: 0" in result.stdout


@pytest.mark.parametrize(
    "changes",
    [
        {"PLEX_TOKEN": "wrong-token"},
        {"PLEX_LIBRARY": "Nothing"},
        {"PLEX_LIBRARY": "Shows"},
        {"PLEX_URL": "http://127.0.0.1:1"},
        {"PLEX_TOKEN": ""},
    ],
)
def test_wrong_plex_settings_stop_without_writing(tmp_path: Path, changes: dict[str, str]) -> None:
    with fake_plex(Film(10, "An Invented Film", 2001)) as plex:
        import_csv(tmp_path, HEADER + ROW)
        result = run(tmp_path, "sync", "--apply", plex=plex, **changes)

        assert result.returncode == 1
        assert result.stderr.startswith("starsplice: ")
        assert "Traceback" not in result.stderr
        assert "wrong-token" not in result.stderr
        assert plex.writes == []
