"""The RSS feed, through the installed command against a fake Letterboxd and a fake Plex."""

import csv
import sqlite3
import subprocess
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from fake_plex import FakeLetterboxd, FakePlex, Film, fake_letterboxd, fake_plex, run

USER = "invented_viewer_7"
LINK = "https://boxd.it/test1"
OLD = "2024-03-01T00:00:00Z"
NEW = "2025-09-01T00:00:00Z"
TITLE = "Paper Harbour"


def item(
    number: int,
    stars: str | None = "3.5",
    *,
    tmdb: int | str | None = 5,
    title: str | None = TITLE,
    year: str = "2001",
    published: datetime | str = datetime(2025, 1, 1, tzinfo=UTC),
    guid: str | None = "",
    tag: str = "movieId",
) -> str:
    date = published if isinstance(published, str) else format_datetime(published)
    fields = {
        "title": f"{title}, {year}",
        "link": f"https://letterboxd.com/{USER}/film/invented/{number}/",
        "guid": f"letterboxd-watch-{number}" if guid == "" else guid,
        "pubDate": date,
        "letterboxd:watchedDate": "2025-01-01",
        "letterboxd:filmTitle": title,
        "letterboxd:filmYear": year,
        "letterboxd:memberRating": stars,
        f"tmdb:{tag}": tmdb,
    }
    body = "".join(
        f"<{name}>{escape(str(value))}</{name}>"
        for name, value in fields.items()
        if value is not None
    )
    return f"<item>{body}<description><![CDATA[<p>Invented.</p>]]></description></item>"


LIST = (
    "<item><title>An invented list</title><guid>letterboxd-list-9</guid>"
    "<pubDate>Wed, 01 Jan 2025 00:00:00 +0000</pubDate></item>"
)


def feed(*items: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<rss version="2.0" xmlns:letterboxd="https://letterboxd.com"'
        ' xmlns:tmdb="https://themoviedb.org">'
        f"<channel><title>Letterboxd - Invented</title>{''.join(items)}</channel></rss>"
    )


def at(year: int) -> datetime:
    return datetime(year, 1, 1, tzinfo=UTC)


def load(tmp_path: Path, exported: str, *ratings: tuple[str, str]) -> None:
    """Import invented ratings of films from 2001, with links numbered from 1."""
    with (tmp_path / "ratings.csv").open("w", encoding="utf-8", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["Date", "Name", "Year", "Letterboxd URI", "Rating"])
        for number, (title, stars) in enumerate(ratings, start=1):
            rows.writerow(["2024-01-02", title, 2001, f"https://boxd.it/test{number}", stars])
    result = run(tmp_path, "import", "ratings.csv", "--exported-at", exported)
    assert result.returncode == 0, result.stderr


def poll(
    tmp_path: Path, plex: FakePlex, letterboxd: FakeLetterboxd, *args: str, **changes: str
) -> subprocess.CompletedProcess[str]:
    settings = {"LETTERBOXD_USERNAME": USER, "FAKE_LETTERBOXD": letterboxd.url} | changes
    return run(tmp_path, "sync", *args, plex=plex, **settings)


def summary(result: subprocess.CompletedProcess[str]) -> dict[str, int]:
    pairs = (line.split(": ") for line in result.stdout.splitlines() if ": " in line)
    return {name: int(value) for name, value in pairs if value.isdigit() and int(value)}


