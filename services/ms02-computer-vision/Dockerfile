# Build the base first, from tracked files only:
#   docker build -t vq360-ms02-base:cpu docker/ms02-base
# Anomalib is a pinned external library (anomalib==2.9.0) inside that base image.
ARG CPU_IMAGE=vq360-ms02-base:cpu
FROM ${CPU_IMAGE} AS dependencies
ENV UV_PROJECT_ENVIRONMENT=/opt/ms02-deps UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_PYTHON=/usr/local/bin/python
WORKDIR /build/services/ms02-computer-vision
COPY --from=jwt-contract pyproject.toml /build/packages/vq360-jwt-contract/
COPY --from=jwt-contract src /build/packages/vq360-jwt-contract/src
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM ${CPU_IMAGE}
# DEP.3D.B: Debian security fixes published after the pinned python:3.13-slim-bookworm layer (glibc, util-linux, pam, zstd). Targeted upgrade of installed packages only.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
# The base image already puts /opt/venv/bin first on PATH; ENTRYPOINT resolves `python` from it.
COPY --from=dependencies /opt/ms02-deps/lib/python3.13/site-packages /opt/ms02-deps
WORKDIR /service
COPY src ./src
COPY benchmark/models.py benchmark/common.py ./benchmark/
COPY prepare_models.py ./
ENV PYTHONPATH=/opt/ms02-deps:/service/src:/service:/service/benchmark PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4
# L16.F.E: the runtime does not need the system pip (its vendored msgpack, urllib3 and setuptools carry Trivy findings and the services run from a
# separate virtual environment). It is removed so that nothing can install packages in the running image.
RUN rm -rf /usr/local/lib/python3.13/site-packages/pip /usr/local/lib/python3.13/site-packages/pip-*.dist-info /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.13
RUN mkdir -p /spool && chown 10002:10002 /spool && chmod 700 /spool
USER 10002:10002
EXPOSE 8000
ENTRYPOINT ["python"]
CMD ["-m", "uvicorn", "ms02_vision.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "12", "--ws-max-size", "2097152", "--ws-max-queue", "1", "--ws-per-message-deflate", "false"]
