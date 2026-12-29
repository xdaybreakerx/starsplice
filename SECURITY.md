# Security

## Report a problem privately

Don't open a public issue. On the [repository page](https://github.com/xdaybreakerx/starsplice), open **Security and quality**, then **Report a vulnerability**. GitHub's private vulnerability reporting shows it only to you and the maintainer.

Leave your token, addresses, ratings and database out of the report. Say which version you use and how to reproduce the problem with invented data.

This is a one-person project, so there is no promised response time.

## What is supported

Only the latest release gets fixes. Update before you report, if you can.

## Optional local secret scanning

The repository includes an optional pre-commit hook for scanning staged changes. Install
pre-commit and Gitleaks, then run `pre-commit install`. The hook uses the `gitleaks`
executable on your `PATH`; CI also scans the repository history.

## What Starsplice does with your Plex token

- It reads the token from `PLEX_TOKEN`, or from the file that `PLEX_TOKEN_FILE` names.
- It sends the token to plex.tv, to identify your account. plex.tv gives back an access token for your server, and Starsplice sends that one to `PLEX_URL`. For the server's owner, the two can be the same.
- It doesn't write either token to the database, the report or the log. It sends neither to Letterboxd. It has no telemetry.
- With an `http://` address in `PLEX_URL`, the token for your server crosses your network unencrypted. Use `https://` if you don't trust the network.

A token file, or a compose file with `PLEX_TOKEN` in it, holds the token as plain text. Keep it private, along with any copies and backups. With `PLEX_TOKEN`, anyone who can inspect the container can read it too. A [token file](docs/installation.md#keep-the-token-in-a-file) avoids that.

## What else is private

The database and reports hold your film ratings. The container publishes no ports, and needs no root or Linux capabilities.
