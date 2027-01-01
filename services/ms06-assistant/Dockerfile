FROM ghcr.io/astral-sh/uv:0.13.8 AS uv
FROM python:3.13-slim-bookworm AS runtime
# DEP.3D.B: Debian security fixes published after the pinned python:3.13-slim-bookworm layer (glibc, util-linux, pam, zstd). Targeted upgrade of installed packages only.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
# L16.F.B: byte-compile at build. Without it the PDF reader sub-process recompiled pypdf on every call (1.4 to 1.6 s of its 3 s CPU budget).
ENV UV_COMPILE_BYTECODE=1 UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    UV_HTTP_TIMEOUT=30 PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /build/services/ms06-assistant
COPY --from=jwt-contract pyproject.toml /build/packages/vq360-jwt-contract/
COPY --from=jwt-contract src /build/packages/vq360-jwt-contract/src
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable \
    && python -c 'from vq360_jwt_contract import Audience; assert Audience.QUALITY and Audience.DIAGNOSTICS' \
    && mkdir /assistant && chown 10016:10016 /assistant
# L16.F.E: the runtime does not need the system pip (its vendored msgpack, urllib3 and setuptools carry Trivy findings and the services run from a
# separate virtual environment). It is removed so that nothing can install packages in the running image.
RUN rm -rf /usr/local/lib/python3.13/site-packages/pip /usr/local/lib/python3.13/site-packages/pip-*.dist-info /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.13
WORKDIR /app
COPY src ./src
ENV PYTHONPATH=/app/src
USER 10016:10016
CMD ["uvicorn","ms06_assistant.api:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--limit-concurrency","24"]
