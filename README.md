# Starsplice

Starsplice copies your Letterboxd film ratings to your Plex library. Rate a film on Letterboxd and Plex shows the same score, without rating it twice.

**Status:** early development. Starsplice can check which Plex account it acts as, import a Letterboxd export, preview the matches and write ratings to films that have none in Plex. It hasn't been tried on a real Plex server yet. The RSS feed, unattended runs and the container come later. The [specification](docs/SPEC.md) describes version 1.

## Set up

You need [mise](https://mise.jdx.dev). It installs the other tools. From a clone of this repository:

```sh
mise trust
mise install --locked actionlint gitleaks shellcheck uv zizmor
mise run setup
```

## Run

Set the values listed in `.env.example` in your shell. `PLEX_TOKEN` must be a Plex account token. A server's own access token won't work. The token decides whose ratings change.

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

A film needs the same title and year in Plex. Films that are missing, ambiguous or already rated differently are counted and left alone. Ratings are stored in `data/starsplice.db` unless `STARSPLICE_DB` says otherwise.

## Develop

```sh
mise run fmt      # format the code
mise run check    # formatting, lint, types and tests
mise run verify   # everything CI runs, including the secret scan
```

## Licence

[MIT](LICENSE)