def report(tmp_path: Path) -> list[dict[str, str]]:
    with (tmp_path / "report.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def scores(plex: FakePlex) -> dict[int, float]:
    return {film.key: film.rating for film in plex.films if film.rating is not None}


def harbour(key: int = 10, title: str = TITLE, tmdb_id: int = 5) -> Film:
    return Film(key, title, 2001, tmdb_id=tmdb_id)


def test_a_diary_rating_reaches_plex_without_a_csv(tmp_path: Path) -> None:
    with fake_plex(harbour(title="Le Port")) as plex, fake_letterboxd(feed(item(1))) as box:
        preview = poll(tmp_path, plex, box)
        assert preview.returncode == 0, preview.stderr
        assert summary(preview) == {"to write": 1, "new or changed feed ratings": 1}
        assert plex.writes == []

        applied = poll(tmp_path, plex, box, "--apply", "--report", "report.csv")
        assert applied.returncode == 0, applied.stderr
        assert summary(applied) == {"written": 1}
        assert "new or changed feed ratings: 0\n" in applied.stdout
        assert scores(plex) == {10: 7.0}
        [row] = report(tmp_path)
        assert (row["source"], row["letterboxd_link"], row["title"]) == ("feed", "", TITLE)

        assert box.requests == [("GET", f"/{USER}/rss/")] * 2
        assert box.agents == ["starsplice/0.1.0"] * 2
        output = preview.stdout + preview.stderr + applied.stdout + applied.stderr
        assert USER not in output and TITLE not in output


def test_the_feed_id_has_no_fallback_to_the_title(tmp_path: Path) -> None:
    load(tmp_path, NEW, (TITLE, "4"))
    with fake_plex(harbour(tmdb_id=6)) as plex, fake_letterboxd(feed(item(1))) as box:
        result = poll(tmp_path, plex, box, "--apply")

        assert result.returncode == 0, result.stderr
        assert summary(result) == {"missing": 1, "new or changed feed ratings": 1}
        assert plex.writes == []


def test_lists_unrated_viewings_and_entries_without_a_film_id_store_nothing(
    tmp_path: Path,
) -> None:
    body = feed(item(1, None), item(2, tmdb=None), item(3, tag="tvId"), LIST)
    with fake_plex(harbour()) as plex, fake_letterboxd(body) as box:
        result = poll(tmp_path, plex, box, "--apply")

        assert result.returncode == 0, result.stderr
        assert result.stderr == ""
        assert summary(result) == {}
        assert plex.writes == []


def test_a_review_with_another_kind_of_guid_is_a_viewing(tmp_path: Path) -> None:
    with (
        fake_plex(harbour()) as plex,
        fake_letterboxd(feed(item(1, guid="letterboxd-review-1"))) as box,
    ):
        assert summary(poll(tmp_path, plex, box, "--apply"))["written"] == 1


@pytest.mark.parametrize("first", [2023, 2025])
def test_a_rewatch_with_the_newest_publication_wins(tmp_path: Path, first: int) -> None:
    other = 2024
    newest = "4.5" if first > other else "1"
    body = feed(item(1, "4.5", published=at(first)), item(2, "1", published=at(other)))
    with fake_plex(harbour()) as plex, fake_letterboxd(body) as box:
        assert poll(tmp_path, plex, box, "--apply").returncode == 0
        assert scores(plex) == {10: float(newest) * 2}


def test_newest_viewings_that_differ_write_nothing(tmp_path: Path) -> None:
    body = feed(item(1, "4"), item(2, "2"))
    with fake_plex(harbour()) as plex, fake_letterboxd(body) as box:
        result = poll(tmp_path, plex, box, "--apply")

        assert summary(result)["ambiguous"] == 1
        assert plex.writes == []


@pytest.mark.parametrize(
    ("exported", "source", "expected"), [(OLD, "feed", 7.0), (NEW, "csv", 4.0)]
)
def test_the_later_of_the_export_and_the_entry_wins(
    tmp_path: Path, exported: str, source: str, expected: float
) -> None:
    load(tmp_path, exported, (TITLE, "2"))
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1))) as box:
        result = poll(tmp_path, plex, box, "--apply", "--report", "report.csv")

        assert summary(result) == {"written": 1, "new or changed feed ratings": 1}
        assert scores(plex) == {10: expected}
        [row] = report(tmp_path)
        assert (row["source"], row["letterboxd_link"]) == (source, LINK)


def test_an_older_csv_imported_last_changes_nothing(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1))) as box:
        assert poll(tmp_path, plex, box).returncode == 0
        load(tmp_path, NEW, (TITLE, "2"))
        load(tmp_path, OLD, (TITLE, "5"))
        assert poll(tmp_path, plex, box, "--apply").returncode == 0
        assert scores(plex) == {10: 4.0}


