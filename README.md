# Starsplice

Starsplice copies your Letterboxd film ratings to your Plex library. Rate a film on Letterboxd and Plex shows the same score, without rating it twice.

**Status:** early development. Starsplice can import a Letterboxd export, preview the matches and write ratings to films that have none in Plex. It hasn't been tried on a real Plex server yet. The RSS feed, unattended runs and the container come later. The [specification](docs/SPEC.md) describes version 1.

## Set up

You need [mise](https://mise.jdx.dev). It installs the other tools. From a clone of this repository:

```sh
mise trust
mise install --locked actionlint gitleaks shellcheck uv zizmor
mise run setup
```

## Run

Export your data from Letterboxd's settings and unzip it. Set the values listed in `.env.example` in your shell. `PLEX_TOKEN` decides whose ratings change: they belong to the account the token came from.

```sh
uv run starsplice import path/to/ratings.csv
uv run starsplice sync           # preview, never writes
uv run starsplice sync --apply   # write the ratings
```

A film needs the same title and year in Plex. Films that are missing, ambiguous or already rated differently are counted and left alone. Ratings are stored in `data/starsplice.db` unless `STARSPLICE_DB` says otherwise.

## Develop

```sh
mise run fmt      # format the code
mise run check    # formatting, lint, types and tests
mise run verify   # everything CI runs, including the secret scan
```

## Licence

[MIT](LICENSE)
