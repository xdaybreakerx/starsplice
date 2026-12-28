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
| Matching | Exact TMDB ID for RSS. Exact normalised title and year for the CSV. Never a fuzzy or title-only match |
| Several copies | Every copy with the same TMDB ID in the chosen library gets the rating |
| Conflicts | `CONFLICT_POLICY=preserve` (default) keeps a differing Plex rating and reports it. `letterboxd_wins` replaces it |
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

1. **Import** `ratings.csv`. Check the header and each row, report rejected rows and keep the valid ones. Importing the same file again changes nothing.
2. **Poll** the feed every 60 minutes by default. Use the rated films and skip everything else. A missing rating or entry is never a deletion. A failed or malformed response changes no stored rating. Warn when no viewing overlaps the previous poll, because some may have been missed.
3. **Order** competing ratings with one rule: the later of the CSV export time and the feed entry time wins. A changed score on a known feed entry counts from when it was first seen.
4. **Match** films as decided above. Report missing and ambiguous films, keep their ratings and try again on each sync. Accept a user's mapping to a TMDB ID for a film that can't be matched.
5. **Compare** with Plex before every write. An equal rating needs no write. Update a rating Starsplice wrote earlier only if it is still the value it wrote, unless the policy is `letterboxd_wins`.
6. **Verify** each write by reading it back. After a timeout or crash, read Plex before trying again.
7. **Preview** by default. A preview never writes to Plex and never records a rating as applied.
8. **Report** counts of written, unchanged, missing, ambiguous, conflicting and failed ratings, with a CSV or JSON report on request. `status` shows the last successful poll and sync.
9. **Protect privacy.** Routine logs hold no tokens or film titles. There is no telemetry.
10. **Fail closed** on a token plex.tv rejects, an account without access to the server, a shared account on a server that allows access without sign-in, a missing, repeated or non-film library, and a different server or account from the one the database was created for.
11. **Run unattended** with `serve`: one process at a time per database, clean shutdown on SIGTERM, and retries with a limit.
12. **Ship** a non-root container without published ports, with a Compose example. The token comes from a file or an environment variable.

## Won't do in version 1

Web interface, reverse sync, Trakt, clearing ratings, removal reports, watched state, several accounts in one instance, notifications, metrics, hosted service, native cron documentation, and fuzzy matching. TMDB lookup is added only if real match results justify it.

## Limits

- No real ratings, titles from anyone's history, account names, tokens or private addresses in the repository, issues or test data.
- No writes to a real Plex server, public release, image publication or deployment without the owner's separate approval.
- Before version 1: a read-only check on a real library, then one approved write to one film, confirming the score, unchanged watched state and that a second run writes nothing.
- Images for linux/amd64 and linux/arm64.