def test_an_older_export_never_replaces_a_newer_csv_rating(tmp_path: Path) -> None:
    load(tmp_path, NEW, (TITLE, "2"), ("Tin Crown", "1"))
    load(tmp_path, OLD, (TITLE, "5"))
    # Absent from a newer export, a film keeps its rating.
    load(tmp_path, "2025-10-01-00-00-utc", (TITLE, "3"))
    with fake_plex(harbour(), Film(11, "Tin Crown", 2001)) as plex:
        assert run(tmp_path, "sync", "--apply", plex=plex).returncode == 0
        assert scores(plex) == {10: 6.0, 11: 2.0}


def test_an_edit_counts_from_when_it_was_first_seen(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1, "3"))) as box:
        assert poll(tmp_path, plex, box).returncode == 0
        load(tmp_path, NEW, (TITLE, "2"))
        box.body = feed(item(1, "4.5"))
        result = poll(tmp_path, plex, box, "--apply")

        assert summary(result) == {"written": 1, "new or changed feed ratings": 1}
        assert scores(plex) == {10: 9.0}


def test_an_entry_that_gains_a_rating_counts_from_then(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1, None))) as box:
        assert poll(tmp_path, plex, box).returncode == 0
        load(tmp_path, NEW, (TITLE, "2"))
        box.body = feed(item(1, "4.5"))
        assert poll(tmp_path, plex, box, "--apply").returncode == 0
        assert scores(plex) == {10: 9.0}


def test_a_publication_in_the_future_counts_from_when_it_was_seen(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1, published=at(2999)))) as box:
        assert poll(tmp_path, plex, box).returncode == 0
        box.body = feed(item(2, "5", published=at(2998)))
        assert poll(tmp_path, plex, box, "--apply").returncode == 0
    connection = sqlite3.connect(tmp_path / "state" / "starsplice.db")
    times = [row[0] for row in connection.execute("SELECT time FROM feed_viewings")]
    connection.close()
    assert all(time <= datetime.now(UTC).timestamp() for time in times)


@pytest.mark.parametrize("body", [feed(), feed(LIST), feed(item(1, None)), feed(item(2))])
def test_ratings_that_leave_the_feed_are_kept(tmp_path: Path, body: str) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1))) as box:
        assert poll(tmp_path, plex, box).returncode == 0
        box.body = body
        result = poll(tmp_path, plex, box, "--apply")

        assert result.returncode == 0, result.stderr
        assert summary(result)["written"] == 1
        assert scores(plex) == {10: 7.0}


def test_polling_the_same_feed_twice_adds_nothing(tmp_path: Path) -> None:
    body = feed(item(1), item(2, None, tmdb=6), LIST)
    database = tmp_path / "state" / "starsplice.db"
    with fake_plex() as plex, fake_letterboxd(body) as box:
        dumps = []
        for _ in range(2):
            result = poll(tmp_path, plex, box)
            assert result.stderr == ""
            connection = sqlite3.connect(database)
            # The times and counts of runs differ, as they should.
            lines = connection.iterdump()
            dumps.append([line for line in lines if not line.startswith('INSERT INTO "runs"')])
            connection.close()
        assert dumps[0] == dumps[1]
        assert "new or changed feed ratings: 0\n" in result.stdout


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"status": 404}, "check LETTERBOXD_USERNAME"),
        ({"status": 403}, "refused"),
        ({"status": 429}, "refused"),
        ({"status": 500}, "unexpected answer"),
        ({"status": 302, "body": "https://letterboxd.com/elsewhere/"}, "unexpected answer"),
        ({"delay": 1.0}, "can't reach Letterboxd"),
        ({"body": "<rss><channel><item>"}, "can't read"),
        ({"body": "<html><body>Sorry</body></html>"}, "can't read"),
        ({"body": "<!DOCTYPE rss><rss><channel/></rss>"}, "can't read"),
        ({"body": feed("<!--" + "x" * 3_000_000 + "-->")}, "too large"),
    ],
    ids=[
        "unknown",
        "refused",
        "limited",
        "error",
        "redirect",
        "timeout",
        "malformed",
        "not a feed",
        "doctype",
        "too large",
    ],
)
def test_a_failed_poll_keeps_what_is_stored(
    tmp_path: Path, change: dict[str, object], message: str
) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1))) as box:
        assert poll(tmp_path, plex, box).returncode == 0
        for name, value in change.items():
            setattr(box, name, value)
        asked = len(box.requests)
        result = poll(tmp_path, plex, box, "--apply", FAKE_TIMEOUT="0.2")

        assert result.returncode == 1
        assert result.stderr.startswith("starsplice: ")
        assert result.stderr.count("\n") == 1
        assert message in result.stderr
        for secret in (USER, TITLE, "http", "127.0.0.1", "Traceback"):
            assert secret not in result.stderr
        assert len(box.requests) == asked + 1
        assert summary(result) == {"written": 1}
        assert "feed ratings" not in result.stdout
        assert scores(plex) == {10: 7.0}


