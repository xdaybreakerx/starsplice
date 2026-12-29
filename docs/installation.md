# Installation

The [quick start](../README.md#quick-start) suits most people. This page has the other ways to
install Starsplice.

- [Keep the token in a file](#keep-the-token-in-a-file)
- [Portainer and Unraid with your own folders](#portainer-and-unraid-with-your-own-folders)
- [Build the image yourself](#build-the-image-yourself)
- [Run from source](#run-from-source)
- [About your Plex token](#about-your-plex-token)
- [Licences in the container image](#licences-in-the-container-image)

## Keep the token in a file

With `PLEX_TOKEN`, anyone who can read your compose file or inspect the container can see the
token. The repository's [compose.yaml](../compose.yaml) reads it from a file instead. It keeps the
database in a `data` folder beside it.

**1. Get the two files.**

```sh
mkdir starsplice && cd starsplice
curl -fsSLO https://raw.githubusercontent.com/xdaybreakerx/starsplice/v0.1.0/compose.yaml
curl -fsSL -o .env https://raw.githubusercontent.com/xdaybreakerx/starsplice/v0.1.0/.env.example
```

In `.env`, set `PLEX_URL`, `PLEX_LIBRARY` and, if you want the feed, `LETTERBOXD_USERNAME`.
`PLEX_URL` is your server's address as a container sees it, so not `localhost`.

**2. Choose the user.** The container runs as user and group `1000:1000`. To use another, set
`STARSPLICE_USER` in `.env`. On Unraid that is usually `99:100`.

**3. Save your token.** These commands ask for it without showing it or keeping it in your shell
history. Paste it and press Enter.

```sh
mkdir -p data secrets imports
(umask 077; read -rs token; printf '%s\n' "$token" > secrets/plex_token)
```

The user from step 2 must own the data folder and the token file. Use your own numbers if they
differ:

```sh
sudo chown -R 1000:1000 data secrets/plex_token
```

**4. Check, import and preview.** Copy `ratings.csv` into `imports`.

```sh
docker compose run --rm starsplice check
docker compose run --rm -v "$PWD/imports:/imports:ro" starsplice \
  import /imports/ratings.csv --exported-at 2026-01-15-09-30-utc
docker compose run --rm starsplice sync --report /data/report.csv
docker compose up -d
```

Only the user from step 2 can read `data/report.csv`, so you may need `sudo`.

**5. Turn on writes** once the preview is right. Set `APPLY_ENABLED` to `"true"` in
`compose.yaml`, then run `docker compose up -d`.

In the other docs, use `docker compose exec starsplice starsplice …` where they say
`docker exec starsplice starsplice …`.

## Portainer and Unraid with your own folders

Use this if you want the database in a folder you choose, such as Unraid's `appdata`, and the token
in a file. On the server, make both first. Paste your token when the second line waits, and press
Enter.

```sh
mkdir -p /mnt/user/appdata/starsplice/data && cd /mnt/user/appdata/starsplice
(umask 077; read -rs token; printf '%s\n' "$token" > plex_token)
chown -R 99:100 data plex_token
```

Then add this as a stack, with your own address, library, username and folder. The paths must be
absolute.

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

Then follow the [quick start](../README.md#quick-start) from step 2.

To bring a database from another install, stop the old container and leave it stopped. Copy what is
inside its `data` folder into the new one and run the `chown` line again. Keep the same server,
library, account and username. Start with writes off and check that the preview shows your earlier
ratings as `unchanged`.

## Build the image yourself

```sh
git clone https://github.com/xdaybreakerx/starsplice.git && cd starsplice
cp .env.example .env
```

Add the line `COMPOSE_FILE=compose.yaml:compose.build.yaml` to `.env`, then follow
[Keep the token in a file](#keep-the-token-in-a-file) from step 2. Run `docker compose build`
before step 4.

For the quick start or a stack, build in the clone on the server instead, under the name the
`image` line uses:

```sh
docker build -t ghcr.io/xdaybreakerx/starsplice:0.1.0 .
```

## Run from source

You need [mise](https://mise.jdx.dev). It installs the other tools. From a clone of this
repository:

```sh
mise trust
mise install --locked actionlint gitleaks shellcheck uv zizmor
mise run setup
```

Set the values from [.env.example](../.env.example) in your shell. Then:

```sh
uv run starsplice check
uv run starsplice import path/to/ratings.csv --exported-at 2026-01-15-09-30-utc
uv run starsplice sync           # preview, never writes
uv run starsplice sync --apply   # write the ratings
uv run starsplice serve          # sync every hour
```

For development:

```sh
mise run fmt      # format the code
mise run check    # formatting, lint, types and tests
mise run verify   # everything CI runs, including the secret scan and the container test
```

`verify` needs Docker. `mise run smoke` runs only the container test.

## About your Plex token

Plex explains how to find one in
[Finding an authentication token / X-Plex-Token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/).
It must be a Plex account token, because plex.tv has to recognise it. Ratings belong to that
account.

- Plex calls the token from that method temporary. If plex.tv rejects it later, get a new one.
- If you don't own the server, that method may give a token plex.tv doesn't accept. The server
  must also require sign-in from where Starsplice runs, or ratings could go to the owner's account.
  Starsplice stops if it doesn't.

To replace a token in `PLEX_TOKEN`, edit the compose file and run `docker compose up -d`. To
replace a token file, save it again as in step 3 (you may need to delete the old one with `sudo`
first), then run `docker compose up -d --force-recreate`.

Set `PLEX_TOKEN` or `PLEX_TOKEN_FILE`, never both. [Security](../SECURITY.md) says what Starsplice
does with the token.

## Licences in the container image

Starsplice is [MIT](../LICENSE) licensed. The image also holds other software under its own
licences, among them Python and Debian packages. Their licence texts are inside the image, under
`/usr/share/doc`, `/usr/local/lib/python3.15` and `/app/.venv`. Some of it is under the GPL. The
source of the Debian packages is at [snapshot.debian.org](https://snapshot.debian.org), and
`dpkg-query -W` in the image lists their versions. The source of Python is at
[python.org](https://www.python.org/downloads/source/).
