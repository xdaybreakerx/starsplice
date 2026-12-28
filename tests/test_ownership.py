"""Whose rating a Plex item holds: the pure decision."""

import pytest

from starsplice.ownership import Verdict, Write, judge


def row(
    score: int = 7, before: float | None = None, *, verified: bool = True, replaces: bool = False
) -> Write:
    return Write(before=before, score=score, verified=verified, replaces=replaces)


@pytest.mark.parametrize(
    ("current", "record", "verdict"),
    [
        (8, None, Verdict.SAME),
        (8, row(), Verdict.SAME),
        (8, row(8, verified=False), Verdict.SAME),
        (None, None, Verdict.NEW),
        (7, row(), Verdict.OURS),
        (7, row(verified=False), Verdict.OURS),
        (None, row(verified=False), Verdict.UNSENT),
        (4, row(before=4, verified=False), Verdict.UNSENT),
        (4, row(before=4, verified=False, replaces=True), Verdict.FOREIGN),
        (None, row(verified=False, replaces=True), Verdict.CLEARED),
        (4, row(before=4), Verdict.CHANGED),
        (4, row(), Verdict.CHANGED),
        (4, row(verified=False), Verdict.CHANGED),
        (None, row(), Verdict.CLEARED),
        (None, row(before=4, verified=False), Verdict.CLEARED),
        (4, None, Verdict.FOREIGN),
        (6.5, None, Verdict.FOREIGN),
    ],
)
def test_whose_rating_it_is(current: float | None, record: Write | None, verdict: Verdict) -> None:
    assert judge(current, 8, record) is verdict
