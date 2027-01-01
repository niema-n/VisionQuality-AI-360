> Superseded by [decoupling-final-report.md](decoupling-final-report.md) (Phase B executed).

# Decoupling from the embedded Anomalib: Phase B preparation report

Nothing of `src/anomalib`, `application/` or `uv.lock` has been deleted. The running services still use the historical image.

## 1. Replacement base image

`docker/ms02-base/Dockerfile` builds `vq360-ms02-base:cpu` from `python:3.13-slim-bookworm` with `anomalib==2.9.0` from PyPI and every transitive version pinned in `constraints.txt` (copied from the historical environment: torch 2.15.0+cpu, torchvision 0.29.2+cpu, lightning 2.6.6, timm 1.0.31, openvino 2025.4.1, scikit-learn 1.9.1, numpy 2.3.5, pillow 13.0.0). Size: see the corrected figure in `decoupling-final-report.md` (2.74 GB against 4.34 GB; the 573 MB first reported was read while the image was still being exported and is wrong). Built without touching any service.
Differences from the historical environment: Debian 12 instead of 13, Python 3.13.18 instead of 3.13.15, anomalib 2.9.0 (wheel, source-identical to the embedded copy) instead of 2.9.1.dev0 (editable). Studio's backend packages are not installed.

## 2. Portable configuration (defaults unchanged)

| Hard-coded before | Now |
|---|---|
| `ENTRYPOINT ["/app/application/backend/.venv/bin/python"]` (MS02 Dockerfile) | `ARG VENV_BIN` (default = historical path), `ENV PATH`, `ENTRYPOINT ["python"]` |
| healthchecks in MS02 and workbench compose | `python` (urllib only) |
| `l15c_stack.py` (4 places) | `VQ_PYTHON` environment variable, same default |
| `ms04-ml-lifecycle/benchmark.py` RUNNER / IMAGE | `VQ_PYTHON`, `VQ_BENCH_IMAGE`, same defaults |

MS02 built on the new base: `docker build --build-arg CPU_IMAGE=vq360-ms02-base:cpu --build-arg VENV_BIN=/opt/venv/bin ...` gives `vq360-ms02:decoupled-test` (not used by any service). Started isolated with the frozen models mounted read-only: `/health/ready` and `/health/live` answer 200, the Docker healthcheck command works, `anomalib 2.9.0`. No JWT was available, so the authenticated HTTP inference path was **not** exercised; the production code path `ModelStore.infer` was.

## 3. Scientific comparison (tolerances fixed beforehand in `decoupling-tolerances.md`)

Same artefacts (read-only mounts), same fixture images (4 good + 1 per defect class, 6 to 9 images per product), same preprocessing, CPU, 4 threads, deterministic algorithms. Raw reports: `decoupling-old-env.json`, `decoupling-new-env.json`, `decoupling-results.json`.

| Artefact family | Artefacts | Result |
|---|---|---|
| PatchCore frozen L09 (bottle, metal_nut, screw) | 3 | PASS: SHA-256 unchanged, strict load, score diff 0.0, map diff 0.0, 0 flipped decisions |
| PatchCore MS04 L07 runs | 3 | PASS (same) |
| PaDiM MS04 L07 runs | 3 | PASS (same) |
| k-NN baseline (joblib) MS04 L07 runs | 3 | PASS (same) |
| `ModelStore.infer` (production path) bottle good/000 | 1 | 1.5393791198730469 in both environments |

Verdict on numerics: **GO**, bit-identical on all 12 artefacts, 0 flipped decisions.

Note: only **three** PatchCore models are frozen and served (Bottle, Metal Nut, Screw); the "four PatchCore models" of the request do not exist in this repository. The three MS04 PatchCore runs are additional artefacts, compared too.

Timing: **inconclusive.** Medians per product, same machine, other workloads present: first pass old 374/194/537 ms vs new 491/303/90 ms; controlled alternating pass (25 timed runs, frozen PatchCore) old 383/176/254 then 88/205/305 ms, new 180/130/128 then 344/285/365 ms. Ranges overlap; no systematic slowdown or speed-up can be claimed. A quiet-machine run is needed before any latency claim.

Scientific restrictions unchanged: Screw stays diagnostic only with mandatory human review (`FROZEN_DIAGNOSTIC`, untouched). No model was retrained or recalibrated.

## 4. Remaining dependencies on Anomalib Studio

| Item | Dependency | Strategy |
|---|---|---|
| MS02 Dockerfile default `CPU_IMAGE` | `anomalib-studio-cpu:baseline` | switch default to `vq360-ms02-base:cpu` after approval and a rebuild of the running stack |
| `ms04 benchmark.py` default image | same | same switch (env override ready) |
| `dev/docker-compose.dev.yml`, `.devcontainer`, `dev/README.md` | Studio image and its venv, mounts `src/` and `application/` | retire with Phase B, or rebase on the new image for the kept library tests |
| `deploy/compose.studio-isolated.yaml`, `l15c_stack.py` Studio helpers | run Studio itself (`vq360-l15c-anomalib-studio`) | Studio is not a VisionQuality service; stop/retire after approval, volumes preserved |
| `application/docker/Dockerfile` | builds the baseline image | deleted in Phase B once the switch is done |
| MS01 | **none** (the `/studio/` route of its gateway proxies our own `visionquality-studio` workbench, an alias of `services/visionquality-frontend/workbench`; `l11-qualification.md` merely mentions Studio on port 8002 as untouched) | nothing to decouple |
| MS03 | none (standalone image) | none |
| Kept library tests | need `src/anomalib` today | run them against `anomalib==2.9.0` in the new image before deleting `src/` |
