# Bitty's server, with its console built in. Built from the repository's root
# (the console uses the face's player, its frames, Bitty's look and her icons
# from packages/, apps/web and design/):
#   docker build -f apps/server/Dockerfile -t bitty-server .
FROM node:24-slim AS console
WORKDIR /src
COPY packages/face/player packages/face/player
COPY apps/web/static/face apps/web/static/face
COPY design/brand design/brand
COPY design/icons design/icons
COPY apps/console apps/console
WORKDIR /src/apps/console
RUN npm ci --no-audit --no-fund --loglevel=error && npm run build

FROM python:3.12-slim
# ssh: typed secrets reach OpenChamber over SSH; ping: "is <machine> up"
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        openssh-client iputils-ping ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app/apps/server
COPY apps/server/pyproject.toml apps/server/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY apps/server/src ./src
COPY apps/server/README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
# where the server looks for the console's pages: apps/console/build beside it,
# and build-hermes, the same console for Hermes's dashboard
COPY --from=console /src/apps/console/build /app/apps/console/build
COPY --from=console /src/apps/console/build-hermes /app/apps/console/build-hermes
ENV PATH=/app/apps/server/.venv/bin:$PATH \
    BITTY_STATE_DIR=/data/state \
    BITTY_AMBIENT_DIR=/data/ambient
EXPOSE 8650
HEALTHCHECK --interval=30s --timeout=5s CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8650/health', timeout=4)"
CMD ["bitty-server"]
