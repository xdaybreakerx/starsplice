"""When serve runs next and when it's healthy. Pure functions, with the time passed in."""

from datetime import UTC, datetime

# Early retries after Plex or plex.tv couldn't be reached, in seconds.
RETRIES = (60, 300, 900)


def after_run(
    interval: int, retries: int, *, succeeded: bool, unreachable: bool
) -> tuple[int, int]:
    """Return the wait before the next run, and how many early retries are now used.

    Only a success gives used retries back.
    """
    if succeeded:
        return interval, 0
    if unreachable and retries < len(RETRIES):
        return min(RETRIES[retries], interval), retries + 1
    return interval, retries


def healthy(now: int, *, started: int, succeeded: int | None, interval: int) -> bool:
    """Say whether a run succeeded, or serve started, within three intervals."""
    latest = started if succeeded is None else max(started, succeeded)
    return now - latest < 3 * interval


def utc(time: int) -> str:
    return datetime.fromtimestamp(time, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(seconds: int) -> str:
    seconds = max(seconds, 0)
    size, unit = next(
        (part for part in ((86400, "day"), (3600, "hour"), (60, "minute")) if seconds >= part[0]),
        (1, "second"),
    )
    count = seconds // size
    return f"{count} {unit}{'' if count == 1 else 's'} ago"
