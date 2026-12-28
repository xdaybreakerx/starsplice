"""Which films a rating reaches, through the installed command against a fake Plex server."""

import csv
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fake_plex import FakePlex, Film, fake_plex, run

COLUMNS = [
    "outcome",
    "reason",
    "letterboxd_link",
    "title",
    "year",
    "score",
    "plex_title",
    "plex_year",
    "edition",
    "tmdb_id",
    "plex_rating",
    "source",
]


def link(number: int) -> str:
    return f"https://boxd.it/test{number}"


def load(tmp_path: Path, *ratings: tuple[str, int]) -> None:
    """Import invented ratings of three and a half stars, with links numbered from 1."""
    with (tmp_path / "ratings.csv").open("w", encoding="utf-8", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["Date", "Name", "Year", "Letterboxd URI", "Rating"])
        for number, (title, year) in enumerate(ratings, start=1):
            rows.writerow(["2024-01-02", title, year, link(number), "3.5"])
    exported = ["--exported-at", "2024-01-03T00:00:00Z"]
    assert run(tmp_path, "import", "ratings.csv", *exported).returncode == 0


def sync(tmp_path: Path, plex: FakePlex, *args: str) -> subprocess.CompletedProcess[str]:
    result = run(tmp_path, "sync", *args, plex=plex)
    assert result.returncode == 0, result.stderr
    return result


def summary(result: subprocess.CompletedProcess[str]) -> dict[str, int]:
    pairs = (line.split(": ") for line in result.stdout.splitlines() if ": " in line)
    return {name: int(value) for name, value in pairs if value.isdigit() and int(value)}


def report(tmp_path: Path, plex: FakePlex, *args: str) -> list[dict[str, str]]:
    sync(tmp_path, plex, "--report", "report.csv", *args)
    with (tmp_path / "report.csv").open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        assert reader.fieldnames == COLUMNS
        return list(reader)


def written(plex: FakePlex) -> dict[int, float]:
    return {film.key: film.rating for film in plex.films if film.rating is not None}


def test_every_copy_of_a_film_gets_the_rating(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(
        Film(10, "The Glass Orchard", 2001, tmdb_id=5, edition="Theatrical"),
        Film(11, "Glass Orchard Redux", 2004, tmdb_id=5, edition="Director's Cut"),
        Film(12, "Another Film", 2001, tmdb_id=6),
    ) as plex:
        preview = sync(tmp_path, plex)
        assert summary(preview) == {"to write": 1}
        assert plex.writes == []

        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert written(plex) == {10: 7.0, 11: 7.0}
        assert len(plex.writes) == 2

        assert summary(sync(tmp_path, plex, "--apply")) == {"unchanged": 1}
        assert len(plex.writes) == 2


@pytest.mark.parametrize(
    "film",
    [
        Film(10, "Tin Crown The Return", 2001),
        Film(10, "Tin Crown: The Return!", 2001),
        Film(10, "La Corona", 2001, original_title="Tin Crown - The Return"),
    ],
)
def test_punctuation_and_the_original_title_match_in_the_same_year(
    tmp_path: Path, film: Film
) -> None:
    load(tmp_path, ("Tin Crown — The Return", 2001))
    with fake_plex(film) as plex:
        result = sync(tmp_path, plex, "--apply")

        assert summary(result) == {"written": 1}
        assert written(plex) == {10: 7.0}


@pytest.mark.parametrize("title", ["静かな海の庭", "Тихий сад", "Ήσυχος κήπος", "शांत बगीचा"])
def test_titles_in_other_scripts_match(tmp_path: Path, title: str) -> None:
    load(tmp_path, (f"{title}!", 2001))
    with fake_plex(
        Film(10, "A Translated Name", 2001, original_title=title),
        Film(11, "静かな山の庭", 2001),
    ) as plex:
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert written(plex) == {10: 7.0}


def test_a_title_of_only_punctuation_matches_only_itself(tmp_path: Path) -> None:
    load(tmp_path, ("?!", 2001), ("...", 2003))
    with fake_plex(
        Film(10, "?!", 2001, tmdb_id=1),
        Film(11, "!!!", 2003, tmdb_id=2),
        Film(12, "…?", 2004, tmdb_id=3, original_title="-"),
    ) as plex:
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1, "missing": 1}
        assert written(plex) == {10: 7.0}


