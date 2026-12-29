# Starsplice

**Rate a film on Letterboxd, see the same rating in Plex.**

[![Verify](https://github.com/xdaybreakerx/starsplice/actions/workflows/verify.yml/badge.svg)](https://github.com/xdaybreakerx/starsplice/actions/workflows/verify.yml)
[![Release](https://img.shields.io/github/v/release/xdaybreakerx/starsplice)](https://github.com/xdaybreakerx/starsplice/releases)
[![Licence](https://img.shields.io/github/license/xdaybreakerx/starsplice)](LICENSE)

## Why

You've rated hundreds of films on Letterboxd. Plex doesn't know about any of them, and rating everything twice is no fun. Starsplice copies your ratings across and keeps them up to date.

## How it works

```text
Letterboxd export (your history) ──┐
                                   ├──▶ Starsplice ──▶ your Plex film library
Letterboxd RSS feed (new ratings) ─┘
```

- Import your Letterboxd export once. After that, new diary ratings arrive from your public feed every hour.
- Films are matched by TMDB ID, or by title and year. Half a star to 5 stars becomes 1 to 10 in Plex.
- It only previews until you turn writes on.
- It keeps ratings you changed or cleared in Plex, and never touches what you've watched.
- It never asks for your Letterboxd password.

It's a small Docker container with no web page and no open ports.

## Quick start

You need Docker and a [Plex token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/).

**1. Start it.** Save this as `compose.yaml`, or paste it into a Portainer or Unraid stack. Fill in your own values.

<!-- quickstart -->
```yaml
services:
  starsplice:
    image: ghcr.io/xdaybreakerx/starsplice:0.1.0
    container_name: starsplice
    restart: unless-stopped
    environment:
      PLEX_URL: "http://192.168.1.10:32400" # not localhost
      PLEX_TOKEN: "your-plex-token"
      PLEX_LIBRARY: "Movies"
      LETTERBOXD_USERNAME: "" # optional, for new ratings
      APPLY_ENABLED: "false" # "false" only previews
    volumes:
      - data:/data
    read_only: true
    tmpfs:
      - /tmp
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true

volumes:
  data:
```

```sh
docker compose up -d
```

The `data` volume is already writable by the container's non-root user, so there are no permissions to set. Keep this file private, as your token gives access to your Plex account.

**2. Check the connection.**

```sh
docker exec starsplice starsplice check
```

**3. Import your history.** Export your data in Letterboxd's settings, unzip it, and put `ratings.csv` on your Docker machine. For `--exported-at`, use the time in the zip file's name.

```sh
docker cp ratings.csv starsplice:/data/
docker exec starsplice starsplice import /data/ratings.csv --exported-at 2026-01-15-09-30-utc
```

**4. Preview.** This writes nothing to Plex.

```sh
docker exec starsplice starsplice sync --report /data/report.csv
docker cp starsplice:/data/report.csv .
```

**5. Turn on writes.** Happy with the report? Plex keeps no rating history, so look first. Then set `APPLY_ENABLED` to `"true"` and run `docker compose up -d` again, or redeploy your stack.

That's it. `docker logs starsplice` shows each run. The feed only holds your latest 10 viewings, so import a fresh export now and then.

## Settings

| Setting | What it does |
| --- | --- |
| `PLEX_URL` | Your server's address, as a container sees it. |
| `PLEX_TOKEN` | Your Plex token. Ratings belong to this account. |
| `PLEX_LIBRARY` | The name of your film library. |
| `LETTERBOXD_USERNAME` | Reads new ratings from your feed. Empty turns that off. |
| `APPLY_ENABLED` | `"true"` writes to Plex. Otherwise it previews. |
| `CONFLICT_POLICY` | `preserve` (default) keeps your Plex changes. `letterboxd_wins` overwrites them. |

[All settings](docs/usage.md#settings)

## Docs

- [Installation](docs/installation.md): token file, Portainer and Unraid folders, building it yourself.
- [Usage](docs/usage.md): matching, fixing missed films, conflicts and reports.
- [Maintenance](docs/maintenance.md): backups, updates, moving and uninstalling.
- [Troubleshooting](docs/troubleshooting.md): what each message means.
- [Security](SECURITY.md) and [specification](docs/SPEC.md).

## Contributing

Issues and pull requests are welcome. Use invented data only, and run `mise run verify` before pushing ([setup](docs/installation.md#run-from-source)).

## Licence

[MIT](LICENSE). The container image also holds [software under other licences](docs/installation.md#licences-in-the-container-image), including GPL software.
