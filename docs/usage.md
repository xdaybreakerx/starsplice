# Usage

Commands here suit the [quick start](../README.md#quick-start). With the repository's
[compose.yaml](installation.md#keep-the-token-in-a-file), type
`docker compose exec starsplice starsplice …`. From source, type `uv run starsplice …`.

- [Settings](#settings)
- [Keep it up to date](#keep-it-up-to-date)
- [Previews and reports](#previews-and-reports)
- [Which ratings Starsplice may change](#which-ratings-starsplice-may-change)
- [How films are matched](#how-films-are-matched)
- [Films that aren't found](#films-that-arent-found)
- [Which rating counts](#which-rating-counts)
- [Running unattended](#running-unattended)

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `PLEX_URL` | required | Your server's address as Starsplice sees it. |
| `PLEX_TOKEN` | | Your Plex account token. |
| `PLEX_TOKEN_FILE` | | A file holding the token, instead of `PLEX_TOKEN`. |
| `PLEX_LIBRARY` | required | The name of your film library. |
| `LETTERBOXD_USERNAME` | empty | Reads new ratings from your public feed. |
| `APPLY_ENABLED` | `false` | `true` lets `serve` write to Plex. |
| `CONFLICT_POLICY` | `preserve` | Or `letterboxd_wins`. |
| `SYNC_INTERVAL_SECONDS` | `3600` | Seconds between runs, at least 300. |
| `STARSPLICE_DB` | `data/starsplice.db` | The database. The image uses `/data/starsplice.db`. |

Docker Compose also reads `STARSPLICE_USER` and `COMPOSE_FILE` from `.env` for the repository's
[compose.yaml](installation.md#keep-the-token-in-a-file). Settings are read at start, so recreate
or restart the container after a change.

One copy serves one Plex server, film library, account and Letterboxd username. The database
remembers which, and Starsplice refuses to use it with another.

## Keep it up to date

With `LETTERBOXD_USERNAME` set, each run first reads your public RSS feed, so a film you rate in
your diary reaches Plex without a new export. A preview reads the feed too and saves what it read,
but writes nothing to Plex. Check that the username is yours: someone else's would bring their
ratings.

The feed only holds your 10 most recent viewings. It can't show:

- ratings you gave without a diary entry
- edits to entries that have left the feed
- removed ratings or entries

Import a new export for the first two, the same way as the first. Do it too if the log warns that
ratings may have been missed. You can leave Starsplice running. Delete the copy afterwards if you
like:

```sh
docker exec starsplice rm /data/ratings.csv
```

Starsplice never removes a rating. If the feed can't be read, a run carries on with the ratings it
already has and counts as failed.

## Previews and reports

`sync` previews. `sync --apply` writes once, whatever `APPLY_ENABLED` says.

```sh
docker exec starsplice starsplice sync --report /data/report.csv
docker cp starsplice:/data/report.csv .
```

The CSV has a row for each rating, and one more for each extra copy or ambiguous film. It shows the
result, the reason, what Plex has, and in `source` whether the rating came from the `csv` or the
`feed`. A film known only from the feed has no link. `score` and `plex_rating` use Plex's scale of
1 to 10. It works with `--apply` too. It replaces an earlier report, but never any other file.

The report holds your film ratings, so keep it private.

## Which ratings Starsplice may change

Starsplice writes a rating to a film that has none. It also updates a rating it wrote itself, when
your Letterboxd rating changes. It leaves every other rating alone and counts it as `conflicting`:

- You changed a rating in Plex after Starsplice wrote it.
- You cleared a rating in Plex after Starsplice wrote it. It stays cleared.
- Starsplice never wrote the rating, and it differs from Letterboxd.

A rating that already matches is left as it is and counts as `unchanged`. Starsplice still didn't
write it, so it won't update it later.

The report says why. If one copy of a film is conflicting, no copy is written.

To let Letterboxd win instead, set `CONFLICT_POLICY` to `letterboxd_wins`. It replaces those
ratings, including cleared ones, and **Plex keeps no copy of the old rating**. Preview first: the
line `replacing a differing or cleared Plex rating` counts them.

If a write gets no answer, Starsplice reads the film before it tries once more. If a run stops
halfway, run it again. If a `letterboxd_wins` write fails and you switch back to `preserve`, the
rating in Plex is kept.

## How films are matched

Starsplice tries these in order and stops at the first that finds a film:

1. Your own mapping (see below).
2. For a film in your feed, the TMDB ID the feed gives. If it isn't in your library, the film is
   missing, and no title is tried.
3. The same title and year.
4. The same year, ignoring punctuation, symbols and spaces. Plex's original title counts too.
5. The same comparison, with a year that differs by one.

The one-year rule only applies when no film fits in the exact year, and only to films Plex has a
TMDB ID for. A difference of two or more years never matches. The summary counts these matches on
their own line, so check them in the report before writing.

If two different films fit equally well, the rating is ambiguous and nothing is written. If two
ratings from your export lead to one film, the stricter match wins. A tie writes neither.

Every copy of a film with the same TMDB ID gets the rating, such as two editions.

## Films that aren't found

The report shows each film as `missing` or `ambiguous`, with the reason. Most missing films aren't
in your library. Starsplice tries them again on every run, so a film you add later gets its rating.

If a film is there under another title or year, map it. Take its link from the report's
`letterboxd_link` column, and the number in its address on
[themoviedb.org](https://www.themoviedb.org), which Plex must know the film by.

```sh
docker exec starsplice starsplice map https://boxd.it/example 12345
docker exec starsplice starsplice map https://boxd.it/example --remove
```

A mapped film is only looked for by that ID. The mapping is kept when you import again.

## Which rating counts

The latest one. A rating from an export counts from the export time. A diary entry counts from when
it was published. If you change or add its score later, it counts from when Starsplice first saw
that. An older export never replaces a newer one.

An export and a diary entry are the same film if the title and year are exactly equal and nothing
else could be meant. Your mapping joins them too. If the two can't be joined but lead to the same
Plex film, their scores must agree. If they don't, nothing is written, and you can use `map` to say
which film is which. If the latest ratings of one film differ and have the same time, nothing is
written.

## Running unattended

The container runs `serve`, which syncs at once, then every hour. It previews unless
`APPLY_ENABLED` is `true`.

Each run logs one line with the time in UTC and the counts, and problems go to stderr. The log
holds no film titles, tokens, addresses or usernames.

A failed run doesn't stop `serve`. If it can't reach your Plex server or plex.tv, it tries again
after 1, 5 and 15 minutes, then goes back to the usual interval. If Plex goes away while ratings
are being written, the run stops, and the line `not tried` counts what was left.

```sh
docker logs starsplice
docker exec starsplice starsplice status
```

`status` shows whether `serve` is running, the last run and its counts, the last successful sync
and the last successful feed poll. A running `serve` may still be failing, so check the last
success too. It contacts nothing. `status --check`, which the health check uses, fails if `serve`
isn't running, or if no run has succeeded within three intervals.

Only one run, `import` or `map` works on the database at a time. If a command says the database is
in use, try again shortly. If an `import` is going on when a run is due, `serve` skips that run. A
second `serve` on the same database exits. Small lock files beside the database see to that, so
keep it on a local disk, not a network share.
