# Starsplice specification

Approved 28 December 2026. This replaces the original draft, with the owner's decisions and the findings from real data filled in.

## What and why

Rate films on Letterboxd and see the same personal ratings in a Plex film library, without rating anything twice. A film added to Plex later gets its existing rating automatically. The practical gain is rating-based browsing and smart collections in Plex.

Starsplice is a small, open-source, self-hosted command-line tool and Docker container for homelab users. It has no web interface.

## Decisions

| Topic | Decision |
| --- | --- |
| Direction | Letterboxd to Plex only |
| Sources | The user's exported `ratings.csv` and their public RSS feed. Never a password, cookie, private API or scraped page |
| Target | One Plex server, one film library and one account per instance |
| Account | Ratings belong to the account of the Plex account token. Starsplice identifies it with plex.tv and connects with that account's access token for the server. There is no user switching. `check` shows the account and whether it owns the server or has shared access |
| Scale | Letterboxd 0.5–5 stars become Plex 1–10. Stored as whole half-stars |
| Matching | Exact TMDB ID for RSS. For the CSV, the steps in item 4. Never a similar-title or title-only match |
| Several copies | Every copy with the same TMDB ID in the chosen library gets the rating. The conflict policy covers them together: with `preserve`, a conflict on one copy stops every write |
| Conflicts | `CONFLICT_POLICY=preserve` (default) keeps a rating that was changed or cleared in Plex, or that Starsplice never wrote, and reports it. `letterboxd_wins` replaces it. An empty value means the default, and anything else is refused before any request |
| Writes | Off by default. `sync --apply` allows one run, `APPLY_ENABLED=true` allows unattended runs |
| Removed ratings | Never cleared from Plex |
| Watched state | Never changed |
| Storage | One SQLite file on a persistent volume |
| Licence | MIT |

## What the sources provide

Checked against one real export and two public feeds.

- `ratings.csv` has the columns `Date,Name,Year,Letterboxd URI,Rating` and no TMDB ID. Title and year were unique across the whole export.
- The CSV's film links differ from the links in the diary and the feed, so links can't join the sources. The matched Plex film does.
- Each feed held the 10 most recent viewings. List entries may follow them. Viewings carry a TMDB ID, and a rating if one was given.
- The feed sends no `ETag` or `Last-Modified`.
- Most ratings in the real export had no diary entry, so they can only arrive by CSV.
- A film can have several viewings with different ratings.

The feed is therefore not a complete history. Ratings without a diary entry, edits to old entries, removals and anything missed during a long gap need a new CSV. The documentation must say so.

## Must do

