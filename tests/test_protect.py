"""Which Plex ratings Starsplice may change, through the installed command against the fakes."""

import csv
import signal
import sqlite3
import subprocess
import threading
from contextlib import closing
from pathlib import Path

import pytest
from fake_plex import FakeLetterboxd, FakePlex, Film, environment, fake_letterboxd, fake_plex, run

TITLE = "Paper Harbour"
LINK = "https://boxd.it/test1"
USER = "Invented_Viewer_7"
REPLACING = "replacing a differing or cleared Plex rating"
WINS = {"CONFLICT_POLICY": "letterboxd_wins"}

Row = tuple[int, int | None, float | None, int, int]


def load(tmp_path: Path, stars: str, day: int = 1, *titles: str) -> None:
    """Import a rating of each film, as exported on a later day than any earlier one."""
    with (tmp_path / "ratings.csv").open("w", encoding="utf-8", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["Date", "Name", "Year", "Letterboxd URI", "Rating"])
        for number, title in enumerate(titles or (TITLE,), start=1):
            rows.writerow(["2024-01-02", title, 2001, f"https://boxd.it/test{number}", stars])
    exported = f"2024-02-{day:02}T00:00:00Z"
    result = run(tmp_path, "import", "ratings.csv", "--exported-at", exported)
    assert result.returncode == 0, result.stderr


def sync(
    tmp_path: Path, plex: FakePlex, *args: str, **changes: str
) -> subprocess.CompletedProcess[str]:
    result = run(tmp_path, "sync", "--report", "report.csv", *args, plex=plex, **changes)
    assert result.returncode == 0, result.stderr
    return result


def summary(result: subprocess.CompletedProcess[str]) -> dict[str, int]:
    pairs = (line.split(": ") for line in result.stdout.splitlines() if ": " in line)
    return {name: int(value) for name, value in pairs if value.isdigit() and int(value)}


def reason(tmp_path: Path) -> str:
    """Return the one reason every row of the report gives."""
    with (tmp_path / "report.csv").open(encoding="utf-8", newline="") as file:
        [found] = {row["reason"] for row in csv.DictReader(file)}
    return found


def database(tmp_path: Path) -> Path:
    return tmp_path / "state" / "starsplice.db"


def record(tmp_path: Path) -> list[Row]:
    """Item key, TMDB ID, value before, score written and whether it was verified."""
    with closing(sqlite3.connect(database(tmp_path))) as connection:
        return list(
            connection.execute(
                "SELECT item_key, tmdb_id, before, score, verified FROM writes ORDER BY item_key"
            )
        )


def binding(tmp_path: Path) -> dict[str, str]:
    with closing(sqlite3.connect(database(tmp_path))) as connection:
        return dict(connection.execute("SELECT name, value FROM binding"))


def dump(tmp_path: Path) -> list[str]:
    """Everything stored but the times and counts of runs."""
    with closing(sqlite3.connect(database(tmp_path))) as connection:
        return [line for line in connection.iterdump() if not line.startswith('INSERT INTO "runs"')]


def harbour(key: int = 10, rating: float | None = None, tmdb_id: int | None = 5) -> Film:
    return Film(key, TITLE, 2001, rating=rating, tmdb_id=tmdb_id)


def written_once(tmp_path: Path, plex: FakePlex) -> None:
    """Rate every copy 7 from a first export, then forget the requests."""
    load(tmp_path, "3.5")
    assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
    plex.requests.clear()


def traffic(plex: FakePlex) -> list[str]:
    """Writes, and reads of one film, in the order Plex got them."""
    return [
        "write" if method == "PUT" else "read"
        for method, path in plex.requests
        if method == "PUT" or "/library/metadata/" in path
    ]


@pytest.mark.parametrize("tmdb_id", [5, None], ids=["with a TMDB ID", "without"])
def test_a_rating_starsplice_wrote_is_updated(tmp_path: Path, tmdb_id: int | None) -> None:
    with fake_plex(harbour(tmdb_id=tmdb_id)) as plex:
        written_once(tmp_path, plex)
        assert record(tmp_path) == [(10, tmdb_id, None, 7, 1)]
        load(tmp_path, "4", 2)

        preview = sync(tmp_path, plex)
        assert summary(preview) == {"to write": 1}
        assert f"{REPLACING}: 0\n" in preview.stdout
        assert plex.writes == []

        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert plex.film(10).rating == 8
        assert record(tmp_path) == [(10, tmdb_id, 7, 8, 1)]