def test_a_network_failure_is_one_line(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd() as box:
        result = poll(tmp_path, plex, box, FAKE_LETTERBOXD="http://127.0.0.1:1")

        assert result.returncode == 1
        assert result.stderr.startswith("starsplice: can't reach Letterboxd")
        assert result.stderr.count("\n") == 1
        assert USER not in result.stderr


@pytest.mark.parametrize("name", ["../x", "a b", "a/rss", "user@example.com", "é", "a?b"])
def test_a_username_with_other_characters_is_never_requested(tmp_path: Path, name: str) -> None:
    with fake_plex() as plex, fake_letterboxd(feed()) as box:
        result = poll(tmp_path, plex, box, LETTERBOXD_USERNAME=name)

        assert result.returncode == 1
        assert "LETTERBOXD_USERNAME" in result.stderr
        assert name not in result.stderr
        assert box.requests == []


def test_without_a_username_the_feed_is_not_read(tmp_path: Path) -> None:
    load(tmp_path, OLD, (TITLE, "2"))
    with fake_plex(harbour()) as plex, fake_letterboxd(feed(item(1))) as box:
        result = poll(tmp_path, plex, box, LETTERBOXD_USERNAME="")

        assert result.returncode == 0, result.stderr
        assert "feed" not in result.stdout
        assert box.requests == []


def test_malformed_entries_are_skipped_and_counted(tmp_path: Path) -> None:
    body = feed(
        item(1),
        item(2, "6"),
        item(3, year="soon"),
        item(4, tmdb="five"),
        item(5, published="today"),
        item(6, published="Wed, 01 Jan 2025 00:00:00"),
        item(7, guid=None),
        item(8, title=None),
        item(9, tmdb="9" * 30),
        item(10, published="Wed, 01 Jan 99999999999999999999 00:00:00 +0000"),
    )
    with fake_plex(harbour()) as plex, fake_letterboxd(body) as box:
        result = poll(tmp_path, plex, box, "--apply")

        assert result.returncode == 0, result.stderr
        assert "skipped 9 feed entries" in result.stderr
        assert result.stderr.count("\n") == 1
        assert scores(plex) == {10: 7.0}


def test_a_poll_with_no_shared_viewing_warns_of_a_gap(tmp_path: Path) -> None:
    with fake_plex() as plex, fake_letterboxd(feed(item(1, None), item(2))) as box:
        assert poll(tmp_path, plex, box).stderr == ""
        box.body = feed(item(3), item(1, None))
        assert poll(tmp_path, plex, box).stderr == ""
        box.body = feed(item(4), item(2))
        warned = poll(tmp_path, plex, box)

        assert warned.returncode == 0
        assert "may have been missed" in warned.stderr
        assert "new CSV" in warned.stderr
        assert warned.stderr.count("\n") == 1


def test_a_mapping_beats_the_feed_id(tmp_path: Path) -> None:
    load(tmp_path, OLD, (TITLE, "2"))
    with (
        fake_plex(harbour(), harbour(11, "Le Port", tmdb_id=8)) as plex,
        fake_letterboxd(feed(item(1))) as box,
    ):
        assert run(tmp_path, "map", LINK, "8").returncode == 0
        result = poll(tmp_path, plex, box, "--apply")

        assert summary(result) == {"written": 1, "new or changed feed ratings": 1}
        assert scores(plex) == {11: 7.0}


@pytest.mark.parametrize("apply", [[], ["--apply"]], ids=["preview", "apply"])
def test_unjoined_ratings_that_agree_count_once(tmp_path: Path, apply: list[str]) -> None:
    load(tmp_path, OLD, (TITLE, "3.5"))
    body = feed(item(1, title="Paper Harbor"))
    with fake_plex(harbour()) as plex, fake_letterboxd(body) as box:
        result = poll(tmp_path, plex, box, "--report", "report.csv", *apply)

        outcome = "written" if apply else "to write"
        assert summary(result) == {outcome: 1, "new or changed feed ratings": 1}
        assert [row["source"] for row in report(tmp_path)] == ["feed"]
        assert len(plex.writes) == len(apply)


def test_unjoined_ratings_that_differ_are_ambiguous_until_mapped(tmp_path: Path) -> None:
    load(tmp_path, OLD, (TITLE, "2"))
    body = feed(item(1, title="Paper Harbor"))
    with fake_plex(harbour()) as plex, fake_letterboxd(body) as box:
        result = poll(tmp_path, plex, box, "--apply")
        assert summary(result) == {"ambiguous": 2, "new or changed feed ratings": 1}
        assert plex.writes == []

        assert run(tmp_path, "map", LINK, "5").returncode == 0
        assert summary(poll(tmp_path, plex, box, "--apply")) == {"written": 1}
        assert scores(plex) == {10: 7.0}


def test_a_database_from_the_current_version_keeps_working(tmp_path: Path) -> None:
    database = tmp_path / "state" / "starsplice.db"
    database.parent.mkdir()
    connection = sqlite3.connect(database)
    with connection:
        connection.execute(
            "CREATE TABLE ratings (uri TEXT PRIMARY KEY, title TEXT NOT NULL,"
            " year INTEGER NOT NULL, score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10)) STRICT"
        )
        connection.execute(
            "CREATE TABLE overrides (uri TEXT PRIMARY KEY,"
            " tmdb_id INTEGER NOT NULL CHECK (tmdb_id > 0)) STRICT"
        )
        connection.execute("INSERT INTO ratings VALUES (?, ?, 2001, 2)", [LINK, TITLE])
    connection.close()
    body = feed(item(1, published=at(2000)))
    with fake_plex(harbour()) as plex, fake_letterboxd(body) as box:
        # A CSV rating with no export time is older than anything.
        assert poll(tmp_path, plex, box, "--apply").returncode == 0
        assert scores(plex) == {10: 7.0}
    load(tmp_path, OLD, (TITLE, "5"))
    # Plex still has what the run above wrote, so the newer rating may replace it.
    with fake_plex(Film(10, TITLE, 2001, rating=7, tmdb_id=5)) as plex:
        assert run(tmp_path, "sync", "--apply", plex=plex).returncode == 0
        assert scores(plex) == {10: 10.0}


def test_a_report_from_the_current_version_is_replaced(tmp_path: Path) -> None:
    earlier = (
        "outcome,reason,letterboxd_link,title,year,score,plex_title,plex_year,edition,tmdb_id,"
        "plex_rating\n"
    )
    (tmp_path / "report.csv").write_text(earlier, encoding="utf-8")
    load(tmp_path, OLD, (TITLE, "2"))
    with fake_plex(harbour()) as plex:
        result = run(tmp_path, "sync", "--report", "report.csv", plex=plex)

        assert result.returncode == 0, result.stderr
        assert [row["source"] for row in report(tmp_path)] == ["csv"]


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--exported-at", "2025-01-01T10:00:00"],
        ["--exported-at", "2999-01-01T00:00:00Z"],
        ["--exported-at", "soon"],
    ],
    ids=["missing", "no timezone", "future", "not a time"],
)
def test_import_needs_a_usable_export_time(tmp_path: Path, args: list[str]) -> None:
    text = f"Date,Name,Year,Letterboxd URI,Rating\n2024-01-02,{TITLE},2001,{LINK},3\n"
    (tmp_path / "ratings.csv").write_text(text, encoding="utf-8")
    result = run(tmp_path, "import", "ratings.csv", *args)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("starsplice: ")
    assert "--exported-at" in result.stderr
    assert "zip" in result.stderr
    assert result.stderr.count("\n") == 1
    assert not (tmp_path / "state").exists()
