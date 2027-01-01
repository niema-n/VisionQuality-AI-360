FROM ghcr.io/astral-sh/uv:0.13.8 AS uv
FROM python:3.13-slim-bookworm AS runtime
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOME=/tmp MPLCONFIGDIR=/tmp PREFECT_HOME=/tmp/prefect PREFECT_LOGGING_LEVEL=INFO
WORKDIR /build/services/ms05-quality-intelligence
COPY --from=jwt-contract pyproject.toml /build/packages/vq360-jwt-contract/
COPY --from=jwt-contract src /build/packages/vq360-jwt-contract/src
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable \
    && mkdir /quality /prefect && chown 10015:10015 /quality /prefect
WORKDIR /app
COPY src ./src
ENV PYTHONPATH=/app/src
USER 10015:10015
CMD ["uvicorn","ms05_quality.api:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--limit-concurrency","32"]

FROM runtime AS test
USER root
WORKDIR /build/services/ms05-quality-intelligence
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-editable
WORKDIR /app
COPY tests ./tests
COPY pyproject.toml ./pyproject.toml
USER 10015:10015
CMD ["sh","-c","ruff check --no-cache src tests && python -m pytest -q -p no:cacheprovider tests"]
