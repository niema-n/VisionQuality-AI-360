# L15ter.C/D training environment: isolated, hash-locked, CPU only. Build: docker build -t vq360-ml:l15ter ml/l15ter/env
FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /env
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock && pip check
ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 MPLBACKEND=Agg
USER 10020:10020
ENTRYPOINT ["python"]
