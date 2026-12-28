"""The rules for time and for joining the CSV with the feed. They send no requests."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from starsplice.feed import FeedError, parse_feed
from starsplice.letterboxd import Rating
from starsplice.matching import Film, match_films
from starsplice.ratings import Viewing, combine, parse_export_time, remember
from starsplice.store import open_store

NOW = int(datetime(2026, 6, 1, tzinfo=UTC).timestamp())


def viewing(score: int | None, time: int = 100, tmdb_id: int | None = 5) -> Viewing:
    return Viewing("guid-1", "Paper Harbour", 2001, tmdb_id, score, time)


def csv(score: int, time: int, uri: str = "a", title: str = "Paper Harbour") -> Rating:
    return Rating(uri, title, 2001, score, time=time)


def fed(score: int, time: int, tmdb_id: int = 5, title: str = "Paper Harbour") -> Rating:
    return Rating("", title, 2001, score, tmdb_id=tmdb_id, source="feed", time=time)


@pytest.mark.parametrize(
    "text",
    [
        "2026-05-04-13-27-utc",
        "2026-05-04T13:27:00Z",
        "2026-05-04T13:27:00.900+00:00",
        "2026-05-05T01:27+12:00",
    ],
)
def test_the_export_time_is_read_as_utc_seconds(text: str) -> None:
    assert parse_export_time(text, NOW) == int(datetime(2026, 5, 4, 13, 27, tzinfo=UTC).timestamp())


@pytest.mark.parametrize(
    "text",
    [
        "2026-05-04T13:27:00",
        "2026-05-04",
        "2026-06-01T00:00:01Z",
        "2026-06-01-00-01-utc",
        "2026-13-04-13-27-utc",
        "yesterday",
        "",
    ],
)
def test_an_export_time_without_a_timezone_or_in_the_future_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_export_time(text, NOW)


def test_a_new_entry_counts_from_its_publication_but_never_from_the_future() -> None:
    assert remember(None, viewing(7, 100), NOW).time == 100
    assert remember(None, viewing(7, NOW + 500), NOW).time == NOW


def test_a_changed_or_added_score_counts_from_when_it_was_first_seen() -> None:
    assert remember(viewing(7), viewing(8), NOW) == viewing(8, NOW)
    assert remember(viewing(None), viewing(8), NOW) == viewing(8, NOW)
    assert remember(viewing(8, 200), viewing(8, 100), NOW) == viewing(8, 200)


def test_a_lost_score_or_film_id_removes_nothing() -> None:
    assert remember(viewing(7), viewing(None), NOW) == viewing(7)
    assert remember(viewing(7), viewing(9, tmdb_id=None), NOW) == viewing(7)


def test_a_viewing_without_a_film_id_stores_no_rating() -> None:
    assert remember(None, viewing(7, tmdb_id=None), NOW).score is None


@pytest.mark.parametrize(("csv_time", "feed_time", "source"), [(1, 2, "feed"), (2, 1, "csv")])
def test_the_later_rating_counts(csv_time: int, feed_time: int, source: str) -> None:
    [rating] = combine([csv(4, csv_time)], [fed(9, feed_time)], {})

    assert (rating.uri, rating.source, rating.tmdb_id, rating.tied) == ("a", source, 5, False)
    assert rating.score == {"csv": 4, "feed": 9}[source]


def test_equal_times_with_different_scores_are_tied() -> None:
    [tied] = combine([csv(4, 2)], [fed(9, 2)], {})
    [agreed] = combine([csv(9, 2)], [fed(9, 2)], {})

    assert tied.tied
    assert not agreed.tied
    [match] = match_films([tied], [Film(1, "Paper Harbour", 2001, tmdb_id=5)], {})
    assert match.ambiguous


def test_viewings_of_one_film_are_one_rating() -> None:
    [rating] = combine([], [fed(3, 1), fed(9, 3), fed(5, 2)], {})

    assert (rating.score, rating.uri) == (9, "")


@pytest.mark.parametrize(
    ("ratings", "viewings"),
    [
        ([csv(4, 1, title="paper harbour")], [fed(9, 2)]),
        ([csv(4, 1), csv(4, 1, uri="b")], [fed(9, 2)]),
        ([csv(4, 1)], [fed(9, 2, tmdb_id=5), fed(9, 2, tmdb_id=6)]),
    ],
    ids=["another spelling", "two CSV ratings", "two films in the feed"],
)
def test_an_uncertain_pair_is_not_joined(ratings: list[Rating], viewings: list[Rating]) -> None:
    films = len({viewing.tmdb_id for viewing in viewings})

    assert len(combine(ratings, viewings, {})) == len(ratings) + films


def test_a_mapping_joins_a_csv_rating_to_the_feed_film_it_names() -> None:
    [rating] = combine([csv(4, 1, title="Le Port")], [fed(9, 2)], {"a": 5})

    assert (rating.uri, rating.score, rating.title) == ("a", 9, "Le Port")


@pytest.mark.parametrize("score", [4, 9], ids=["another score", "the same score"])
def test_a_looser_match_never_blocks_a_csv_film_that_is_in_the_feed(score: int) -> None:
    remake = Rating("b", "Paper Harbour", 2002, score)
    ratings = combine([csv(4, 1), remake], [fed(9, 2)], {})
    matches = match_films(ratings, [Film(1, "Paper Harbour", 2001, tmdb_id=5)], {})
    by_link = {rating.uri: match for rating, match in zip(ratings, matches, strict=True)}

    assert (by_link["a"].ambiguous, by_link["a"].duplicate) == (False, False)
    assert (by_link["b"].ambiguous, by_link["b"].duplicate) == (True, False)


def test_a_doctype_is_refused() -> None:
    document = (
        b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "b">]><rss><channel>&a;</channel></rss>'
    )
    for content in (document, document.decode().encode("utf-16")):
        with pytest.raises(FeedError):
            parse_feed(content)


def test_a_poll_is_saved_whole_or_not_at_all(tmp_path: Path) -> None:
    good = viewing(7)
    broken = Viewing("guid-2", "Tin Crown", 2001, 6, 99, 100)
    with open_store(tmp_path / "starsplice.db") as store:
        with pytest.raises(sqlite3.IntegrityError):
            store.save_poll([good, broken], {"guid-1", "guid-2"}, NOW, "invented_viewer")
        assert store.feed_ratings() == []
