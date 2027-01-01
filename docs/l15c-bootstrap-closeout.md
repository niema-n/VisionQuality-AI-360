# L15C isolated bootstrap closeout

Checkpoint resumed from `91c26ff9`. Primary MS07, QA service stacks, source artefact volumes and frozen model files were preserved.

## Network diagnosis and resolution

Docker's automatic address allocation could not create another default subnet. The environment already held dozens of project networks, including inactive older QA networks; these were inventoried and left in place. The isolated auth network `vq360-l15b-verify-auth` uses `10.239.42.0/28` and was full, so it could not accept another endpoint.

The isolated projects use explicit non-overlapping subnets. A dedicated shared network `vq360-l15c-services` at `10.239.43.0/24` now connects the fresh identity stack, MS01–MS05 and Studio. Existing networks were not deleted or resized. Project-local data networks use distinct `10.239.42.x/28` ranges. The MS04 restore projects use a private tracking network and copied volumes.

## Service result

- MS01 inspection API, MS01 gateway and MS01 data endpoint: healthy.
- MS02 API on the original frozen PatchCore catalogue: healthy. The optional live MS04 registry overlay is disabled for MS02 because the restored registry has no qualified active experimental deployment. The three frozen model hashes match their manifest.
- MS03 persistence API, PostgreSQL and object storage: healthy; migration and object initialization exited successfully. The Compose aggregate `--wait` treats the successful one-shot object-init as an exit condition, so service readiness was checked on the running API and its health endpoint.
- MS04 MLflow and registry: healthy on copied artifact/tracking/governance volumes. The copied governance DB permissions were repaired only inside that isolated clone so SQLite WAL can initialize.
- MS05 quality API, worker and Prefect: healthy.
- Anomalib Studio: running on fresh local data/log directories, loopback port 8300, isolated network; its HTTP readiness endpoint is checked separately.
- MS07 API/authority, portal and HTTPS gateway: healthy. The original `vq360-ms07-api-1` remains untouched.
- MS06 assistant: process is running and attached to the shared network, but readiness is **NO-GO** because `host.docker.internal:11434` refuses connections and the qualified Ollama model is unavailable. No model was downloaded or changed.

Eight service-identity JWTs were reissued and verified for signature, issuer, audience, scopes and TTL across the isolated MS07 API/authority endpoints. HTTPS gateway probes used the local gateway CA and successfully reached JWKS and the MS01–MS07 protected routes (expected 401 without a bearer token). MS04 data is served from the isolated volume copies, not active source volumes.

**Bootstrap GO for MS01–MS05, Studio, MS07/portal/gateway and restored MS04 artifacts. Overall seven-service GO is withheld until MS06 Ollama readiness passes.** No global Docker cleanup or full-stack destructive operation was performed.

## Targeted verification update

- Ruff passed for the changed Python scripts in the already available offline development image. PyTorch was not installed or changed.
- `services/ms02-computer-vision/tests/test_prepare_yolo_dataset.py`: 4 passed.
- Seven changed Python scripts compiled successfully. The bbox verifier again reported 3,487 source boxes, 2,070 source polygons, 5,557 verified boxes and zero mismatches.
- A synthetic 1×1 RGB request using an MS07-issued scoped service JWT was accepted by MS02 through the gateway with local CA verification. This validates the isolated auth/transport path only; it is not model or product quality evidence.
