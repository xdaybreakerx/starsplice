# Releasing

For the owner. Pushing a tag `vX.Y.Z` publishes the image to `ghcr.io/xdaybreakerx/starsplice`. That push is the approval, so only push a tag when you mean to publish.

A tag publishes `X.Y.Z`, `X.Y` and `latest`. A pre-release, such as `v1.0.0rc1`, publishes only its own version. A fix for an older line doesn't move `latest`.

## Before the first release, once

Do these in order.

1. Read the list of what becomes visible: all history, issues, pull requests, comments, their edit history and the Actions logs. Making a repository public shows all of it.
2. Make the repository public: **Settings**, **General**, **Danger Zone**, **Change visibility**.
3. Turn on private reporting: **Settings**, **Advanced Security** (under **Security and quality**), **Private vulnerability reporting**, **Enable**. Check that the **Security** tab offers **Report a vulnerability**.
4. Protect release tags: **Settings**, **Rules**, **Rulesets**, **New tag ruleset**. Target `v*`, restrict creations, updates and deletions, and let only yourself bypass it.
5. Under **Settings**, **Actions**, **General**, require approval for workflows from all outside contributors.
6. Make the dry run: **Actions**, **Release**, **Run workflow** on `main`. It does everything except push. Fix what fails before you tag.

## Each release

1. In a pull request, set the version in `pyproject.toml`, run `uv lock`, and put the same version in `compose.yaml` and `README.md`. A test fails if one is missed. For the first release, `0.1.0` is already set. Remove the block marked `pre-release` in `README.md`.
2. Merge it, and make the dry run on `main`. Until the tag is published, `main` names an image that doesn't exist, so tag soon.
3. Tag the commit on `main` and push the one tag:

   ```sh
   git switch main && git pull
   git tag -a v0.1.0 -m v0.1.0
   git push origin v0.1.0
   ```

4. Watch the **Release** run. Its summary shows the digest. Push no other tag until it has finished.
5. The first time only: open the package from the repository page or your profile's **Packages**. Check that it is linked to this repository. A new package is private, so under **Package settings**, **Change visibility**, choose **Public**. This can't be undone.
6. Pull it by digest without logging in, and check the version and both platforms:

   ```sh
   docker logout ghcr.io
   docker pull ghcr.io/xdaybreakerx/starsplice@sha256:DIGEST
   docker run --rm ghcr.io/xdaybreakerx/starsplice@sha256:DIGEST --version
   docker buildx imagetools inspect ghcr.io/xdaybreakerx/starsplice@sha256:DIGEST
   ```

7. Make the release notes from the merged pull requests:

   ```sh
   gh release create v0.1.0 --verify-tag --generate-notes
   ```

## If a run fails

Nothing is published unless the push step succeeds. If the failure had nothing to do with the code, use **Re-run all jobs**, so that the tags are worked out again. Don't re-run an old release after a newer one is out without doing that. If the code is wrong, fix it on `main` and release the next patch version. Don't move a tag.

## Roll back

Users go back by putting the old version in the `image` line of `compose.yaml`.

To move `latest` back, log in to `ghcr.io` with a token that may write packages, then point it at the old digest. Move `X.Y` the same way if it needs it.

```sh
docker buildx imagetools create -t ghcr.io/xdaybreakerx/starsplice:latest \
  ghcr.io/xdaybreakerx/starsplice@sha256:OLD_DIGEST
```

To withdraw a bad image, delete that version in the package's settings. GitHub may refuse for a popular public package. Then release a fixed version, and say in the release notes which one not to use.