@pytest.mark.parametrize("stars", ["3.5", "4"], ids=["same rating", "new rating"])
@pytest.mark.parametrize(
    ("edited", "said"), [(4.0, "changed in Plex"), (None, "cleared in Plex")], ids=["edit", "clear"]
)
def test_a_rating_changed_or_cleared_in_plex_is_kept(
    tmp_path: Path, stars: str, edited: float | None, said: str
) -> None:
    with fake_plex(harbour()) as plex:
        written_once(tmp_path, plex)
        plex.film(10).rating = edited
        load(tmp_path, stars, 2)

        for args in ([], ["--apply"]):
            result = sync(tmp_path, plex, *args)
            assert summary(result) == {"conflicting": 1}
            assert said in reason(tmp_path)
            assert "never" not in reason(tmp_path)
        assert plex.writes == []
        assert plex.film(10).rating == edited
        assert record(tmp_path) == [(10, 5, None, 7, 1)]


def test_an_equal_rating_is_never_taken_as_starsplices_own(tmp_path: Path) -> None:
    with fake_plex(harbour(rating=7)) as plex:
        load(tmp_path, "3.5")
        assert summary(sync(tmp_path, plex, "--apply")) == {"unchanged": 1}
        assert record(tmp_path) == []

        load(tmp_path, "4", 2)
        assert summary(sync(tmp_path, plex, "--apply")) == {"conflicting": 1}
        assert "never Starsplice's" in reason(tmp_path)
        assert plex.writes == []


def test_one_edited_copy_stops_both(tmp_path: Path) -> None:
    with fake_plex(harbour(10), harbour(11)) as plex:
        written_once(tmp_path, plex)
        plex.film(11).rating = 2
        load(tmp_path, "4", 2)

        assert summary(sync(tmp_path, plex, "--apply")) == {"conflicting": 1}
        assert "changed in Plex" in reason(tmp_path)
        assert plex.writes == []

        preview = sync(tmp_path, plex, **WINS)
        assert summary(preview) == {"to write": 1, REPLACING: 1}
        applied = sync(tmp_path, plex, "--apply", **WINS)
        assert summary(applied) == {"written": 1, REPLACING: 1}
        assert [film.rating for film in plex.films] == [8, 8]
        assert record(tmp_path) == [(10, 5, 7, 8, 1), (11, 5, 2, 8, 1)]


def test_a_film_added_later_gets_its_rating(tmp_path: Path) -> None:
    with fake_plex() as plex:
        load(tmp_path, "3.5")
        assert summary(sync(tmp_path, plex, "--apply")) == {"missing": 1}
        plex.films.append(harbour())
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert plex.film(10).rating == 7


@pytest.mark.parametrize(("first", "then"), [(5, 6), (None, 6), (5, None)])
def test_a_row_does_not_apply_to_an_item_matched_to_another_film(
    tmp_path: Path, first: int | None, then: int | None
) -> None:
    with fake_plex(harbour(tmdb_id=first)) as plex:
        written_once(tmp_path, plex)
        plex.films = [Film(10, "Tin Crown", 2001, rating=7, tmdb_id=then)]
        load(tmp_path, "2", 2, "Tin Crown")

        result = sync(tmp_path, plex, "--apply")

        assert summary(result) == {"conflicting": 1}
        assert "never Starsplice's" in reason(tmp_path)
        assert plex.writes == []


@pytest.mark.parametrize(
    ("current", "said"),
    [(4.0, "changed in Plex"), (None, "cleared in Plex")],
    ids=["edit", "clear"],
)
def test_letterboxd_wins_replaces_and_counts_first(
    tmp_path: Path, current: float | None, said: str
) -> None:
    with fake_plex(harbour()) as plex:
        written_once(tmp_path, plex)
        plex.film(10).rating = current

        preview = sync(tmp_path, plex, **WINS)
        assert summary(preview) == {"to write": 1, REPLACING: 1}
        assert said in reason(tmp_path)
        assert plex.writes == []

        applied = sync(tmp_path, plex, "--apply", **WINS)
        assert summary(applied) == {"written": 1, REPLACING: 1}
        assert said in reason(tmp_path)
        assert plex.film(10).rating == 7
        assert record(tmp_path) == [(10, 5, current, 7, 1)]