@pytest.mark.parametrize("year", [2000, 2002])
def test_a_year_that_differs_by_one_matches_and_is_counted(tmp_path: Path, year: int) -> None:
    load(tmp_path, ("Paper Harbour", 2001))
    with fake_plex(
        Film(10, "Paper Harbour", year, tmdb_id=5),
        Film(11, "Paper Harbour (Extended)", year, tmdb_id=5),
    ) as plex:
        preview = sync(tmp_path, plex)
        assert summary(preview) == {"to write": 1, "matched with a year that differs by one": 1}
        assert plex.writes == []

        applied = sync(tmp_path, plex, "--apply")
        assert summary(applied) == {"written": 1, "matched with a year that differs by one": 1}
        assert written(plex) == {10: 7.0, 11: 7.0}


def test_the_summary_has_the_year_line_even_at_zero(tmp_path: Path) -> None:
    load(tmp_path, ("Paper Harbour", 2001))
    with fake_plex() as plex:
        for args in ([], ["--apply"]):
            result = sync(tmp_path, plex, *args)
            assert "matched with a year that differs by one: 0\n" in result.stdout


def test_an_exact_year_wins_over_a_year_that_differs(tmp_path: Path) -> None:
    load(tmp_path, ("Paper Harbour", 2001))
    with fake_plex(
        Film(10, "Paper Harbour", 2000, tmdb_id=1),
        Film(11, "Paper, Harbour", 2001, tmdb_id=2),
        Film(12, "Paper Harbour", 2002, tmdb_id=3),
    ) as plex:
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert written(plex) == {11: 7.0}


@pytest.mark.parametrize(
    "films",
    [
        [Film(10, "Paper Harbour", 2000, tmdb_id=1), Film(11, "Paper Harbour", 2002, tmdb_id=2)],
        [Film(10, "Paper Harbour", 2001, tmdb_id=1), Film(11, "Paper Harbour", 2001, tmdb_id=2)],
        [Film(10, "Paper-Harbour", 2001, tmdb_id=1), Film(11, "Paper Harbour!", 2001, tmdb_id=2)],
        [Film(10, "Paper Harbour", 2001, tmdb_id=1), Film(11, "Paper Harbour", 2001)],
    ],
    ids=["years either side", "same title", "punctuation", "one without an ID"],
)
def test_different_films_that_fit_equally_well_are_ambiguous(
    tmp_path: Path, films: list[Film]
) -> None:
    load(tmp_path, ("Paper Harbour", 2001))
    with fake_plex(*films) as plex:
        rows = report(tmp_path, plex, "--apply")

        assert plex.writes == []
        assert [row["outcome"] for row in rows] == ["ambiguous", "ambiguous"]
        assert all("several films fit" in row["reason"] for row in rows)
        assert summary(sync(tmp_path, plex, "--apply")) == {"ambiguous": 1}


@pytest.mark.parametrize(
    "film",
    [
        Film(10, "Paper Harbour", 1999, tmdb_id=1),
        Film(10, "Paper Harbour", 2003, tmdb_id=1),
        Film(10, "Paper Harbour", 2002),
        Film(10, "Paper Harbour", None, tmdb_id=1),
        Film(10, "Paper Harbours", 2001, tmdb_id=1),
    ],
    ids=["older remake", "newer remake", "a year out, no ID", "no year", "similar title"],
)
def test_films_that_are_not_safe_matches_are_missing(tmp_path: Path, film: Film) -> None:
    load(tmp_path, ("Paper Harbour", 2001))
    with fake_plex(film) as plex:
        assert summary(sync(tmp_path, plex, "--apply")) == {"missing": 1}
        assert plex.writes == []


def test_the_stricter_of_two_ratings_for_one_film_wins(tmp_path: Path) -> None:
    load(tmp_path, ("Salt Meridian", 2001), ("Salt: Meridian", 2001))
    with fake_plex(Film(10, "Salt Meridian", 2001, tmdb_id=1)) as plex:
        rows = report(tmp_path, plex, "--apply")

        assert {row["letterboxd_link"]: row["outcome"] for row in rows} == {
            link(1): "written",
            link(2): "ambiguous",
        }
        assert len(plex.writes) == 1


