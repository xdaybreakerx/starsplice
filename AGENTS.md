# Starsplice

Copies personal film ratings from Letterboxd to Plex. [docs/SPEC.md](docs/SPEC.md) is the source of truth. If a request conflicts with it, ask.

## Workflow

Read [.agents/skills/deliver/SKILL.md](.agents/skills/deliver/SKILL.md) for implementation, review and handoff. Default to Assist. Preserve all owner holds.

## Commands

- Set up: `mise trust`, `mise install --locked actionlint gitleaks shellcheck uv zizmor`, `mise run setup`
- While editing: `mise run fmt`, `mise run check`
- Before pushing: `mise run verify`, which CI also runs. It needs Docker, for the container test in `mise run smoke`
- Dependencies: `uv add PACKAGE` or `uv add --dev PACKAGE`. Prefer the standard library.

## See it work

Tests run the installed `starsplice` command. Tests that need Plex use a fake HTTP server on localhost and assert on the requests it received, so real PlexAPI and SQLite code runs. Don't replace PlexAPI with a mock. To try it by hand, use `uv run starsplice` with synthetic files in a temporary folder.

A fake server only proves our side. State plainly when something hasn't been checked against a real Plex server.

## Owner's limits

- Never write to a real Plex server, deploy, publish an image or make the repository public without the owner's approval for that action.
- Never commit or quote real exports, viewing history, account names, tokens or private addresses, including in issues and pull requests. Use invented data in tests.
- Never ask for a Letterboxd password, scrape its pages or change Plex watched state.
