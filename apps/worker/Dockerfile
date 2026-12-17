# Bitty's worker, on an NVIDIA GPU. torch's wheels bring the CUDA libraries
# (cuBLAS, cuDNN) that faster-whisper uses too, so the base is plain Ubuntu;
# the host needs only the NVIDIA driver and container toolkit.
FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends espeak-ng ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy HF_HOME=/data/hf
WORKDIR /app
COPY pyproject.toml uv.lock ./
# the download cache stays out of the image
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
EXPOSE 8660
# the first start downloads Whisper and Kokoro before it answers
HEALTHCHECK --interval=30s --timeout=5s --start-period=15m CMD ["/app/.venv/bin/python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('BITTY_WORKER_PORT', '8660'), timeout=4)"]
CMD ["/app/.venv/bin/bitty-worker"]
