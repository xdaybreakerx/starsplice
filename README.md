# Starsplice

Starsplice copies your Letterboxd film ratings to your Plex library. Rate a film on Letterboxd and Plex shows the same score, without rating it twice.

It is a small command-line tool that runs in Docker. It has no web interface and publishes no ports.

## What it does, and its limits

- It reads two things: the `ratings.csv` you export from Letterboxd, and your public RSS feed. It never asks for your Letterboxd password or scrapes its pages.
- It copies one way, from Letterboxd to Plex. Half a star to 5 stars becomes 1 to 10.
- One copy of Starsplice serves one Plex server, one film library and one account. Ratings belong to the account whose token you give it.
- It only previews until you turn writes on.
- It keeps a rating that you changed or cleared in Plex, unless you tell it otherwise. It never removes a rating or changes what you've watched.
- **The feed is not your whole history.** It holds your 10 most recent viewings. Ratings without a diary entry, edits to old entries and anything missed while it was off may only arrive with a new export.
- Films are matched by TMDB ID, or by title and year. Some won't be found, and you can map those by hand.

It has been used on one real Plex server, on Linux amd64. It hasn't been tried with a shared account, or on a real Unraid or Portainer.

<!-- pre-release: remove this block after the first release -->
> **Until the first release:** there is no published image or `v0.1.0` tag yet, so build it yourself. In step 1, run `git clone https://github.com/xdaybreakerx/starsplice.git && cd starsplice && cp .env.example .env` instead, and add the line `COMPOSE_FILE=compose.yaml:compose.build.yaml` to `.env`. In step 4, run `docker compose build` first. For Portainer or Unraid, build in the clone with `docker build -t ghcr.io/xdaybreakerx/starsplice:0.1.0 .` on the server.
<!-- end pre-release -->

## Install

You need Docker with Compose. For Portainer or Unraid's web pages, see [Portainer and Unraid](#portainer-and-unraid).

**1. Get the two files.**

```sh
mkdir starsplice && cd starsplice
curl -fsSLO https://raw.githubusercontent.com/xdaybreakerx/starsplice/v0.1.0/compose.yaml
curl -fsSL -o .env https://raw.githubusercontent.com/xdaybreakerx/starsplice/v0.1.0/.env.example
```

In `.env`, set `PLEX_URL`, `PLEX_LIBRARY` and, if you want the feed, `LETTERBOXD_USERNAME`. `PLEX_URL` is your server's address as a container sees it. `localhost` won't work, so use an address such as `http://192.168.1.10:32400`, with your server's own.

**2. Choose the user.** The container runs as user and group `1000:1000`. To use another, set `STARSPLICE_USER` in `.env`. On Unraid that is usually `99:100`.

