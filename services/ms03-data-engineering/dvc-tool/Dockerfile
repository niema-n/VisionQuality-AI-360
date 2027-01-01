FROM ghcr.io/astral-sh/uv:0.13.8 AS uv
FROM python:3.13-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/dvc UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    PATH=/opt/dvc/bin:$PATH DVC_NO_ANALYTICS=true
WORKDIR /tool
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev
WORKDIR /tracking
ENTRYPOINT ["dvc"]
