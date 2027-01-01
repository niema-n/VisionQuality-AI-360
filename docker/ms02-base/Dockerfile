# VisionQuality AI 360 - MS02 base image (replaces anomalib-studio-cpu:baseline).
# Anomalib is used as a pinned third-party dependency (anomalib==2.9.0, Apache-2.0),
# not as embedded source. Every transitive version is pinned in constraints.txt, copied
# from the historical environment so the comparison with the old image is like for like.
# Build:  docker build -t vq360-ms02-base:cpu docker/ms02-base
FROM python:3.13-slim-bookworm AS base
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv
COPY constraints.txt /tmp/constraints.txt
RUN uv venv /opt/venv \
 && uv pip install --python /opt/venv/bin/python \
      --index-url https://pypi.org/simple \
      --extra-index-url https://download.pytorch.org/whl/cpu \
      --index-strategy unsafe-best-match \
      --constraint /tmp/constraints.txt \
      "anomalib==2.9.0" "torch==2.15.0" "torchvision==0.29.2" "openvino==2025.4.1" "pyarrow" "joblib" \
 && rm -f /tmp/constraints.txt

# Library compatibility tests (docker build --target test -t vq360-ms02-base:test docker/ms02-base).
FROM base AS test
COPY constraints.txt /tmp/constraints.txt
RUN uv pip install --python /opt/venv/bin/python --constraint /tmp/constraints.txt pytest==9.2.0 pytest-asyncio==1.3.0 tensorboard \
 && rm -f /tmp/constraints.txt

# Default target (no --target): the runtime base without test tools.
FROM base AS cpu