@pytest.mark.parametrize(
    "ratings",
    [
        (("Salt: Meridian", 2001), ("Salt - Meridian", 2001)),
        (("Salt Meridian", 2000), ("Salt Meridian", 2002)),
    ],
    ids=["punctuation", "year"],
)
def test_two_ratings_that_tie_for_one_film_write_nothing(
    tmp_path: Path, ratings: tuple[tuple[str, int], tuple[str, int]]
) -> None:
    load(tmp_path, *ratings)
    with fake_plex(Film(10, "Salt Meridian", 2001, tmdb_id=1)) as plex:
        result = sync(tmp_path, plex, "--apply")

        assert summary(result) == {"ambiguous": 2}
        assert plex.writes == []


@pytest.mark.parametrize("policy_order", [(10, 11), (11, 10)])
def test_one_conflicting_copy_stops_every_copy(
    tmp_path: Path, policy_order: tuple[int, int]
) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    first, second = policy_order
    with fake_plex(
        Film(first, "The Glass Orchard", 2001, tmdb_id=5),
        Film(second, "The Glass Orchard", 2001, rating=4, tmdb_id=5),
    ) as plex:
        for args in ([], ["--apply"]):
            assert summary(sync(tmp_path, plex, *args)) == {"conflicting": 1}
        assert plex.writes == []