def test_letterboxd_wins_over_a_rating_that_was_never_ours(tmp_path: Path) -> None:
    with fake_plex(harbour(rating=4)) as plex:
        load(tmp_path, "3.5")
        assert summary(sync(tmp_path, plex, **WINS)) == {"to write": 1, REPLACING: 1}
        assert "never Starsplice's" in reason(tmp_path)
        assert summary(sync(tmp_path, plex, "--apply", **WINS)) == {"written": 1, REPLACING: 1}
        assert plex.film(10).rating == 7


def test_letterboxd_wins_leaves_missing_and_ambiguous_films(tmp_path: Path) -> None:
    with fake_plex(harbour(10, 4, 5), harbour(11, 4, 6)) as plex:
        load(tmp_path, "3.5", 1, TITLE, "Tin Crown")
        result = sync(tmp_path, plex, "--apply", **WINS)

        assert summary(result) == {"ambiguous": 1, "missing": 1}
        assert plex.writes == []


@pytest.mark.parametrize("value", ["", "preserve"])
def test_preserve_is_the_default(tmp_path: Path, value: str) -> None:
    with fake_plex(harbour(rating=4)) as plex:
        load(tmp_path, "3.5")
        result = sync(tmp_path, plex, "--apply", CONFLICT_POLICY=value)

        assert summary(result) == {"conflicting": 1}
        assert f"{REPLACING}: 0\n" in result.stdout
        assert plex.writes == []


@pytest.mark.parametrize("value", ["overwrite", "Letterboxd_Wins", "letterboxd-wins"])
@pytest.mark.parametrize("apply", [[], ["--apply"]], ids=["preview", "apply"])
def test_an_unknown_policy_stops_before_any_request(
    tmp_path: Path, value: str, apply: list[str]
) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd() as box:
        result = run(
            tmp_path,
            "sync",
            *apply,
            plex=plex,
            CONFLICT_POLICY=value,
            LETTERBOXD_USERNAME=USER,
            FAKE_LETTERBOXD=box.url,
        )

        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith("starsplice: CONFLICT_POLICY")
        assert result.stderr.count("\n") == 1
        assert plex.requests == plex.tv_requests == box.requests == []


