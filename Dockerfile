# Both images are pinned by the digest of their multi-platform index. Dependabot updates them.
# The two python lines must stay the same.
FROM --platform=$BUILDPLATFORM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# uv and this stage run on the machine that builds, and install wheels for the image's platform,
# so building for another platform needs no emulation. Nothing may RUN in the last stage.
FROM --platform=$BUILDPLATFORM python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS build
ARG TARGETARCH
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON=/usr/local/bin/python3 UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy UV_NO_CACHE=1
COPY pyproject.toml uv.lock LICENSE ./
COPY src ./src
# The package wants a README, and the image wants no documentation, so it gets an empty one.
RUN case "$TARGETARCH" in \
        amd64) platform=x86_64-unknown-linux-gnu ;; \
        arm64) platform=aarch64-unknown-linux-gnu ;; \
        *) echo "unsupported platform: $TARGETARCH" >&2; exit 1 ;; \
    esac \
    && touch README.md \
    && uv sync --locked --no-dev --no-editable --python-platform "$platform" \
    && mkdir /data

FROM python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
LABEL org.opencontainers.image.title="Starsplice" \
      org.opencontainers.image.description="Copy your Letterboxd film ratings to Plex." \
      org.opencontainers.image.source="https://github.com/xdaybreakerx/starsplice" \
      org.opencontainers.image.licenses="MIT"
COPY --from=build /app/.venv /app/.venv
COPY --from=build --chown=1000:1000 /data /data
ENV PATH="/app/.venv/bin:$PATH" STARSPLICE_DB=/data/starsplice.db PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
HEALTHCHECK --interval=1m --timeout=30s --start-period=1m --start-interval=5s \
    CMD ["starsplice", "status", "--check"]
ENTRYPOINT ["starsplice"]
CMD ["serve"]
