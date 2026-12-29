# Troubleshooting

See what happened with:

```sh
docker logs starsplice
docker exec starsplice starsplice status
```

With the repository's [compose.yaml](installation.md#keep-the-token-in-a-file), use
`docker compose logs` and `docker compose exec starsplice starsplice status` instead.

## Messages

| Message holds | What to do |
| --- | --- |
| `set PLEX_TOKEN or PLEX_TOKEN_FILE` | Set one of them, not both. |
| `can't read the file named by PLEX_TOKEN_FILE` | Make `secrets/plex_token`, and let the container's user read it. |
| `the file named by PLEX_TOKEN_FILE is empty` | [Save the token again](installation.md#keep-the-token-in-a-file). |
| `has characters a token can't have` | Copy the token again, without quotes or spaces inside it. |
| `plex.tv rejected PLEX_TOKEN` | Get a new token and [replace the old one](installation.md#about-your-plex-token). |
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
| `can't write the database: check the folder's owner` | Give the data folder to the container's user, as in [installation](installation.md#keep-the-token-in-a-file). |
| `can't use the database's folder` | Give the data folder to the container's user, as in [installation](installation.md#keep-the-token-in-a-file). |
| `isn't a database` | [Restore a backup](maintenance.md#restore). |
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
| `APPLY_ENABLED must be true or false` | Fix the value in your compose file. |
| `CONFLICT_POLICY must be preserve or letterboxd_wins` | Fix the value in your compose file. |

Compose itself says `set PLEX_URL in .env` if you use the repository's `compose.yaml` without
filling in `.env`. If Docker says it can't pull the image, check the version in the `image` line.
