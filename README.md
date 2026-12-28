# Starsplice

Starsplice copies your Letterboxd film ratings to your Plex library. Rate a film on Letterboxd and Plex shows the same score, without rating it twice.

**Status:** early development. Starsplice can check which Plex account it acts as, import a Letterboxd export, preview the matches and write ratings to films that have none in Plex. `check` and a preview have been tried on a real Plex server. Writes haven't. The RSS feed, unattended runs and the container come later. The [specification](docs/SPEC.md) describes version 1.

## Set up

You need [mise](https://mise.jdx.dev). It installs the other tools. From a clone of this repository:

```sh
mise trust
mise install --locked actionlint gitleaks shellcheck uv zizmor
mise run setup
```

## Run

Set the values listed in `.env.example` in your shell. `PLEX_TOKEN` must be a Plex account token, because plex.tv has to recognise it. The token decides whose ratings change.

Starsplice contacts plex.tv to identify the account. Then it connects to `PLEX_URL` with the access token plex.tv gives that account for your server.

Check the connection first. It shows the server, the library, the account and whether the account owns the server or has shared access. It writes nothing.

```sh
uv run starsplice check
```

If you don't own the server, it must require sign-in from where you run Starsplice. Otherwise Starsplice stops, because ratings could go to the owner's account.

Then export your data from Letterboxd's settings, unzip it, import and sync:

```sh
uv run starsplice import path/to/ratings.csv
uv run starsplice sync           # preview, never writes
uv run starsplice sync --apply   # write the ratings
```

Films that are missing, ambiguous or already rated differently are counted and left alone. Ratings are stored in `data/starsplice.db` unless `STARSPLICE_DB` says otherwise.

## How films are matched

Starsplice tries these in order and stops at the first that finds a film:

1. Your own mapping (see below).
2. The same title and year.
3. The same year, ignoring punctuation, symbols and spaces. Plex's original title counts too.
4. The same comparison, with a year that differs by one.

The one-year rule only applies when no film fits in the exact year, and only to films Plex has a TMDB ID for. A difference of two or more years never matches. The summary counts these matches on their own line, so check them in the report before writing.

If two different films fit equally well, the rating is ambiguous and nothing is written. If two ratings lead to one film, the stricter match wins. A tie writes neither.

Every copy of a film with the same TMDB ID gets the rating, such as two editions. If one copy already has a different rating, none is written.

## Map a film yourself

Give the film's link from `ratings.csv` and its TMDB ID. The mapping is kept when you import again.

```sh
uv run starsplice map https://boxd.it/example 12345
uv run starsplice map https://boxd.it/example --remove
```

A mapped film is only looked for by that ID. If it isn't in your library, the rating is missing.

## See each result

```sh
uv run starsplice sync --report report.csv
```

The CSV file has a row for each rating, and one more for each extra copy or ambiguous film. It shows the result, the reason, and what Plex has. `score` and `plex_rating` use Plex's scale of 1 to 10. It works with `--apply` too. It replaces an earlier report, but never any other file.

**The report holds your personal film ratings.** Don't share it or commit it.

## Develop

```sh
mise run fmt      # format the code
mise run check    # formatting, lint, types and tests
mise run verify   # everything CI runs, including the secret scan
```

## Licence

[MIT](LICENSE)
