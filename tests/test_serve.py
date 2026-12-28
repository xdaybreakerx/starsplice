"""serve, status and the locks, through the installed command against the fakes."""

import csv
import fcntl
import json
import re
import signal
import sqlite3
import stat
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import IO

import pytest
from fake_plex import (
    ACCOUNT_NAME,
    ACCOUNT_TOKEN,
    SERVER_TOKEN,
    FakePlex,
    Film,
    environment,
    fake_letterboxd,
    fake_plex,
    run,
)

TITLE = "Paper Harbour"
OTHER = "Tin Crown"
LINK = "https://boxd.it/test1"
USER = "Invented_Viewer_7"
TIMESTAMP = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ "
EMPTY_FEED = '<rss version="2.0"><channel/></rss>'
BUSY = "try again shortly"
APPLY = {"APPLY_ENABLED": "true"}


def wait_for(condition: Callable[[], object], what: str, limit: float = 20) -> None:
    deadline = time.monotonic() + limit
    while not condition():
        assert time.monotonic() < deadline, f"gave up waiting for {what}"
        time.sleep(0.01)


def load(tmp_path: Path, *titles: str) -> None:
    with (tmp_path / "ratings.csv").open("w", encoding="utf-8", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["Date", "Name", "Year", "Letterboxd URI", "Rating"])
        for number, title in enumerate(titles or (TITLE,), start=1):
            rows.writerow(["2024-01-02", title, 2001, f"https://boxd.it/test{number}", "3.5"])
    result = import_again(tmp_path)
    assert result.returncode == 0, result.stderr


