# Starsplice

Starsplice copies your Letterboxd film ratings to your Plex library. Rate a film on Letterboxd and Plex shows the same score, without rating it twice.

**Status:** early development. Starsplice can check which Plex account it acts as, import a Letterboxd export, read your public RSS feed, preview the matches, write ratings to Plex and later update the ones it wrote. On one real Plex server, a full export has been imported and written, and nothing but the ratings changed. `serve` has previewed there and read a real feed, but hasn't written to a real server yet. The container has only been tested against a fake Plex server, and no image is published yet. The [specification](docs/SPEC.md) describes version 1.

You can [run it with Docker](#run-it-with-docker) or straight from a clone.

## Run it with Docker

You need Docker with Compose. No image is published yet, so Compose builds one from your clone.

**1. Clone and set up.**

```sh
git clone https://github.com/xdaybreakerx/starsplice.git
cd starsplice
cp .env.example .env
```

In `.env`, set `PLEX_URL`, `PLEX_LIBRARY` and, if you want the feed, `LETTERBOXD_USERNAME`. `PLEX_URL` is your server's address as a container sees it. `localhost` won't work, so use an address such as `http://192.168.1.10:32400`, with your server's own.

**2. Choose the user.** The container runs as user and group `1000:1000`. To use another, set `STARSPLICE_USER` in `.env`. On Unraid that is usually `99:100`.

**3. Make the secret file and the data folder**, before you start anything. The token must be a Plex account token. These commands ask for it without showing it or keeping it in your shell history. Paste it and press Enter.

```sh
mkdir -p data secrets imports
(umask 077; read -rs token; printf '%s\n' "$token" > secrets/plex_token)
```

The user from step 2 must own both, so that the container can write the folder and read the file. Use your own user and group here if they differ:

```sh
sudo chown -R 1000:1000 data secrets/plex_token
```

**4. Build and check the connection.**

```sh
docker compose build
docker compose run --rm starsplice check
```

**5. Import your export.** Copy `ratings.csv` from the unzipped export into `imports`. Use the time in the name of the zip file.

```sh
docker compose run --rm -v "$PWD/imports:/imports:ro" starsplice \
  import /imports/ratings.csv --exported-at 2026-12-28-04-27-utc
```

**6. Preview.** This never writes to Plex.

```sh
docker compose run --rm starsplice sync --report /data/report.csv
```

Read the counts and `data/report.csv`. The report holds your personal film ratings.

**7. Start it.** It previews every hour and writes nothing.

```sh
docker compose up -d
docker compose logs -f
docker compose exec starsplice starsplice status
```

**8. Turn on writes.** When the preview is right, change `APPLY_ENABLED` to `"true"` in `compose.yaml`. Then run `docker compose up -d` again.

`CONFLICT_POLICY` is also in `compose.yaml`. See [which ratings Starsplice may change](#which-ratings-starsplice-may-change) before you change it.

**Back up `data`.** It holds the database. Stop the container, copy the folder somewhere private outside the clone, and start it again:

```sh
docker compose stop
sudo cp -a data ~/starsplice-data-$(date +%F)
docker compose start
```

**Update** with `git pull` and `docker compose up -d --build`. After you change `.env` or the token, run `docker compose up -d --force-recreate`.

The rest of this page shows commands as `uv run starsplice …`. With Docker, type `docker compose run --rm starsplice …` instead.

## Set up

This is for running without Docker. You need [mise](https://mise.jdx.dev). It installs the other tools. From a clone of this repository:

```sh
mise trust
mise install --locked actionlint gitleaks shellcheck uv zizmor
mise run setup
```

## Run

Set the values listed in `.env.example` in your shell. `PLEX_TOKEN` must be a Plex account token, because plex.tv has to recognise it. The token decides whose ratings change. Instead of `PLEX_TOKEN`, you can set `PLEX_TOKEN_FILE` to a file that holds it. Setting both is an error.

Starsplice contacts plex.tv to identify the account. Then it connects to `PLEX_URL` with the access token plex.tv gives that account for your server.

Check the connection first. It shows the server, the library, the account and whether the account owns the server or has shared access. It writes nothing.

```sh
uv run starsplice check
```

If you don't own the server, it must require sign-in from where you run Starsplice. Otherwise Starsplice stops, because ratings could go to the owner's account.

Then export your data from Letterboxd's settings, unzip it, import and sync:

```sh
uv run starsplice import path/to/ratings.csv --exported-at 2026-12-28-04-27-utc
uv run starsplice sync           # preview, never writes
uv run starsplice sync --apply   # write the ratings
```

`--exported-at` says when the export was made. The time is in the name of the zip file Letterboxd gave you. You can also write it with a timezone, such as `2026-12-28T17:27+13:00`.

Films that are missing or ambiguous are counted and left alone.

## Run it unattended

```sh
uv run starsplice serve
```

`serve` syncs at once, then every hour. Set `SYNC_INTERVAL_SECONDS` to change that. The least is 300, so that Letterboxd isn't asked too often. It stops on Ctrl-C or SIGTERM.

**It only previews unless you turn writes on.** Check a preview and its report first. Then set `APPLY_ENABLED=true` and start `serve` again. `sync` ignores this setting and still needs `--apply`.

Each run logs one line with the time in UTC and the counts. Problems go to stderr. The log holds no film titles, tokens, addresses or usernames.

A failed run doesn't stop `serve`. If it can't reach your Plex server or plex.tv, it tries again after 1, 5 and 15 minutes, then goes back to the usual interval. If Plex goes away while ratings are being written, the run stops. The summary line `not tried` counts what was left.

Settings are read when `serve` starts. Restart it after you change one.

### See how it's doing

Run this from the same folder, or with the same `STARSPLICE_DB`:

```sh
uv run starsplice status
```

It shows whether `serve` is running, the last run and its counts, the last successful sync and the last successful feed poll. A running `serve` may still be failing, so check the last success too. `status` contacts nothing.

`uv run starsplice status --check` is for health checks. It exits with status 1 if `serve` isn't running, or if no run has succeeded within three intervals.

### Import while it runs

Run `import` or `map` as usual, with `serve` still running. The next run uses the new ratings. If a run is going on, the command says to try again shortly. If an `import` is going on when a run is due, `serve` skips that run.

Only one run, `import` or `map` works on the database at a time. A second `serve` on it exits. Small lock files beside the database see to that. Keep the database on a local disk, because locks may not work on a network share.

## Which ratings Starsplice may change

Starsplice writes a rating to a film that has none. It also updates a rating it wrote itself, when your Letterboxd rating changes.

It leaves every other rating alone and reports it as conflicting:

- You changed a rating in Plex after Starsplice wrote it.
- You cleared a rating in Plex after Starsplice wrote it. It stays cleared.
- Starsplice never wrote the rating, even if it once matched your Letterboxd rating.

The report says which of these it is. If one copy of a film is conflicting, no copy is written.

If you want Letterboxd to win instead, set `CONFLICT_POLICY=letterboxd_wins`. It replaces those ratings, including cleared ones. Preview first: the summary line `replacing a differing or cleared Plex rating` counts them. Plex keeps no copy of the old rating. The default is `preserve`, and an empty value means the same. Any other value stops the run.

If a write gets no answer, Starsplice reads the film before it tries once more. If a run stops halfway, run it again.

If a `letterboxd_wins` write fails and you switch back to `preserve`, the rating in Plex is kept.

## Keep the database

Ratings and a record of every write are stored in `data/starsplice.db` unless `STARSPLICE_DB` says otherwise. Keep this file and back it up. Without it, Starsplice no longer knows which ratings are its own. It then treats every rating in Plex as yours, and won't update them.

A database belongs to one Plex server, library, account and Letterboxd username. Starsplice refuses to use it with another. To use another, set `STARSPLICE_DB` to a new file.

## Read new ratings from the feed

Set `LETTERBOXD_USERNAME` to your Letterboxd username. Then `sync` reads your public RSS feed first, so a film you rate in your diary reaches Plex without a new export. A preview reads the feed too, and saves what it read in the database. It still writes nothing to Plex. Check the username and the preview: a wrong username that exists would store someone else's ratings.

If the feed can't be read, `sync` carries on with the ratings it already has and exits with status 1.

The feed only holds your 10 most recent viewings. It can't show:

- ratings you gave without a diary entry
- edits to entries that have left the feed
- removed ratings or entries

Import a new export for the first two. Starsplice never removes a rating. If it warns that ratings may have been missed, import a new export to fill the gap.

## Which rating counts

The latest one. A rating from an export counts from the export time. A diary entry counts from when it was published. If you change or add its score later, it counts from when Starsplice first saw that. An older export never replaces a newer one.

An export and a diary entry are the same film if the title and year are exactly equal and nothing else could be meant. Your mapping joins them too. If the two can't be joined but lead to the same Plex film, their scores must agree. If they don't, nothing is written, and you can use `map` to say which film is which. If the latest ratings of one film differ and have the same time, nothing is written.

## How films are matched

Starsplice tries these in order and stops at the first that finds a film:

1. Your own mapping (see below).
2. For a film in your feed, the TMDB ID the feed gives. If it isn't in your library, the film is missing, and no title is tried.
3. The same title and year.
4. The same year, ignoring punctuation, symbols and spaces. Plex's original title counts too.
5. The same comparison, with a year that differs by one.

The one-year rule only applies when no film fits in the exact year, and only to films Plex has a TMDB ID for. A difference of two or more years never matches. The summary counts these matches on their own line, so check them in the report before writing.

If two different films fit equally well, the rating is ambiguous and nothing is written. If two ratings from your export lead to one film, the stricter match wins. A tie writes neither.

Every copy of a film with the same TMDB ID gets the rating, such as two editions. If one copy has a conflicting rating, none is written, unless the policy is `letterboxd_wins`.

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

The CSV file has a row for each rating, and one more for each extra copy or ambiguous film. It shows the result, the reason, what Plex has, and in `source` whether the rating came from the `csv` or the `feed`. A film known only from the feed has no link. `score` and `plex_rating` use Plex's scale of 1 to 10. It works with `--apply` too. It replaces an earlier report, but never any other file.

**The report holds your personal film ratings.** Don't share it or commit it.

## Develop

```sh
mise run fmt      # format the code
mise run check    # formatting, lint, types and tests
mise run verify   # everything CI runs, including the secret scan and the container test
```

`verify` needs Docker. `mise run smoke` runs only the container test.

## Licence

[MIT](LICENSE)