def test_only_the_copies_that_lack_the_score_are_written(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(
        Film(10, "The Glass Orchard", 2001, rating=7, tmdb_id=5),
        Film(11, "The Glass Orchard", 2001, tmdb_id=5),
    ) as plex:
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert len(plex.writes) == 1
        assert plex.writes[0].startswith("/:/rate?key=11&")


def test_the_next_run_finishes_a_copy_whose_write_failed(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(
        Film(10, "The Glass Orchard", 2001, tmdb_id=5),
        Film(11, "The Glass Orchard", 2001, tmdb_id=5),
    ) as plex:
        plex.failing_writes = {11}
        failed = run(tmp_path, "sync", "--apply", "--report", "report.csv", plex=plex)
        assert failed.returncode == 1
        assert summary(failed) == {"failed": 1}
        assert written(plex) == {10: 7.0}
        assert "refused the request" in (tmp_path / "report.csv").read_text(encoding="utf-8")

        plex.failing_writes = set()
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}
        assert written(plex) == {10: 7.0, 11: 7.0}


def test_a_copy_rated_during_the_run_is_not_overwritten(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(
        Film(10, "The Glass Orchard", 2001, tmdb_id=5),
        Film(11, "The Glass Orchard", 2001, tmdb_id=5),
    ) as plex:
        plex.rated_meanwhile = {11: 4.0}
        assert summary(sync(tmp_path, plex, "--apply")) == {"conflicting": 1}
        assert plex.writes == []


def test_a_mapping_resolves_a_film_that_did_not_match(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(
        Film(10, "Le Verger", 2009, tmdb_id=5), Film(11, "Le Verger", 2009, tmdb_id=5)
    ) as plex:
        assert summary(sync(tmp_path, plex)) == {"missing": 1}

        mapped = run(tmp_path, "map", link(1), "5")
        assert mapped.returncode == 0, mapped.stderr
        load(tmp_path, ("The Glass Orchard", 2001))
        rows = report(tmp_path, plex, "--apply")
        assert [(row["outcome"], row["reason"]) for row in rows] == [
            ("written", "mapped by you")
        ] * 2
        assert written(plex) == {10: 7.0, 11: 7.0}


def test_a_mapping_replaces_the_other_steps_until_removed(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(Film(10, "The Glass Orchard", 2001, tmdb_id=5)) as plex:
        assert run(tmp_path, "map", link(1), "999").returncode == 0
        assert run(tmp_path, "map", link(1), "99").returncode == 0
        rows = report(tmp_path, plex, "--apply")
        assert [(row["outcome"], row["reason"]) for row in rows] == [
            ("missing", "the mapped TMDB ID is not in the library")
        ]
        assert plex.writes == []

        removed = run(tmp_path, "map", link(1), "--remove")
        assert removed.returncode == 0, removed.stderr
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}


def test_a_mapping_beats_an_exact_title(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001), ("Le Verger", 2009))
    with fake_plex(Film(10, "The Glass Orchard", 2001, tmdb_id=5)) as plex:
        assert run(tmp_path, "map", link(2), "5").returncode == 0
        rows = report(tmp_path, plex, "--apply")

        assert {row["letterboxd_link"]: row["outcome"] for row in rows} == {
            link(1): "ambiguous",
            link(2): "written",
        }


@pytest.mark.parametrize(
    "args",
    [
        ["https://boxd.it/unknown", "5"],
        ["https://boxd.it/unknown", "--remove"],
        [link(1), "0"],
        [link(1), "-5"],
        [link(1), "5.5"],
        [link(1), "five"],
        [link(1), "\u0665"],
        [link(1), "99999999999999999999"],
        [link(1)],
        [link(1), "5", "--remove"],
    ],
)
def test_a_bad_mapping_is_one_clear_line(tmp_path: Path, args: list[str]) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    result = run(tmp_path, "map", *args)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("starsplice: ")
    assert result.stderr.count("\n") == 1


def test_a_database_from_the_previous_version_keeps_working(tmp_path: Path) -> None:
    database = tmp_path / "state" / "starsplice.db"
    database.parent.mkdir()
    connection = sqlite3.connect(database)
    with connection:
        connection.execute(
            "CREATE TABLE ratings (uri TEXT PRIMARY KEY, title TEXT NOT NULL,"
            " year INTEGER NOT NULL, score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10)) STRICT"
        )
        connection.execute(
            "INSERT INTO ratings VALUES (?, 'The Glass Orchard', 2001, 7)", [link(1)]
        )
    connection.close()
    with fake_plex(Film(10, "Le Verger", 2009, tmdb_id=5)) as plex:
        assert summary(sync(tmp_path, plex)) == {"missing": 1}
        assert run(tmp_path, "map", link(1), "5").returncode == 0
        assert summary(sync(tmp_path, plex, "--apply")) == {"written": 1}


@pytest.mark.parametrize("apply", [[], ["--apply"]], ids=["preview", "apply"])
def test_the_report_lists_every_rating_copy_and_candidate(tmp_path: Path, apply: list[str]) -> None:
    load(
        tmp_path,
        ("The Glass Orchard", 2001),
        ("Paper Harbour", 2001),
        ("Tin Crown", 2001),
        ("Nowhere, “Quoted”", 2001),
        ("静かな庭", 2001),
    )
    with fake_plex(
        Film(10, "The Glass Orchard", 2001, tmdb_id=5, edition="Theatrical"),
        Film(11, "The Glass Orchard", 2001, rating=7, tmdb_id=5),
        Film(12, "Paper Harbour", 2000, tmdb_id=6),
        Film(13, "Paper Harbour", 2002, tmdb_id=7),
        Film(14, "Tin Crown", 2002, rating=4, tmdb_id=8),
        Film(15, "A Quiet Garden", 2001, original_title="静かな庭"),
    ) as plex:
        result = sync(tmp_path, plex, "--report", "report.csv", *apply)
        with (tmp_path / "report.csv").open(encoding="utf-8", newline="") as file:
            rows = [list(row) for row in csv.reader(file)]
        assert rows[0] == COLUMNS
        assert (tmp_path / "report.csv").stat().st_mode & 0o077 == 0
        outcome = "written" if apply else "to write"
        new = "7" if apply else ""
        glass = [link(1), "The Glass Orchard", "2001", "7", "The Glass Orchard", "2001"]
        paper = [link(2), "Paper Harbour", "2001", "7", "Paper Harbour"]
        crown = [link(3), "Tin Crown", "2001", "7", "Tin Crown"]
        quoted = [link(4), "Nowhere, “Quoted”", "2001", "7"]
        garden = [link(5), "静かな庭", "2001", "7", "A Quiet Garden", "2001"]
        several = "year differs by one, but several films fit"
        differs = "year differs by one; a copy has a rating that was never Starsplice's"
        blank = ["", "", "", "", ""]
        assert {row.pop() for row in rows[1:]} == {"csv"}
        assert sorted(rows[1:]) == sorted(
            [
                [outcome, "same title and year", *glass, "Theatrical", "5", new],
                [outcome, "same title and year", *glass, "", "5", "7"],
                ["ambiguous", several, *paper, "2000", "", "6", ""],
                ["ambiguous", several, *paper, "2002", "", "7", ""],
                ["conflicting", differs, *crown, "2002", "", "8", "4"],
                ["missing", "no film with this title and year", *quoted, *blank],
                [outcome, "original title matches", *garden, "", "", new],
            ]
        )
        for title in ("Glass", "Harbour", "Crown", "Quoted", "Garden", "静か"):
            assert title not in result.stdout + result.stderr
        if not apply:
            assert plex.writes == []
            assert {method for method, _ in plex.requests} == {"GET"}


@pytest.mark.parametrize("path", ["absent/report.csv", "."], ids=["no folder", "a folder"])
def test_a_report_that_cannot_be_written_stops_before_plex_is_written(
    tmp_path: Path, path: str
) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(Film(10, "The Glass Orchard", 2001)) as plex:
        result = run(tmp_path, "sync", "--apply", "--report", path, plex=plex)

        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith("starsplice: can't write the report")
        assert result.stderr.count("\n") == 1
        assert plex.writes == []


@pytest.mark.parametrize("path", ["state/starsplice.db", "ratings.csv"], ids=["state", "export"])
def test_a_report_never_replaces_another_kind_of_file(tmp_path: Path, path: str) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    before = (tmp_path / path).read_bytes()
    with fake_plex(Film(10, "The Glass Orchard", 2001)) as plex:
        result = run(tmp_path, "sync", "--apply", "--report", path, plex=plex)

        assert result.returncode == 1
        assert "isn't a starsplice report" in result.stderr
        assert result.stderr.count("\n") == 1
        assert (tmp_path / path).read_bytes() == before
        assert plex.writes == []


def test_a_report_replaces_an_earlier_report(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    with fake_plex(Film(10, "The Glass Orchard", 2001)) as plex:
        assert [row["outcome"] for row in report(tmp_path, plex)] == ["to write"]
        assert [row["outcome"] for row in report(tmp_path, plex, "--apply")] == ["written"]


def test_a_run_that_stops_leaves_an_earlier_report_alone(tmp_path: Path) -> None:
    load(tmp_path, ("The Glass Orchard", 2001))
    earlier = ",".join(COLUMNS) + "\n"
    (tmp_path / "report.csv").write_text(earlier, encoding="utf-8")
    with fake_plex() as plex:
        plex.refuse = 403
        result = run(tmp_path, "sync", "--report", "report.csv", plex=plex)

        assert result.returncode == 1
        assert "refused the request" in result.stderr
        assert (tmp_path / "report.csv").read_text(encoding="utf-8") == earlier
        assert sorted(path.name for path in tmp_path.iterdir()) == [
            "ratings.csv",
            "report.csv",
            "state",
        ]


def test_empty_fields_send_no_extra_requests(tmp_path: Path) -> None:
    load(tmp_path, *[(f"Invented {number}", 2001) for number in range(20)])
    counts = []
    for size in (1, 40):
        # Half have no rating, original title, edition or TMDB ID. Some have no year.
        films = [
            Film(number, f"Invented {number}", None if number % 7 == 3 else 2001)
            for number in range(size)
        ]
        with fake_plex(*films) as plex:
            report(tmp_path, plex)
            assert not any("/library/metadata/" in path for _, path in plex.requests)
            counts.append(len(plex.requests))
    assert counts[0] == counts[1]


def test_a_write_reads_its_copy_before_and_after_and_nothing_else(tmp_path: Path) -> None:
    load(tmp_path, ("Invented 1", 2001))
    films = [Film(number, f"Invented {number}", 2001) for number in range(20)]
    with fake_plex(*films) as plex:
        sync(tmp_path, plex, "--apply")

        reads = [path for _, path in plex.requests if "/library/metadata/" in path]
        assert len(reads) == 2
        assert all(path.startswith("/library/metadata/1?") for path in reads)
