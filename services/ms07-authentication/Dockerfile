ARG PYTHON_IMAGE=python:3.13-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.8

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /build/services/ms07-authentication
COPY pyproject.toml uv.lock ./
COPY --from=jwt-contract pyproject.toml /build/packages/vq360-jwt-contract/
COPY --from=jwt-contract src /build/packages/vq360-jwt-contract/src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM builder AS test-builder
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-editable

FROM ${PYTHON_IMAGE} AS runtime
RUN groupadd --system --gid 10001 ms07 \
 && useradd --uid 10001 --gid ms07 --no-create-home --shell /usr/sbin/nologin ms07
COPY --from=builder /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=4s --start-period=10s --retries=5 \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/ready', timeout=3).close()"]
CMD ["uvicorn", "ms07_authentication.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "32"]

FROM runtime AS test
COPY --from=test-builder /opt/venv /opt/venv
COPY pyproject.toml ./
COPY tests ./tests
COPY docs ./docs
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider"]
