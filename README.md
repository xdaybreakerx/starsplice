# Starsplice

Starsplice copies your Letterboxd film ratings to your Plex library. Rate a film on Letterboxd and Plex shows the same score, without rating it twice.

**Status:** early development. The command only reports its version so far. The [specification](docs/SPEC.md) describes what version 1 will do.

## Set up

You need [mise](https://mise.jdx.dev). It installs the other tools. From a clone of this repository:

```sh
mise trust
mise install --locked actionlint gitleaks shellcheck uv zizmor
mise run setup
```

## Run

```sh
uv run starsplice --version
```

## Develop

```sh
mise run fmt      # format the code
mise run check    # formatting, lint, types and tests
mise run verify   # everything CI runs, including the secret scan
```

## Licence

[MIT](LICENSE)