def import_again(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return run(tmp_path, "import", "ratings.csv", "--exported-at", "2024-01-03T00:00:00Z")


def database(tmp_path: Path) -> Path:
    return tmp_path / "state" / "starsplice.db"


def harbour() -> Film:
    return Film(10, TITLE, 2001, tmdb_id=5)


def crown() -> Film:
    return Film(11, OTHER, 2001, tmdb_id=6)


class Serve:
    """A running serve. Its waits between runs last until wake() is called."""

    def __init__(self, tmp_path: Path, plex: FakePlex, **settings: str) -> None:
        self.folder = tmp_path / f"sleeps-{time.monotonic_ns()}"
        self.folder.mkdir()
        env = environment(tmp_path, plex) | {"FAKE_SLEEP": str(self.folder)} | settings
        self.process = subprocess.Popen(
            ["starsplice", "serve"],
            env=env,
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.out: list[str] = []
        self.err: list[str] = []
        assert self.process.stdout and self.process.stderr
        self._readers = [
            threading.Thread(target=self._read, args=(stream, lines))
            for stream, lines in ((self.process.stdout, self.out), (self.process.stderr, self.err))
        ]
        for reader in self._readers:
            reader.start()

    @staticmethod
    def _read(stream: IO[str], lines: list[str]) -> None:
        for line in stream:
            lines.append(line.rstrip("\n"))

    def sleeps(self) -> list[int]:
        log = self.folder / "sleeps"
        return [int(line) for line in log.read_text().splitlines()] if log.exists() else []

    def waiting(self, times: int = 1) -> list[int]:
        """Return every wait so far, once there have been this many."""

        def arrived() -> bool:
            assert self.process.poll() is None, f"serve ended: {self.err}"
            return len(self.sleeps()) >= times

        wait_for(arrived, f"wait {times}")
        return self.sleeps()

    def wake(self) -> list[int]:
        """Let the next run happen, and return every wait once it's over."""
        times = len(self.sleeps())
        (self.folder / "wake").touch()
        return self.waiting(times + 1)

    def stop(self, sig: signal.Signals = signal.SIGTERM) -> int:
        self.process.send_signal(sig)
        return self.end()

    def end(self) -> int:
        code = self.process.wait(10)
        for reader in self._readers:
            reader.join(10)
        return code


@contextmanager
def serving(tmp_path: Path, plex: FakePlex, **settings: str) -> Iterator[Serve]:
    serve = Serve(tmp_path, plex, **settings)
    try:
        yield serve
    finally:
        serve.process.kill()
        serve.end()


@contextmanager
def held_write(plex: FakePlex) -> Iterator[threading.Event]:
    """Make the first write hang with no answer. The event yielded says it has arrived."""
    arrived, release = threading.Event(), threading.Event()

    def hang() -> None:
        arrived.set()
        release.wait(30)

    plex.lost = [True]
    plex.on_lost = hang
    try:
        yield arrived
    finally:
        release.set()


def test_serve_runs_at_once_and_again_each_hour_without_writing(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex, serving(tmp_path, plex) as serve:
        assert serve.waiting() == [3600]
        # The line is read while serve still runs, so it wasn't held in a buffer.
        wait_for(lambda: serve.out, "the line")
        assert re.fullmatch(TIMESTAMP + r"preview: to write: 1, unchanged: 0, .*", serve.out[0])
        asked = len(plex.requests)

        assert serve.wake() == [3600, 3600]
        assert len(plex.requests) == 2 * asked
        wait_for(lambda: len(serve.out) == 2, "the second line")
        assert plex.writes == []
        assert serve.err == []


@pytest.mark.parametrize("value", ["false", ""])
def test_serve_previews_unless_writes_are_enabled(tmp_path: Path, value: str) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        with serving(tmp_path, plex, APPLY_ENABLED=value) as serve:
            serve.waiting()
            assert serve.stop() == 0
        assert " preview: " in serve.out[0]
        assert plex.writes == []


def test_serve_writes_when_enabled_and_sync_still_needs_apply(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        preview = run(tmp_path, "sync", plex=plex, **APPLY)
        assert preview.returncode == 0, preview.stderr
        assert plex.writes == []

        with serving(tmp_path, plex, **APPLY) as serve:
            serve.waiting()
            assert serve.stop() == 0
        assert re.fullmatch(TIMESTAMP + r"applied: written: 1, .*not tried: 0.*", serve.out[0])
        assert plex.film(10).rating == 7


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("APPLY_ENABLED", "yes"),
        ("APPLY_ENABLED", "True"),
        ("SYNC_INTERVAL_SECONDS", "299"),
        ("SYNC_INTERVAL_SECONDS", "300.5"),
        ("SYNC_INTERVAL_SECONDS", "hourly"),
        ("SYNC_INTERVAL_SECONDS", "-3600"),
        ("SYNC_INTERVAL_SECONDS", "9" * 30),
        ("PLEX_URL", ""),
        ("PLEX_URL", "nonsense"),
        ("PLEX_URL", "ftp://127.0.0.1"),
        ("PLEX_URL", "http://127.0.0.1:port"),
        ("PLEX_TOKEN", ""),
        ("PLEX_TOKEN", "wrong\u2019token"),
        ("PLEX_LIBRARY", ""),
        ("LETTERBOXD_USERNAME", "a b"),
        ("CONFLICT_POLICY", "overwrite"),
    ],
)
def test_serve_stops_at_once_on_a_wrong_setting(tmp_path: Path, name: str, value: str) -> None:
    with fake_plex() as plex:
        result = run(tmp_path, "serve", plex=plex, **{name: value})

        assert result.returncode == 1
        assert result.stdout == ""
        assert re.fullmatch(TIMESTAMP + rf"starsplice: .*{name}.*\n", result.stderr)
        assert plex.requests == plex.tv_requests == []


def test_serve_refuses_a_database_that_is_not_one(tmp_path: Path) -> None:
    database(tmp_path).parent.mkdir()
    database(tmp_path).write_text("not a database\n" * 100, encoding="utf-8")
    with fake_plex() as plex:
        result = run(tmp_path, "serve", plex=plex)

        assert result.returncode == 1
        assert re.fullmatch(TIMESTAMP + r"starsplice: .*STARSPLICE_DB.*\n", result.stderr)


def test_the_shortest_interval_is_five_minutes(tmp_path: Path) -> None:
    with fake_plex() as plex, serving(tmp_path, plex, SYNC_INTERVAL_SECONDS="300") as serve:
        assert serve.waiting() == [300]


def test_a_second_serve_exits_at_once(tmp_path: Path) -> None:
    with fake_plex(harbour()) as plex, serving(tmp_path, plex) as serve:
        serve.waiting()
        asked = len(plex.requests)
        second = run(tmp_path, "serve", plex=plex)

        assert second.returncode == 1
        assert re.fullmatch(TIMESTAMP + r"starsplice: .*already running.*\n", second.stderr)
        assert len(plex.requests) == asked
        assert serve.process.poll() is None
        locks = list(database(tmp_path).parent.glob("*lock"))
        assert len(locks) == 2
        assert all(stat.S_IMODE(lock.stat().st_mode) == 0o600 for lock in locks)


def test_import_and_map_work_while_serve_waits(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex, serving(tmp_path, plex) as serve:
        serve.waiting()
        assert import_again(tmp_path).returncode == 0
        assert run(tmp_path, "map", LINK, "5").returncode == 0
        assert run(tmp_path, "sync", plex=plex).returncode == 0


def test_nothing_else_touches_the_database_during_a_run(tmp_path: Path) -> None:
    load(tmp_path)
    with (
        fake_plex(harbour()) as plex,
        held_write(plex) as arrived,
        serving(tmp_path, plex, **APPLY) as serve,
    ):
        assert arrived.wait(20)
        asked = len(plex.requests)
        for result in (
            import_again(tmp_path),
            run(tmp_path, "map", LINK, "5"),
            run(tmp_path, "sync", plex=plex),
            run(tmp_path, "sync", "--apply", plex=plex),
        ):
            assert result.returncode == 1
            assert result.stdout == ""
            assert result.stderr.count("\n") == 1
            assert BUSY in result.stderr
        assert len(plex.requests) == asked
        assert serve.process.poll() is None


def test_serve_skips_a_run_while_another_command_holds_the_database(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex, held_write(plex) as arrived:
        other = subprocess.Popen(
            ["starsplice", "sync", "--apply"],
            env=environment(tmp_path, plex),
            cwd=tmp_path,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            assert arrived.wait(20)
            asked = len(plex.requests)
            with serving(tmp_path, plex) as serve:
                assert serve.waiting() == [3600]
                assert len(plex.requests) == asked
                wait_for(lambda: serve.err, "the skip")
                assert re.fullmatch(TIMESTAMP + r"starsplice: skipped .*", serve.err[0])
                assert serve.out == []
                other.kill()
                other.wait()
                serve.wake()
                wait_for(lambda: serve.out, "the run")
        finally:
            other.kill()
            other.wait()


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"])
def test_a_signal_stops_a_waiting_serve(tmp_path: Path, sig: signal.Signals) -> None:
    with fake_plex() as plex, serving(tmp_path, plex) as serve:
        serve.waiting()
        started = time.monotonic()
        assert serve.stop(sig) == 0
        assert time.monotonic() - started < 10
        assert serve.err == []


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"])
def test_a_signal_stops_serve_during_a_request_that_hangs(
    tmp_path: Path, sig: signal.Signals
) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        with held_write(plex) as arrived, serving(tmp_path, plex, **APPLY) as serve:
            assert arrived.wait(20)
            started = time.monotonic()
            assert serve.stop(sig) == 0
            assert time.monotonic() - started < 10
            assert serve.err == []
        # The write is still on record, so the next run sorts it out.
        again = run(tmp_path, "sync", "--apply", plex=plex)
        assert again.returncode == 0, again.stderr
        assert len(plex.writes) == 1


def test_a_killed_serve_leaves_no_lock_behind(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        with held_write(plex) as arrived, serving(tmp_path, plex, **APPLY) as serve:
            assert arrived.wait(20)
            serve.process.kill()
            serve.end()
        assert "serve: not running\n" in run(tmp_path, "status").stdout
        assert import_again(tmp_path).returncode == 0
        with serving(tmp_path, plex) as serve:
            serve.waiting()
            assert serve.err == []


def test_plex_gone_at_the_start_is_retried_sooner_until_it_returns(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex, fake_letterboxd(EMPTY_FEED) as box:
        plex.gone = True
        settings = {"LETTERBOXD_USERNAME": USER, "FAKE_LETTERBOXD": box.url} | APPLY
        with serving(tmp_path, plex, **settings) as serve:
            serve.waiting()
            for _ in range(3):
                serve.wake()
            assert serve.sleeps() == [60, 300, 900, 3600]
            assert box.requests == []

            plex.gone = False
            assert serve.wake() == [60, 300, 900, 3600, 3600]
            assert plex.film(10).rating == 7

            # A success gives the early retries back.
            plex.gone = True
            assert serve.wake()[-1] == 60
            assert serve.stop() == 0
        assert len(serve.err) == 5
        assert all(
            re.fullmatch(TIMESTAMP + "starsplice: can't reach the Plex server.*", line)
            for line in serve.err
        )
        assert len(serve.out) == 6


def test_plex_tv_out_of_reach_is_retried_sooner(tmp_path: Path) -> None:
    with fake_plex() as plex, serving(tmp_path, plex, FAKE_PLEX_TV="http://127.0.0.1:1") as serve:
        assert serve.waiting() == [60]


@pytest.mark.parametrize(
    "settings",
    [{"PLEX_LIBRARY": "Nothing"}, {"LETTERBOXD_USERNAME": USER}],
    ids=["a wrong library", "Letterboxd out of reach"],
)
def test_other_failures_wait_the_whole_interval(tmp_path: Path, settings: dict[str, str]) -> None:
    with fake_plex() as plex, serving(tmp_path, plex, **settings) as serve:
        assert serve.waiting() == [3600]
        assert serve.wake() == [3600, 3600]
        wait_for(lambda: len(serve.err) == 2, "both problems")


def test_an_unexpected_error_is_logged_by_its_type_and_serve_goes_on(tmp_path: Path) -> None:
    load(tmp_path)
    crash = tmp_path / "crash"
    crash.touch()
    with fake_plex(harbour()) as plex, serving(tmp_path, plex, FAKE_CRASH=str(crash)) as serve:
        assert serve.waiting() == [3600]
        wait_for(lambda: serve.err and serve.out, "the problem")
        assert re.fullmatch(TIMESTAMP + r"starsplice: .*RuntimeError", serve.err[0])
        assert len(serve.err) == 1
        assert "failed" in serve.out[0]
        assert "succeeded" not in run(tmp_path, "status").stdout

        crash.unlink()
        serve.wake()
        wait_for(lambda: len(serve.out) == 2, "the next run")
        assert "to write: 1" in serve.out[1]


def three_films() -> list[Film]:
    return [harbour(), crown(), Film(12, "Salt Lantern", 2001, tmdb_id=7)]


def report(tmp_path: Path) -> dict[str, str]:
    with (tmp_path / "report.csv").open(encoding="utf-8", newline="") as file:
        return {row["title"]: row["outcome"] for row in csv.DictReader(file)}


def test_a_run_stops_when_plex_goes_away_halfway(tmp_path: Path) -> None:
    load(tmp_path, TITLE, OTHER, "Salt Lantern")
    with fake_plex(*three_films()) as plex:
        # The ratings are taken by title: Paper Harbour, then Salt Lantern, then Tin Crown.
        plex.gone_at = "/library/metadata/12"
        result = run(tmp_path, "sync", "--apply", "--report", "report.csv", plex=plex)

        assert result.returncode == 1
        for line in ("written: 1", "failed: 1", "not tried: 1"):
            assert f"{line}\n" in result.stdout
        assert result.stderr.startswith("starsplice: can't reach the Plex server")
        assert result.stderr.count("\n") == 1
        # Nothing was sent after the request that got no answer.
        assert plex.requests[-1][1].startswith("/library/metadata/12")
        assert sum("/library/metadata/12" in path for _, path in plex.requests) == 1
        assert not any("/library/metadata/11" in path for _, path in plex.requests)
        assert report(tmp_path) == {TITLE: "written", "Salt Lantern": "failed", OTHER: "not tried"}


@pytest.mark.parametrize("lost", [[False], [False, False]], ids=["read back", "second write"])
def test_a_run_stops_when_a_write_stays_unanswered(tmp_path: Path, lost: list[bool]) -> None:
    load(tmp_path, TITLE, OTHER)
    with fake_plex(harbour(), crown()) as plex:
        plex.lost = list(lost)
        if len(lost) == 1:
            plex.on_lost = lambda: setattr(plex, "gone", True)
        result = run(tmp_path, "sync", "--apply", plex=plex)

        assert result.returncode == 1
        assert "failed: 1\n" in result.stdout
        assert "not tried: 1\n" in result.stdout
        assert not any("/library/metadata/11" in path for _, path in plex.requests)


def test_serve_retries_sooner_after_stopping_halfway(tmp_path: Path) -> None:
    load(tmp_path, TITLE, OTHER)
    with fake_plex(harbour(), crown()) as plex:
        plex.gone_at = "/library/metadata/11"
        with serving(tmp_path, plex, **APPLY) as serve:
            assert serve.waiting() == [60]
            assert serve.stop() == 0
        assert "failed: 1, not tried: 0" in serve.out[0]


def test_every_summary_shows_how_many_were_not_tried(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        for args in ([], ["--apply"]):
            assert "not tried: 0\n" in run(tmp_path, "sync", *args, plex=plex).stdout


def status(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # status needs no setting but the database, and reaches nothing.
    return run(tmp_path, "status", *args, PLEX_TOKEN="", PLEX_URL="", PLEX_LIBRARY="")


@pytest.mark.parametrize("args", [[], ["--check"]], ids=["status", "check"])
def test_status_without_a_database_creates_none(tmp_path: Path, args: list[str]) -> None:
    result = status(tmp_path, *args)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("starsplice: ")
    assert result.stderr.count("\n") == 1
    assert list(tmp_path.iterdir()) == []


def test_status_shows_the_last_run_and_sends_no_request(tmp_path: Path) -> None:
    load(tmp_path)
    before = status(tmp_path)
    assert before.returncode == 0, before.stderr
    assert "serve: not running\n" in before.stdout
    assert "last run: none\n" in before.stdout

    with fake_plex(harbour()) as plex, fake_letterboxd(EMPTY_FEED) as box:
        feed = {"LETTERBOXD_USERNAME": USER, "FAKE_LETTERBOXD": box.url}
        assert run(tmp_path, "sync", "--apply", plex=plex, **feed).returncode == 0
        plex.requests.clear()
        plex.tv_requests.clear()
        box.requests.clear()
        result = run(tmp_path, "status", plex=plex, **feed)

        assert result.returncode == 0, result.stderr
        assert plex.requests == plex.tv_requests == box.requests == []
    when = TIMESTAMP.strip() + r" \(\d+ seconds? ago\)"
    assert re.search(f"^last run: {when}, applied, succeeded$", result.stdout, re.M)
    assert re.search("^counts: written: 1, unchanged: 0, .*not tried: 0", result.stdout, re.M)
    assert re.search(f"^last successful sync: {when}, applied$", result.stdout, re.M)
    assert re.search(f"^last successful feed poll: {when}$", result.stdout, re.M)


def test_a_failed_run_keeps_the_last_success(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        assert run(tmp_path, "sync", plex=plex).returncode == 0
        plex.gone = True
        assert run(tmp_path, "sync", "--apply", plex=plex).returncode == 1
    result = status(tmp_path)

    assert re.search("^last run: .*, applied, failed$", result.stdout, re.M)
    assert "counts: none\n" in result.stdout
    assert re.search("^last successful sync: .*, preview$", result.stdout, re.M)
    assert "last successful feed poll: none\n" in result.stdout


def test_stored_runs_hold_only_times_and_counts(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        assert run(tmp_path, "sync", plex=plex).returncode == 0
        plex.gone = True
        assert run(tmp_path, "sync", plex=plex).returncode == 1
    with closing(sqlite3.connect(database(tmp_path))) as connection:
        rows = list(connection.execute("SELECT * FROM runs ORDER BY name"))
    assert [row[0] for row in rows] == ["run", "success"]
    for row in rows:
        counts = json.loads(row[4]) if row[4] else {}
        assert all(isinstance(count, int) for count in counts.values())
        assert TITLE not in str(row) and "reach" not in str(row)


@contextmanager
def lock_file(tmp_path: Path) -> Iterator[Path]:
    path = database(tmp_path).with_name("starsplice.db.serve-lock")
    with path.open() as file:
        # The lock is what says serve is running.
        with pytest.raises(BlockingIOError):
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield path


def check(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    result = status(tmp_path, "--check")
    assert (result.stdout + result.stderr).count("\n") == 1
    return result


def test_health_needs_a_running_serve_and_a_recent_success(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex(harbour()) as plex:
        assert run(tmp_path, "sync", plex=plex).returncode == 0
        stopped = check(tmp_path)
        assert stopped.returncode == 1
        assert "isn't running" in stopped.stderr

        plex.gone = True
        with serving(tmp_path, plex, SYNC_INTERVAL_SECONDS="300") as serve:
            serve.waiting()
            assert check(tmp_path).returncode == 0
            assert "serve: running" in status(tmp_path).stdout

            long_ago = int(time.time()) - 901
            with lock_file(tmp_path) as path:
                path.write_text(f"{long_ago} 300\n")
            # The earlier success is recent.
            assert check(tmp_path).returncode == 0
            with closing(sqlite3.connect(database(tmp_path))) as connection, connection:
                connection.execute("UPDATE runs SET at = ?", [long_ago])
            unhealthy = check(tmp_path)
            assert unhealthy.returncode == 1
            assert "no run has succeeded" in unhealthy.stderr
            # Running is not the same as working, and status shows both.
            shown = status(tmp_path)
            assert shown.returncode == 0
            assert "serve: running" in shown.stdout
            assert "15 minutes ago" in shown.stdout

            plex.gone = False
            serve.wake()
            assert check(tmp_path).returncode == 0


def test_a_new_serve_that_has_not_succeeded_yet_is_healthy(tmp_path: Path) -> None:
    load(tmp_path)
    with fake_plex() as plex:
        plex.gone = True
        with serving(tmp_path, plex) as serve:
            serve.waiting()
            assert check(tmp_path).returncode == 0


def test_logs_and_status_hold_nothing_private(tmp_path: Path) -> None:
    load(tmp_path, TITLE, OTHER)
    with fake_plex(harbour(), crown()) as plex, fake_letterboxd("not a feed") as box:
        settings = {"LETTERBOXD_USERNAME": USER, "FAKE_LETTERBOXD": box.url} | APPLY
        plex.gone_at = "/library/metadata/11"
        with serving(tmp_path, plex, **settings) as serve:
            serve.waiting()
            plex.gone_at, plex.gone = "", False
            box.body = EMPTY_FEED
            serve.wake()
            plex.refuse = 403
            serve.wake()
            shown = status(tmp_path).stdout
            assert serve.stop() == 0

        output = "\n".join([*serve.out, *serve.err, shown])
        assert serve.out and serve.err
        for private in (
            TITLE,
            OTHER,
            ACCOUNT_TOKEN,
            SERVER_TOKEN,
            ACCOUNT_NAME,
            USER,
            USER.lower(),
            "127.0.0.1",
            "http",
            "boxd.it",
            "Traceback",
            str(tmp_path),
        ):
            assert private not in output
        assert all(re.match(TIMESTAMP, line) for line in [*serve.out, *serve.err])