1. **Import** `ratings.csv` with the time it was exported (`--exported-at`: ISO 8601 with a timezone, or the form in the export's zip name). A time without a timezone or in the future is refused. Check the header and each row, report rejected rows and keep the valid ones. A stored rating is replaced only by an export that is as new or newer, and a film absent from a newer export keeps its rating. Importing the same file again changes nothing. Ratings stored without an export time count as older than anything.
2. **Poll** the feed when `LETTERBOXD_USERNAME` is set, before matching, previews included. `serve` polls on each run: every 60 minutes by default, and never set below 5 minutes. An early retry for Plex may poll again, at most three times in one outage. The username may hold only letters, digits and underscores. Requests go only to `https://letterboxd.com`, with a timeout, a size limit and no redirects, and a document with a DOCTYPE is refused. Use the rated films and skip everything else, including lists and TV entries. A malformed entry is skipped and counted. A missing rating or entry is never a deletion. A failed or unreadable response changes no stored rating: the sync carries on with what is stored and exits 1. Each poll is stored whole or not at all. Warn when no viewing overlaps the previous successful poll, because some may have been missed.
3. **Order** competing ratings with one rule: the latest time wins. A CSV rating's time is its export time. A feed entry's time is its publication time, or the time it was first seen if the publication time is still in the future. When a known entry gains a score or changes it, its time becomes the moment that was first seen. If the latest times are equal and the scores differ, the film is ambiguous and nothing is written. A CSV rating and feed entries are one Letterboxd film when the user's mapping of the CSV link names the entries' TMDB ID, or when title and year are exactly equal and neither side has another candidate.
4. **Match** each rating by the first of these steps that finds a film:
    1. The user's mapping of the film's link to a TMDB ID. If that ID isn't in the library, the film is missing.
    2. The feed's TMDB ID, for a film with a feed entry, whichever rating counts. If that ID isn't in the library, the film is missing. No title is tried.
    3. The same normalised title and year.
    4. The same year, and the same title once punctuation, symbols and spaces are removed. Plex's title and original title both count.
    5. The same comparison, with a year that differs by exactly one, for films with a TMDB ID. Count these matches separately.

    Films with different TMDB IDs found by one step are ambiguous. A film without an ID counts on its own. If two films in the CSV lead to one film, the earlier step wins and a tie writes neither. If a film known only from the feed and one in the CSV lead to one film, they are written only if their scores agree, and count once. Otherwise both are ambiguous. Report missing and ambiguous films, keep their ratings and try again on each sync.
5. **Compare** with Plex before every write. Starsplice records one row for each Plex item it writes to, identified by Plex's item key and the film's TMDB ID, which may be absent. A row doesn't apply if either differs. For each copy:
    - A rating equal to the wanted score needs no write. It isn't taken as Starsplice's: no row is created.
    - No rating and no row: write it.
    - A rating equal to the score in its row was written by Starsplice, so it may be updated.
    - If the row is unverified and Plex has the value from before the write, the write never arrived, so it may be written. If that write was replacing a conflict, it is still a conflict.
    - Anything else is a conflict: changed in Plex, cleared in Plex, or never Starsplice's. The report says which.

    Under `preserve`, a conflict in any copy stops every write for that film. Under `letterboxd_wins`, the score is written over any conflict, and the summary counts these ratings in previews and applied runs. It never affects a missing or ambiguous film.
6. **Verify** each write by reading it back. Before the write, save its row with the value Plex had, the new score, the time and "not verified". Mark it verified after the read back. If a write gets no answer, read the item first. If it has the score, the write arrived. If it has the old value, try once more. Any other value is a conflict. If the read or the second write fails, the rating has failed and the next run tries again. An HTTP error status isn't retried.
7. **Preview** by default. A preview never writes to Plex and never changes the record of writes.
8. **Report** counts of written, unchanged, missing, ambiguous, conflicting, failed and not tried ratings, with a CSV or JSON report on request. If Plex can't be reached while writing, after the one retry in item 6, stop: that rating has failed, the rest are not tried and the run has failed. `status` works offline, sends no request and creates no database. It shows whether `serve` is running, the last run with its mode, result and counts, the last successful sync and the last successful feed poll, in UTC with how long ago. A run succeeds when `sync` would exit 0. Only times and counts are stored about runs, previews included. `status --check` fails if `serve` isn't running, or if no run has succeeded within three intervals and `serve` started longer ago than that.
9. **Protect privacy.** Routine logs hold no tokens or film titles. There is no telemetry.
10. **Fail closed** on a token plex.tv rejects, an account without access to the server, a shared account on a server that allows access without sign-in, and a missing, repeated or non-film library. A database belongs to one server, library, Plex account and Letterboxd username. The first `sync --apply` stores the first three before any write. The first successful poll stores the username, in lower case, with the poll. Every later `sync`, previews included, refuses a different one and never prints the IDs or username.
11. **Run unattended** with `serve`:
    - Every setting is checked first. A missing or wrong one stops it with one line and exit status 1.
    - It syncs at once, then every `SYNC_INTERVAL_SECONDS` (default 3600, whole seconds, at least 300) after the run before ends.
    - It writes only when `APPLY_ENABLED=true`. `false`, empty or unset means preview, and anything else is an error. `sync` ignores it and still needs `--apply`.
    - A failed run never ends it. An unexpected error is logged by its type name only.
    - If the Plex server or plex.tv can't be reached, it retries after 1, 5 and 15 minutes, never later than the interval. Then it keeps to the interval until a run succeeds. Letterboxd never causes an early retry.
    - SIGTERM and SIGINT stop it at once with exit status 0. The record of writes in item 6 covers an interrupted write.
    - One `serve` at a time per database. Each run of `sync`, `import` and `map` also takes a second lock. If it's taken, the command exits 1, and `serve` skips that run. The locks are `flock` files beside the database, readable only by their owner.
    - Each run logs one line on stdout with a UTC time, preview or applied, and the counts. Problems go to stderr with a time.
12. **Ship** a container with a Compose example:
    - It runs as a fixed non-root user, `1000:1000`, or as any other user that Compose or Docker names. Nothing runs as root to change who owns files.
    - It publishes no ports. It works with a read-only root filesystem, no capabilities and `no-new-privileges`.
    - The database is under `/data`. If that can't be written, `serve` stops with one line.
    - The health check is `status --check`, and SIGTERM stops it at once.
    - The image holds no tokens, tests or build tools.
    - The token comes from `PLEX_TOKEN`, or from the file that `PLEX_TOKEN_FILE` names, without the space around it. Setting both is an error. A missing, unreadable, empty or oversized file gives one line that never shows its contents. This applies to every command that needs the token.
    - `compose.yaml` uses the published image, pinned to a version. `compose.build.yaml` builds it from a clone instead. The README's quick start is one stack that also works in Portainer and Unraid, with the token in `PLEX_TOKEN` and a named volume for the database. `docs/installation.md` has one with a token file and chosen folders.
13. **Release** by pushing a tag `vX.Y.Z`, which is the owner's approval:
    - The tag must be `v` and the version in `pyproject.toml`, on a commit on `main`. `mise run verify` must pass on that commit first.
    - One image for linux/amd64 and linux/arm64 goes to `ghcr.io/xdaybreakerx/starsplice` as `X.Y.Z`, `X.Y` and `latest`. A pre-release (`X.Y.ZrcN`, `aN`, `bN`) gets only its own version. `X.Y` and `latest` never move back to an older release.
    - A manual run of the workflow is a dry run. It can't publish.
    - No provenance or SBOM attestation. Release notes are generated by GitHub.

## Won't do in version 1

Web interface, reverse sync, Trakt, clearing ratings, removal reports, watched state, several accounts in one instance, notifications, metrics, hosted service, native cron documentation, and fuzzy matching. TMDB lookup is added only if real match results justify it.

## Limits

- No real ratings, titles from anyone's history, account names, tokens or private addresses in the repository, issues or test data.
- No writes to a real Plex server, public release, image publication or deployment without the owner's separate approval.
- Before version 1: a read-only check on a real library, then one approved write to one film, confirming the score, unchanged watched state and that a second run writes nothing.
- Images for linux/amd64 and linux/arm64.
