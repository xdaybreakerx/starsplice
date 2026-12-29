# Maintenance

The database holds your ratings, your mappings and a record of what Starsplice wrote. Without that
record, Starsplice treats every rating in Plex as yours and won't update them. So back it up.

Run these from the folder with your `compose.yaml`. In Portainer or Unraid, stop, start and
redeploy the stack in the web page instead.

## Back up

```sh
docker compose stop
docker cp starsplice:/data ./starsplice-backup
docker compose start
```

The backup holds your ratings, so keep it private. A backup doesn't know about ratings written
after it was made. Those may show as conflicting when they next change.

## Restore

Restoring replaces the database, so check that your backup folder has `starsplice.db` in it first.
Set `APPLY_ENABLED` to `"false"` first. `down --volumes` deletes the current data volume.

```sh
docker compose down --volumes
docker compose create
docker run --rm --network none --user 0:0 --volumes-from starsplice \
  -v "$PWD/starsplice-backup:/backup:ro" --entrypoint sh \
  ghcr.io/xdaybreakerx/starsplice:0.1.0 -c 'cp /backup/* /data/ && chown 1000:1000 /data/*'
docker compose start
```

Preview before you turn writes on again. In Portainer, delete the stack with its volume, deploy it
again, stop it, then run the `docker run` command and start it.

**With a `data` folder** (the [token file](installation.md#keep-the-token-in-a-file) or
[own folders](installation.md#portainer-and-unraid-with-your-own-folders) installs), stop it, copy
the folder, and start it again. To restore, rename `data`, copy the backup into its place with
`sudo cp -a`, and check that the container's user still owns it.

## Update

Back up first. Change the version in the `image` line, then:

```sh
docker compose pull
docker compose up -d
```

To go back, put the old version in the `image` line and run the same commands.

If you use the repository's `compose.yaml`, downloading the new one also works, but puts
`APPLY_ENABLED` and `CONFLICT_POLICY` back to their defaults. If you built from a clone, run
`git pull`, then `docker compose up -d --build`.

## Move to another machine

1. [Back up](#back-up), then run `docker compose down` on the old machine and leave it stopped.
2. Copy your `compose.yaml` and the backup to the new machine. Change `PLEX_URL` if it must.
3. [Restore](#restore) there.
4. Preview. Earlier ratings should show as `unchanged`. Then turn writes on.

With a `data` folder, copy the whole folder instead, including `.env` and `secrets`, and give
`data` and the token file back to the container's user with `chown`.

Keep the same server, library, account and username. Never run two copies from copies of one
database. Each would see the other's writes as yours.

## Uninstall

```sh
docker compose down --volumes
docker image rm ghcr.io/xdaybreakerx/starsplice:0.1.0
```

`--volumes` deletes the database. Then delete your `compose.yaml`, backups and reports. With a
`data` folder, delete the folder too. You may need `sudo`. Ratings already in Plex stay there.
[Plex's article](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/)
about tokens says how to make one stop working.
