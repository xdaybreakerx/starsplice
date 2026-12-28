"""The timing rules of serve and status. Pure functions, with the time passed in."""

import pytest

from starsplice.schedule import after_run, ago, healthy, utc


def delays(interval: int, outcomes: str) -> list[int]:
    """Give one letter a run: s succeeded, u couldn't reach Plex, f failed otherwise."""
    retries, found = 0, []
    for outcome in outcomes:
        delay, retries = after_run(
            interval, retries, succeeded=outcome == "s", unreachable=outcome == "u"
        )
        found.append(delay)
    return found


@pytest.mark.parametrize(
    ("interval", "outcomes", "expected"),
    [
        (3600, "ss", [3600, 3600]),
        (3600, "ff", [3600, 3600]),
        (3600, "uuuuu", [60, 300, 900, 3600, 3600]),
        (3600, "uusu", [60, 300, 3600, 60]),
        # Another failure isn't a success, so it restores no retries.
        (3600, "uuufu", [60, 300, 900, 3600, 3600]),
        (3600, "ufu", [60, 3600, 300]),
        # Never later than the normal interval.
        (300, "uuuu", [60, 300, 300, 300]),
    ],
)
def test_the_delay_before_the_next_run(interval: int, outcomes: str, expected: list[int]) -> None:
    assert delays(interval, outcomes) == expected


@pytest.mark.parametrize(
    ("now", "started", "succeeded", "expected"),
    [
        (1000, 1000, None, True),
        (1899, 1000, None, True),
        (1900, 1000, None, False),
        (5000, 1000, 4101, True),
        (5000, 1000, 4100, False),
        # A new serve gets its time, however old the last success is.
        (5000, 4900, 10, True),
    ],
)
def test_healthy_within_three_intervals(
    now: int, started: int, succeeded: int | None, expected: bool
) -> None:
    assert healthy(now, started=started, succeeded=succeeded, interval=300) is expected


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (-5, "0 seconds ago"),
        (1, "1 second ago"),
        (59, "59 seconds ago"),
        (60, "1 minute ago"),
        (3599, "59 minutes ago"),
        (7200, "2 hours ago"),
        (86400 * 3 + 5, "3 days ago"),
    ],
)
def test_how_long_ago(seconds: int, expected: str) -> None:
    assert ago(seconds) == expected


def test_times_are_in_utc() -> None:
    assert utc(0) == "1970-01-01T00:00:00Z"
