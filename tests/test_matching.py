"""The matching rules on their own. They send no requests."""

from starsplice.letterboxd import Rating
from starsplice.matching import Film, Step, match_films


def rating(title: str, year: int = 2001, uri: str = "a") -> Rating:
    return Rating(uri, title, year, 7)


def test_each_step_is_used_only_when_the_ones_before_find_nothing() -> None:
    exact = Film(1, "Salt Meridian", 2001, tmdb_id=1)
    loose = Film(2, "Salt: Meridian", 2001, tmdb_id=2)
    near = Film(3, "Salt Meridian", 2002, tmdb_id=3)
    for films, step, key in (
        ([near, loose, exact], Step.TITLE, 1),
        ([near, loose], Step.LOOSE, 2),
        ([near], Step.NEAR_YEAR, 3),
    ):
        [match] = match_films([rating("salt  meridian")], films, {})
        assert (match.step, [film.key for film in match.films]) == (step, [key])
    [match] = match_films([rating("salt meridian")], [exact, near], {"a": 3})
    assert (match.step, match.films) == (Step.OVERRIDE, (near,))


def test_combining_marks_are_part_of_a_title() -> None:
    films = [Film(1, "कमल", 2001)]

    [match] = match_films([rating("कमाल")], films, {})

    assert match.films == ()


def test_symbols_and_spaces_are_removed_from_both_sides() -> None:
    [match] = match_films([rating("\uff2doon+Tide ★")], [Film(1, "Moontide", 2001)], {})

    assert match.step is Step.LOOSE


def test_an_ambiguous_rating_claims_no_film() -> None:
    films = [Film(1, "Salt-Meridian", 2001, tmdb_id=1), Film(2, "Salt+Meridian", 2001, tmdb_id=2)]

    first, second = match_films(
        [rating("Salt Meridian"), rating("Salt-Meridian", uri="b")], films, {}
    )

    assert first.ambiguous
    assert not second.ambiguous