def test_a_write_whose_answer_was_lost_is_read_before_any_retry(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        plex.lost = [True]

        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        # Read before writing, the write, then the read that shows it arrived.
        assert traffic(plex)[:3] == ["read", "write", "read"]
        assert len(plex.writes) == 1
        assert record(tmp_path) == [(10, 5, None, 7, 1)]


def test_a_write_that_never_arrived_is_tried_once_more(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        plex.lost = [False]

        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert traffic(plex) == ["read", "write", "read", "write", "read"]
        assert plex.film(10).rating == 7
        assert record(tmp_path) == [(10, 5, None, 7, 1)]


def test_a_write_that_times_out_is_read_before_any_retry(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        plex.lost = [True]
        answer = threading.Event()

        def hold_the_answer() -> None:
            answer.wait(3)

        plex.on_lost = hold_the_answer

        result = sync(tmp_path, plex, "--apply", PLEXAPI_PLEXAPI_TIMEOUT="1")
        answer.set()

        assert summary(result) == {"written": 1}
        assert traffic(plex)[:3] == ["read", "write", "read"]
        assert len(plex.writes) == 1


def test_a_lost_write_over_an_edit_is_a_conflict(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        plex.lost = [False]
        plex.on_lost = lambda: setattr(plex.film(10), "rating", 2.0)

        result = sync(tmp_path, plex, "--apply", **WINS)

        assert summary(result) == {"conflicting": 1}
        assert "changed in Plex" in reason(tmp_path)
        assert len(plex.writes) == 1
        assert record(tmp_path) == [(10, 5, None, 7, 0)]


def test_a_rating_cleared_while_a_write_is_lost_stays_cleared(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        written_once(tmp_path, plex)
        load(tmp_path, "4", 2)
        plex.lost = [False]
        plex.on_lost = lambda: setattr(plex.film(10), "rating", None)

        assert summary(sync(tmp_path, plex, "--apply")) == {"conflicting": 1}
        assert "cleared in Plex" in reason(tmp_path)
        assert len(plex.writes) == 1
        assert plex.film(10).rating is None


def test_a_lost_write_that_cannot_be_read_back_is_left_for_the_next_run(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        plex.lost = [True]
        plex.on_lost = lambda: setattr(plex, "refuse", 403)

        failed = run(tmp_path, "sync", "--apply", plex=plex)
        assert failed.returncode == 1
        assert summary(failed) == {"failed": 1}
        assert len(plex.writes) == 1
        assert record(tmp_path) == [(10, 5, None, 7, 0)]

        plex.refuse = None
        assert summary(sync(tmp_path, plex, "--apply")) == {"unchanged": 1}
        assert len(plex.writes) == 1
        assert record(tmp_path) == [(10, 5, None, 7, 1)]


@pytest.mark.parametrize("second", ["no answer", "error status"])
def test_a_second_write_that_fails_is_left_for_the_next_run(tmp_path: Path, second: str) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        if second == "no answer":
            plex.lost = [False, False]
        else:
            plex.lost = [False]
            plex.on_lost = lambda: plex.failing_writes.add(10)

        failed = run(tmp_path, "sync", "--apply", plex=plex)
        assert failed.returncode == 1
        assert summary(failed) == {"failed": 1}
        assert len(plex.writes) == 2
        assert record(tmp_path) == [(10, 5, None, 7, 0)]

        plex.failing_writes = set()
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert record(tmp_path) == [(10, 5, None, 7, 1)]


def test_an_error_status_is_not_retried(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        written_once(tmp_path, plex)
        load(tmp_path, "4", 2)
        plex.failing_writes = {10}

        failed = run(tmp_path, "sync", "--apply", plex=plex)
        assert failed.returncode == 1
        assert len(plex.writes) == 1
        assert record(tmp_path) == [(10, 5, 7, 8, 0)]

        # Plex still has the value from before, so the write never arrived.
        plex.failing_writes = set()
        result = sync(tmp_path, plex, "--apply")
        assert summary(result) == {"written": 1}
        assert plex.film(10).rating == 8


@pytest.mark.parametrize("current", [4.0, None], ids=["a rating", "cleared"])
def test_preserve_protects_a_rating_that_a_failed_replacement_left(
    tmp_path: Path, current: float | None
) -> None:
    with fake_plex(harbour()) as plex:
        written_once(tmp_path, plex)
        plex.film(10).rating = current
        load(tmp_path, "4", 2)
        plex.failing_writes = {10}
        assert run(tmp_path, "sync", "--apply", plex=plex, **WINS).returncode == 1
        plex.failing_writes = set()
        plex.requests.clear()

        assert summary(sync(tmp_path, plex, "--apply")) == {"conflicting": 1}
        assert plex.writes == []
        assert plex.film(10).rating == current

        assert summary(sync(tmp_path, plex, **WINS)) == {"to write": 1, REPLACING: 1}
        applied = sync(tmp_path, plex, "--apply", **WINS)
        assert summary(applied) == {"written": 1, REPLACING: 1}
        assert plex.film(10).rating == 8


@pytest.mark.parametrize("changed", [False, True], ids=["same rating", "rating changed since"])
def test_a_process_killed_after_the_write_needs_no_repair(tmp_path: Path, changed: bool) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        stored, dead = threading.Event(), threading.Event()

        def wait_to_be_killed() -> None:
            stored.set()
            dead.wait(30)

        plex.lost = [True]
        plex.on_lost = wait_to_be_killed
        process = subprocess.Popen(
            ["starsplice", "sync", "--apply"],
            env=environment(tmp_path, plex),
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            assert stored.wait(30)
        finally:
            process.kill()
            process.communicate()
            dead.set()
        assert process.returncode == -signal.SIGKILL
        assert plex.film(10).rating == 7
        assert record(tmp_path) == [(10, 5, None, 7, 0)]

        if not changed:
            assert summary(sync(tmp_path, plex, "--apply")) == {"unchanged": 1}
            assert len(plex.writes) == 1
            assert record(tmp_path) == [(10, 5, None, 7, 1)]
        load(tmp_path, "4", 2)
        result = sync(tmp_path, plex, "--apply")

        assert summary(result) == {"written": 1}
        assert f"{REPLACING}: 0\n" in result.stdout
        assert plex.film(10).rating == 8
        assert len(plex.writes) == 2


def poll(
    tmp_path: Path, plex: FakePlex, box: FakeLetterboxd, *args: str, **changes: str
) -> subprocess.CompletedProcess[str]:
    settings = {"LETTERBOXD_USERNAME": USER, "FAKE_LETTERBOXD": box.url} | changes
    return run(tmp_path, "sync", *args, plex=plex, **settings)


EMPTY_FEED = '<rss version="2.0"><channel/></rss>'


def test_the_first_apply_and_the_first_poll_bind_the_database(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd("not a feed") as box:
        load(tmp_path, "3.5")
        assert poll(tmp_path, plex, box).returncode == 1
        assert binding(tmp_path) == {}

        box.body = EMPTY_FEED
        assert poll(tmp_path, plex, box).returncode == 0
        assert binding(tmp_path) == {"username": USER.lower()}

        assert poll(tmp_path, plex, box, "--apply").returncode == 0
        assert binding(tmp_path) == {
            "username": USER.lower(),
            "server": "fake-server",
            "library": "invented-library-uuid-1",
            "account": "1001",
        }
        again = poll(tmp_path, plex, box, "--apply", LETTERBOXD_USERNAME=USER.upper())
        assert again.returncode == 0, again.stderr


@pytest.mark.parametrize("apply", [[], ["--apply"]], ids=["preview", "apply"])
@pytest.mark.parametrize("differs", ["server", "library", "account", "username"])
def test_a_database_refuses_another_source_or_destination(
    tmp_path: Path, differs: str, apply: list[str]
) -> None:
    with fake_plex(harbour()) as plex, fake_letterboxd(EMPTY_FEED) as box:
        load(tmp_path, "3.5")
        assert poll(tmp_path, plex, box, "--apply").returncode == 0
        load(tmp_path, "4", 2)
        before = dump(tmp_path)
        plex.requests.clear()
        box.requests.clear()
        changes = {}
        if differs == "server":
            plex.server_id = plex.resource_id = "another-invented-server"
        elif differs == "library":
            plex.library_uuid = "another-invented-library"
        elif differs == "account":
            plex.account_id = 2002
        else:
            changes = {"LETTERBOXD_USERNAME": "someone_else_invented"}

        result = poll(tmp_path, plex, box, *apply, **changes)

        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith("starsplice: ")
        assert result.stderr.count("\n") == 1
        assert differs in result.stderr
        assert "set STARSPLICE_DB to another file" in result.stderr
        for secret in ("invented", "fake-server", "1001", "2002", USER.lower(), USER):
            assert secret not in result.stderr
        assert plex.writes == []
        assert box.requests == []
        assert dump(tmp_path) == before


def test_a_preview_changes_neither_the_record_nor_the_binding(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex:
        load(tmp_path, "3.5")
        sync(tmp_path, plex)
        assert record(tmp_path) == []
        assert binding(tmp_path) == {}

        # An unverified row whose score is in Plex is only marked by --apply.
        plex.lost = [True]
        plex.on_lost = lambda: setattr(plex, "refuse", 403)
        assert run(tmp_path, "sync", "--apply", plex=plex).returncode == 1
        plex.refuse = None
        for stars, day in (("3.5", 2), ("4", 3)):
            load(tmp_path, stars, day)
            before = dump(tmp_path)
            sync(tmp_path, plex)
            sync(tmp_path, plex, **WINS)
            assert dump(tmp_path) == before
        assert record(tmp_path) == [(10, 5, None, 7, 0)]


def test_a_database_from_the_current_version_keeps_working(tmp_path: Path) -> None:
    database(tmp_path).parent.mkdir()
    with closing(sqlite3.connect(database(tmp_path))) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE ratings (uri TEXT PRIMARY KEY, title TEXT NOT NULL,
                year INTEGER NOT NULL, score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10),
                exported_at INTEGER) STRICT;
            CREATE TABLE overrides (uri TEXT PRIMARY KEY,
                tmdb_id INTEGER NOT NULL CHECK (tmdb_id > 0)) STRICT;
            CREATE TABLE feed_viewings (guid TEXT PRIMARY KEY, title TEXT NOT NULL,
                year INTEGER NOT NULL, tmdb_id INTEGER CHECK (tmdb_id > 0),
                score INTEGER CHECK (score BETWEEN 1 AND 10), time INTEGER NOT NULL) STRICT;
            CREATE TABLE feed_last_poll (guid TEXT PRIMARY KEY) STRICT;
            INSERT INTO ratings VALUES
                ('https://boxd.it/test1', 'Paper Harbour', 2001, 7, 1706745600);
            """
        )
    with fake_plex(harbour(), harbour(11, 7)) as plex, fake_letterboxd(EMPTY_FEED) as box:
        result = poll(tmp_path, plex, box, "--apply")

        assert result.returncode == 0, result.stderr
        assert summary(result) == {"written": 1}
        assert record(tmp_path) == [(10, 5, None, 7, 1)]
        assert set(binding(tmp_path)) == {"server", "library", "account", "username"}
