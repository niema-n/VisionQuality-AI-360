# Parent images are built from tracked sources (docker/net4/net4.py build); override these tags as needed.
ARG DATA_IMAGE=visionquality360-data-engineering:local
ARG DVC_IMAGE=vq360-ms03-dvc:local
ARG MS04_IMAGE=vq360-ms04:local
ARG MS02_IMAGE=vq360-ms02:local
FROM ${DATA_IMAGE} AS data
FROM ${DVC_IMAGE} AS dvc
FROM ${MS04_IMAGE} AS registry
FROM ${MS02_IMAGE}
USER root
COPY --from=data /opt/venv /opt/data
COPY --from=dvc /opt/dvc /opt/dvc
COPY --from=data-tools custom_release.py /work/custom_release.py
COPY --from=registry-tools train_product.py /work/train_product.py
COPY --from=registry /app/src/ms04_registry /work/ms04_registry
COPY --from=registry /app/tracking.py /work/tracking.py
COPY api.py /work/api.py
RUN mkdir /work/state && chown 10004:10004 /work/state
ENV PYTHONPATH=/work:/opt/ms02-deps:/service/src:/service:/service/benchmark
WORKDIR /work
USER 10004:10004
CMD ["-m", "uvicorn", "api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "12"]
