# syntax=docker/dockerfile:1
# MS03 Data Engineering Service - standalone image (no dependency on the Anomalib Studio image).
ARG PYTHON_IMAGE=python:3.13-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.8

FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------- builder: locked, non-editable venv
FROM ${PYTHON_IMAGE} AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /build/services/ms03-data-engineering
COPY pyproject.toml uv.lock README.md ./
COPY --from=jwt-contract pyproject.toml /build/packages/vq360-jwt-contract/
COPY --from=jwt-contract src /build/packages/vq360-jwt-contract/src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable

FROM builder AS test-builder
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-editable

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime
RUN groupadd --system --gid 10001 ms03 \
 && useradd --system --uid 10001 --gid ms03 --no-create-home --shell /usr/sbin/nologin ms03
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY config ./config
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MS03_CONFIG_DIR=/app/config \
    MS03_DATASETS_ROOT=/data/datasets \
    MS03_REPORTS_ROOT=/data/reports
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import sys,urllib.request as u; sys.exit(0 if u.urlopen('http://127.0.0.1:8000/health/ready', timeout=3).status == 200 else 1)"]
CMD ["uvicorn", "ms03_data_engineering.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

# ---------------------------------------------------------------- test (runtime + dev group + tests)
FROM runtime AS test
COPY --from=test-builder /opt/venv /opt/venv
COPY pyproject.toml ./
COPY tests ./tests
COPY docs ./docs
CMD ["python", "-m", "pytest"]