**3. Save your Plex token.** You need a token for your Plex account. Plex explains how to find one in [Finding an authentication token / X-Plex-Token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/). Plex calls the token from that method temporary. If Starsplice later says plex.tv rejected it, get a new one and [replace it](#updating). If you don't own the server, that method may give a token plex.tv doesn't accept.

A token gives access to your Plex account. Don't share it. These commands ask for it without showing it or keeping it in your shell history. Paste it and press Enter.

```sh
mkdir -p data secrets imports
(umask 077; read -rs token; printf '%s\n' "$token" > secrets/plex_token)
```

The user from step 2 must own the data folder and the token file. Use your own numbers here if they differ:

```sh
sudo chown -R 1000:1000 data secrets/plex_token
```

**4. Check the connection.** This writes nothing.

```sh
docker compose run --rm starsplice check
```

It shows your server, library and account.

## First import

In Letterboxd's settings, export your data. Unzip it and copy `ratings.csv` into `imports`. `--exported-at` is the time in the name of the zip file.

```sh
docker compose run --rm -v "$PWD/imports:/imports:ro" starsplice \
  import /imports/ratings.csv --exported-at 2026-01-15-09-30-utc
```

## Preview

A preview never writes to Plex.

```sh
docker compose run --rm starsplice sync --report /data/report.csv
```

Read the counts and `data/report.csv`. The report has a row for each rating, with its result and reason. It holds your personal film ratings, so don't share it. Only the user from step 2 can read it, so you may need `sudo`.

Then start it. It previews every hour and writes nothing.

```sh
docker compose up -d
docker compose logs -f
docker compose exec starsplice starsplice status
```

## Turn on writes

Plex keeps no history of ratings, so check the preview first. When it is right, change `APPLY_ENABLED` to `"true"` in `compose.yaml`, then:

```sh
docker compose up -d
```

To write once by hand instead, run `docker compose run --rm starsplice sync --apply`.

## Keep it up to date

New diary ratings arrive by themselves if you set `LETTERBOXD_USERNAME`.

Import a new export now and then, the same way as the first one. Ratings you give without a diary entry may never reach the feed. Do it too if the log warns that ratings may have been missed. `serve` can keep running. The next run uses the new ratings.

## Conflicts

Starsplice writes a rating to a film that has none, and updates ratings it wrote itself. It leaves these alone and counts them as `conflicting`:

- a rating you changed in Plex after Starsplice wrote it
- a rating you cleared in Plex after Starsplice wrote it
- a rating Starsplice never wrote, if it differs from Letterboxd

The report says which. If you want Letterboxd to win, set `CONFLICT_POLICY` to `letterboxd_wins` in `compose.yaml`. **It replaces those ratings, and Plex keeps no copy of them.** Preview first, and read the line `replacing a differing or cleared Plex rating`. [More about this](docs/REFERENCE.md#which-ratings-starsplice-may-change).

## Films that aren't found

The report shows each film as `missing` or `ambiguous`, with the reason. Most missing films aren't in your library. Starsplice tries them again on every run, so a film you add later gets its rating.

If a film is there under another title or year, map it. Take its link from the `letterboxd_link` column and the number in its address on [themoviedb.org](https://www.themoviedb.org), which Plex must know the film by.

```sh
docker compose run --rm starsplice map https://boxd.it/example 12345
docker compose run --rm starsplice map https://boxd.it/example --remove
```

## Backup and restore

`data` holds the database: your ratings, your mappings and a record of what Starsplice wrote. Without the record, it treats every rating in Plex as yours and won't update them.

To back up, stop it, copy the folder somewhere private, and start it again:

```sh
docker compose stop
sudo cp -a data ~/starsplice-data-$(date +%F)
docker compose start
```

To restore, put a backup in place of `data`. Use the name of your backup. Then preview before anything else.

```sh
docker compose stop
sudo mv data data.old
sudo cp -a ~/starsplice-data-2026-12-28 data
docker compose run --rm starsplice sync --report /data/report.csv
docker compose start
```

A backup doesn't know about ratings written after it was made. Those may show as conflicting when they next change.

## Updating

Back up `data` first. In `compose.yaml`, change the version in the `image` line to the new one, then:

```sh
docker compose pull
docker compose up -d
```

Downloading the new `compose.yaml` also works, but puts `APPLY_ENABLED` and `CONFLICT_POLICY` back to their defaults. If you built from a clone, run `git pull` and `docker compose up -d --build`.

To go back, put the old version in the `image` line and run the same commands.

After you change `.env` or the token file, run `docker compose up -d --force-recreate`. To replace the token, repeat the second command in step 3 first. You may need `sudo rm secrets/plex_token` before it.

## Move to another machine

1. Stop it on the old machine with `docker compose down`, and leave it stopped.
2. Copy the whole folder, keeping `.env`, `compose.yaml`, `data` and `secrets`. Keep the copy private.
3. On the new machine, run the `chown` command from step 3. Change `PLEX_URL` in `.env` if it must.
4. Preview. Then run `docker compose up -d`.

Never run two copies from copies of one database. Each would see the other's writes as yours.

## Uninstall

```sh
docker compose down
docker image rm ghcr.io/xdaybreakerx/starsplice:0.1.0
```

Then delete the folder. It holds your token, your ratings and the database, so you may need `sudo`. Ratings already in Plex stay there. The same Plex article as in step 3 says how to make a token stop working.

## Troubleshooting

See what happened with `docker compose logs` and `docker compose exec starsplice starsplice status`. Starsplice's messages say what to check:

| Message holds | What to do |
| --- | --- |
| `can't read the file named by PLEX_TOKEN_FILE` | Make `secrets/plex_token`, and let the user from step 2 read it. |
| `the file named by PLEX_TOKEN_FILE is empty` | Save the token again, as in step 3. |
| `has characters a token can't have` | Copy the token again, without quotes or spaces inside it. |
| `plex.tv rejected PLEX_TOKEN` | Get a new token and [replace the old one](#updating). |
| `can't reach plex.tv` | Check the internet connection. Starsplice needs plex.tv on every run. |
| `can't reach the Plex server` | Check `PLEX_URL` from the container's side. `localhost` means the container itself. |
| `PLEX_URL doesn't answer like a Plex server` | Check the address and port. |
| `this account has no access to this server` | Use the token of an account that has access. |
| `plex.tv gave no access token for this server` | Try again later. |
| `the Plex server rejected the access token from plex.tv` | Check that the account still has access. |
| `this server allows access without sign-in` | You don't own this server. Ask its owner to require sign-in for your network. |
| `no library named PLEX_LIBRARY` | Set `PLEX_LIBRARY` to the library's name in Plex. |
| `more than one library is named PLEX_LIBRARY` | Rename all but one in Plex. |
| `PLEX_LIBRARY is not a film library` | Name a film library. |
| `this database belongs to a different` | You changed server, library, account or username. Use a new data folder. |
| `can't write the database: check the folder's owner` | Run the `chown` command from step 3. |
| `can't use the database's folder` | Run the `chown` command from step 3. |
| `isn't a database` | Restore `data` from a backup. |
| `serve is already running on this database` | Only one container may use a data folder. |
| `another starsplice command is using the database` | Try again in a moment. |
| `there is no database yet` | Run a preview first. |
| `no run has succeeded within three intervals` | The container is unhealthy. Read the logs. |
| `this is not a Letterboxd ratings.csv` | Use `ratings.csv`, not another file from the export. |
| `give --exported-at` | Add the time from the zip file's name. |
| `Letterboxd has no feed for this user` | Check `LETTERBOXD_USERNAME`. |
| `Letterboxd refused the request` | Wait. It tries again on the next run. |
| `can't reach Letterboxd` | Check the internet connection. |
| `some ratings may have been missed` | Import a new export. |
| `APPLY_ENABLED must be true or false` | Fix the value in `compose.yaml`. |
| `CONFLICT_POLICY must be preserve or letterboxd_wins` | Fix the value in `compose.yaml`. |

`set PLEX_URL in .env` comes from Compose: fill in `.env`. If Docker says it can't pull the image, check the version in the `image` line.

## Portainer and Unraid

This stack is tested in Docker against a fake Plex server. **It hasn't been tried on a real Unraid or Portainer.**

On the server, make the folder and the token file first. In a terminal, run this, paste the token and press Enter:

```sh
mkdir -p /mnt/user/appdata/starsplice/data && cd /mnt/user/appdata/starsplice
(umask 077; read -rs token; printf '%s\n' "$token" > plex_token)
```

[Step 3](#install) says where to find it. Then give both to the container's user:

```sh
chown -R 99:100 data plex_token
```

Then add this as a stack, with your own address, library, username and folder. It needs absolute paths.

<!-- stack -->
```yaml
services:
  starsplice:
    image: ghcr.io/xdaybreakerx/starsplice:0.1.0
    container_name: starsplice
    user: "99:100"
    restart: unless-stopped
    environment:
      PLEX_URL: "http://192.168.1.10:32400"
      PLEX_LIBRARY: "Movies"
      PLEX_TOKEN_FILE: /run/secrets/plex_token
      LETTERBOXD_USERNAME: ""
      CONFLICT_POLICY: preserve
      APPLY_ENABLED: "false"
    secrets:
      - plex_token
    volumes:
      - /mnt/user/appdata/starsplice/data:/data
    read_only: true
    tmpfs:
      - /tmp
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true

secrets:
  plex_token:
    file: /mnt/user/appdata/starsplice/plex_token
```

Run commands in the running container. To import, put `ratings.csv` in the data folder, and delete it afterwards:

```sh
docker exec starsplice starsplice check
docker exec starsplice starsplice import /data/ratings.csv --exported-at 2026-01-15-09-30-utc
docker exec starsplice starsplice sync --report /data/report.csv
```

Turn on writes by setting `APPLY_ENABLED` to `"true"` in the stack and deploying it again.

**To move an existing data folder here,** stop the old container and leave it stopped. Copy what is inside its `data` folder into the new one and run the `chown` line above. Keep the same server, library, account and username. Start with writes off and check that the preview shows your earlier ratings as `unchanged`.

## More

- [Reference](docs/REFERENCE.md): how films are matched, which rating counts, `serve` settings, and running without Docker.
- [Security](SECURITY.md): what Starsplice does with your token, and how to report a problem.
- [Releases](https://github.com/xdaybreakerx/starsplice/releases): what changed.
- [Specification](docs/SPEC.md)

## Develop

```sh
mise run fmt      # format the code
mise run check    # formatting, lint, types and tests
mise run verify   # everything CI runs, including the secret scan and the container test
```

Set up as in [running without Docker](docs/REFERENCE.md#run-without-docker). `verify` needs Docker. `mise run smoke` runs only the container test.

## Licence

[MIT](LICENSE). The image also holds other software under its own licences, among them Python and Debian packages. Their licence texts are inside the image, under `/usr/share/doc`, `/usr/local/lib/python3.15` and `/app/.venv`. Some of it is under the GPL. The source of the Debian packages is at [snapshot.debian.org](https://snapshot.debian.org), and `dpkg-query -W` in the image lists their versions. The source of Python is at [python.org](https://www.python.org/downloads/source/).
