# Final decoupling report (Phase B executed)

Anomalib is now used only as the pinned PyPI library `anomalib==2.9.0` in `docker/ms02-base`. The embedded source (`src/anomalib`), Anomalib Studio (`application/`), the root Anomalib project and `uv.lock` are removed from the tree (full history and the pre-cleanup backup keep them). Removed files: `deleted-phase-b.txt` (1 055 paths).

## Measurements

| Measure | Before cleanup | After Phase A | After Phase B |
|---|---|---|---|
| Tracked files | 2 287 | 1 656 | 619 |
| Tracked size | 39.35 MB | about 15.9 MB | 4.56 MB |
| `.git` | 156.5 MB | 164.8 MB | 164.9 MB (history is never rewritten) |
| Base image | 4.34 GB (`anomalib-studio-cpu:baseline`) | | 2.74 GB (`vq360-ms02-base:cpu`) |
| MS02 image | 4.38 GB (`vq360-ms02:l15`) | | 2.78 GB |

Untracked local Studio data under `application/` (231 MB: database, models, images, logs) and `dev/.env` are left on disk untouched.

## Validation evidence

| Check | Result |
|---|---|
| 12 artefacts compared (3 frozen PatchCore, 3 MS04 PatchCore, 3 PaDiM, 3 k-NN) with the final image | all identical: score diff 0.0, map diff 0.0, 0 flipped decisions, SHA-256 unchanged (`decoupling-results-final.json`) |
| Authenticated HTTP qualification (isolated MS07 with real JWTs + MS02 built from the clean export) | 150 validation images reproduce the frozen L07 scores (max error 0.0) and decisions; Screw always `human_review_required` and `predictive_no_go`; 401 missing/wrong-audience/expired, 403 scope, 404/413/415/422 as before; 503 with missing or invalid models |
| Output images (heatmap, overlay, mask for the three products) | 9 of 9 byte-identical to the L09 originals |
| Library tests | identical outcome per test ID before and after (see `test-comparison.md`) |
| Service tests | MS02 29 passed, MS01 6 passed, MS04 governance/catalogue 4 passed |
| 35 frozen files | identical before and after every phase |
| Build from a clean `git archive` of the final commit | base, test stage and MS02 images build; no reference to the Studio image remains in tracked files |

Inference time: **inconclusive**. The machine carried other workloads during every run; median times ranged from 90 to 1 400 ms for the same model across passes in both environments, with overlapping ranges. HTTP P50 during qualification was 370-610 ms against 80-90 ms measured in L09 on a quiet machine, so no latency claim is made.

## What was not verified (blockers documented, not forced)

1. **MS04 registry resolution against a live registry and MS01 workbench interactions with MS02** were not run live. They need MLflow, an enrolled governance volume, MS07 session authority over TLS and human sessions, which exist only in the main stack that must not be modified. Evidence instead: MS04 and MS01 contain no reference to Studio or the embedded source (`git grep`), MS02's registry client tests pass, and MS04 benchmark defaults now point to `vq360-ms02-base:cpu`. A correction is proposed: an isolated full stack script (MLflow + MS04 registry + authority + MS01 + gateway) in the deployment phase.
2. `services/ms04-ml-lifecycle/tests/test_tracking.py` (needs MLflow) and the MS04 benchmark worker end to end were not executed.
3. `l15c_stack.py check` now reports `ms02/api` and `portal/studio` as DRIFT: their Compose healthcheck command changed from the Studio interpreter path to `python`. The running containers are healthy and unchanged; the drift clears when the owner recreates those two services (no image rebuild needed beyond the MS02 one).
4. The workbench Dockerfile still starts `FROM vq360-ms02:l15` (and MS03/MS04 images tagged l06/l04/l15): local image tags that a clean clone cannot rebuild yet; deployment-phase work.

## Residual Studio dependencies

None in tracked code. Historical L15C documents (`docs/l15c*.md`, `docs/isolated-bootstrap-bundle.md`) still describe Studio as it was; they are records. The stopped containers `anomalib-studio-cpu` and `vq360-l15c-anomalib-studio` and their volumes still exist on the machine and were not touched.
