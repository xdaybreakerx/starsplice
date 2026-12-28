"""Decide whose rating a Plex item holds. Pure functions that send no requests."""

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Write:
    """What Starsplice last set out to write to one Plex item."""

    before: float | None  # What Plex had just before, or no rating.
    score: int
    verified: bool  # The score was read back.
    replaces: bool  # It overrides a rating that wasn't Starsplice's to change.


class Verdict(Enum):
    SAME = "same"  # Plex has the wanted score.
    NEW = "new"  # No rating, and Starsplice never wrote one.
    OURS = "ours"  # Still what Starsplice wrote.
    UNSENT = "unsent"  # An unverified write that never arrived.
    CHANGED = "changed"
    CLEARED = "cleared"
    FOREIGN = "foreign"  # Never Starsplice's.


CONFLICTS = frozenset({Verdict.CHANGED, Verdict.CLEARED, Verdict.FOREIGN})


def judge(current: float | None, wanted: int, last: Write | None) -> Verdict:
    """Compare what Plex has now with the wanted score and the last write."""
    if current == wanted:
        return Verdict.SAME
    if last is None:
        return Verdict.NEW if current is None else Verdict.FOREIGN
    if current == last.score:
        return Verdict.OURS
    if not last.verified and current == last.before:
        if not last.replaces:
            return Verdict.UNSENT
        # The write would have overridden this rating, but it's still the person's.
        return Verdict.CLEARED if current is None else Verdict.FOREIGN
    return Verdict.CLEARED if current is None else Verdict.CHANGED
